# Raft KV Store — Engineering Report

## 1. Overview

This project implements a small, dependency-free replicated key-value store in Node.js using the Raft consensus algorithm. Three nodes elect a leader, replicate a command log, commit entries by majority, and apply them deterministically to an in-memory KV state machine. Raft's durable state (`currentTerm`, `votedFor`, and `log`) is persisted to disk so nodes can crash and restart safely.

The completed system provides:

- Elections with randomized timeouts, persistent votes, and persistent terms.
- Log replication with per-peer serialized AppendEntries, majority commit, and ordered application.
- Linearizable reads through the leader using a ReadIndex-style barrier.
- Leader-only `set`, `get`, and `delete` operations with follower leader hints.
- Idempotent writes through `requestId` deduplication.
- A leader-aware client with automatic retry across failures.
- Atomic file persistence, recovery, and fail-fast behavior on corrupt state.
- Automated unit, integration, persistence, and crash tests.
- A self-contained runnable demo.

## 2. Architecture

```text
                 HTTP / JSON
 Client CLI / library  ──────────────►  Leader node
                                            │
                              ┌─────────────┴─────────────┐
                              │                           │
                         KV HTTP API                Raft RPCs
                              │                           │
                              ▼                           ▼
                     Raft consensus core  ◄──────►  AppendEntries /
                     (raft.js / state.js)           RequestVote peers
                              │
                 ┌────────────┴────────────┐
                 ▼                         ▼
       KV state machine (kv.js)     File storage (storage.js)
       Map + applied request IDs    raft-state.json
```

### Code map

| File | Responsibility |
|---|---|
| `config.js` | Default node URL mapping, optional `RAFT_CONFIG` JSON override |
| `server.js` | HTTP server, request routing, startup state load, error-to-status mapping |
| `state.js` | Raft fields, restored persistent fields, KV and dedupe maps |
| `raft.js` | Elections, replication, commit/apply, read barrier, waiters, persistence hooks |
| `kv.js` | Validation, deterministic command application, value cloning, dedupe |
| `storage.js` | Atomic state snapshot save, load, schema validation |
| `rpc.js` | JSON-over-HTTP RPC helper with configurable timeout |
| `client.js` | Leader discovery/retry client and CLI |
| `scripts/demo.js` | End-to-end demonstration script |
| `test/` | Unit, integration, storage, persistence, and crash tests |

## 3. Raft Design

### 3.1 State and elections

Each node tracks the current term, vote, log, role, commit index, last applied index, and per-peer replication indices. A node starts as a follower and begins an election after a randomized timeout.

Default timings:

- Heartbeat interval: `500 ms`
- Election timeout: `1500 ms + random(0..1500 ms)`
- RPC timeout: `500 ms`
- Server-side request wait timeout: `4000 ms`

All timings can be overridden through environment variables for tests and the demo.

On election:

1. The node increments `currentTerm`, votes for itself, and **persists** the new term and vote.
2. It sends RequestVote RPCs with its last log index and term.
3. A candidate needs a majority (2 of 3).
4. On winning, it appends a no-op entry for the new term and **persists** it before replication.

A node that sees a higher term persists the new term and cleared vote before taking further action. A granted vote is persisted before the RequestVote reply is sent. This prevents a restarted node from voting twice in the same term.

### 3.2 Log replication and commitment

The leader sends AppendEntries to each peer through a serialized per-peer loop. A pending trigger arriving while a peer is in flight schedules one additional round, preventing stale RPC replies from rolling back `matchIndex` or `nextIndex`.

- On success, the leader updates the peer's `matchIndex` monotonically and advances `nextIndex`.
- On a log mismatch, the leader backs `nextIndex` up and retries on the next heartbeat/trigger.
- AppendEntries and RequestVote replies with a higher term cause the leader/candidate to step down.

A leader advances `commitIndex` only for entries from its current term that are stored on a majority. Committing a current-term entry also commits all preceding entries. The election no-op guarantees that a new leader can commit and apply entries left from earlier terms.

`applyCommitted()` applies entries in index order to the state machine. A client write's Promise is resolved only when its entry is applied, not when it is merely appended or replicated. Pending write and read waiters are rejected on leadership loss or timeout.

### 3.3 Linearizable reads

Followers reject `get`. On the leader, `get(key)` implements a ReadIndex-style barrier:

1. Wait until the leader has committed an entry from its current term (the election no-op, or a later write).
2. Record `readIndex = commitIndex`.
3. Send an empty AppendEntries heartbeat round and require matching-term replies from a majority, including the leader itself.
4. If no majority responds, return `503 unavailable`.
5. If any reply reports a higher term, step down and return `not_leader`.
6. Wait until `lastApplied >= readIndex`, then read from the local KV map.

This prevents an isolated or deposed leader from serving stale local data. A leader without quorum cannot confirm leadership and therefore cannot complete a read.

### 3.4 KV state machine and idempotency

Commands in the log are:

- `{op: "set", key, value, requestId?}`
- `{op: "delete", key, requestId?}`
- `{op: "noop"}`

Application is deterministic:

- `set` stores a validated JSON value in a `Map`.
- `delete` removes the key and records whether it existed.
- A `requestId` result cache is stored in replicated state. Reapplying the same `requestId` returns the cached result without mutating the map again.
- Reads return cloned values so callers cannot mutate state accidentally.

Because the cache is part of applied state, it is rebuilt deterministically during recovery, so retries are still safe after a restart.

## 4. Client Protocol and HTTP API

### 4.1 Endpoints

Leader-only client endpoints:

| Endpoint | Request | Response |
|---|---|---|
| `POST /kv/set` | `{key, value, requestId?}` | `{ok: true, index}` |
| `POST /kv/get` | `{key}` | `{ok: true, found, value?}` |
| `POST /kv/delete` | `{key, requestId?}` | `{ok: true, index, deleted}` |

Other endpoints:

- `POST /requestVote`, `POST /appendEntries` — internal Raft RPCs
- `GET /status` — local diagnostics (`role`, `term`, `votedFor`, `leaderId`, `commitIndex`, `lastApplied`, `logLength`, `ready`)

Error responses:

- `400 invalid_request` — malformed JSON, invalid key/value/requestId
- `409 not_leader` — writes/reads sent to a follower or deposed leader; includes `leaderId`
- `503 unavailable` — timeout, lack of commit quorum, or failure to confirm leadership

The old generic `/command` route was removed; only validated KV operations enter the log.

### 4.2 Client behavior

`client.js` exposes `createClient()` and a CLI:

```text
node client.js set <key> <value>
node client.js get <key>
node client.js delete <key>
```

- The client starts at its last known leader or rotates through configured nodes.
- On `not_leader`, it immediately retries the indicated leader when available.
- Writes generate one UUID `requestId` and reuse it across every retry, including timeouts and connection failures.
- Reads retry across nodes safely because they have no side effects.
- Each HTTP attempt has a bounded timeout; the overall operation has a deadline and backoff.
- Invalid requests are not retried.

## 5. Persistence and Recovery

### 5.1 Durable state

Each node stores:

```text
data/node-<id>/raft-state.json
```

File schema (version 1):

```json
{
  "version": 1,
  "currentTerm": 3,
  "votedFor": 2,
  "log": [
    { "term": 0, "command": null },
    { "term": 1, "command": { "op": "noop" } },
    { "term": 1, "command": { "op": "set", "key": "a", "value": 1 } }
  ]
}
```

| State | Persisted | Explanation |
|---|---|---|
| `currentTerm`, `votedFor`, `log` | Yes | Required for Raft safety across restarts |
| `commitIndex`, `lastApplied` | No | Relearned from the leader after recovery |
| KV `Map`, applied-request results | No | Rebuilt by replaying committed log entries |
| `role`, `leaderId`, `nextIndex`, `matchIndex` | No | Volatile and reconstructed |

### 5.2 Atomic persistence

`storage.js` saves the full Raft snapshot on each persistent mutation:

1. Validate and normalize the snapshot.
2. Create the data directory if needed.
3. Write serialized JSON to `raft-state.json.tmp`.
4. Flush the file descriptor with `fsync`.
5. Atomically rename the temp file over `raft-state.json`.
6. Best-effort `fsync` of the directory (not supported on Windows; ignored safely).

A crash before rename leaves the prior `raft-state.json` intact. Leftover temp files are ignored and overwritten on the next save. Saves are synchronous, so they are ordered with single-threaded Raft state mutations.

### 5.3 Persistence ordering

Durable state is written before any externally visible action that depends on it:

| Event | Persisted before |
|---|---|
| Starting an election | Sending RequestVote RPCs |
| Granting a vote | Returning the RequestVote reply |
| Receiving a higher term | Taking further action/reply |
| Accepting new/truncated log entries | Applying entries or returning AppendEntries success |
| Becoming leader | Replicating the new-term no-op |
| Accepting a client write | Replicating the entry or acknowledging the client |

If a storage save fails at runtime, `raft.js` invokes its fatal error handler (which logs and exits by default) and throws, so the node does not continue with unpersisted Raft state.

### 5.4 Startup recovery

On startup, `server.js`:

1. Resolves the node data directory.
2. Loads and validates `raft-state.json`.
3. Hydrates `currentTerm`, `votedFor`, and `log`; all volatile state starts clean.
4. Starts as a follower and resets the election timer.

`commitIndex` and `lastApplied` start at zero and the KV map starts empty. Once entries are known to be committed—either through AppendEntries `leaderCommit` from a leader, or by committing a current-term no-op as leader—the node replays the restored log from index 1. This rebuilds KV values and request dedupe results deterministically.

Validation rejects wrong versions, negative/non-integer terms, invalid `votedFor`, a missing/bad sentinel, non-positive or decreasing log terms, invalid commands, and a `currentTerm` below the last log term. A corrupt or invalid file causes startup to fail with a clear error rather than silently bootstrapping empty state.

### 5.5 Why this is safe across crashes

- **No double vote:** A granted vote and its term are flushed before the reply. A restarted node reloads `votedFor` for that term.
- **No lost acknowledged log entry:** A follower persists entries before replying success; a leader persists entries before replicating or returning success; the entry itself is replicated before commit.
- **No torn main file:** The old snapshot remains until the fully written and fsynced temp file is renamed into place.
- **Uncommitted entries can be discarded safely:** A crashed leader may reload an uncommitted suffix, but a new leader in a higher term overwrites conflicting entries through normal AppendEntries log matching. Those entries were never acknowledged as committed.
- **Committed state survives full restart:** A leader elected by the restarted nodes has the most up-to-date log among voters; its no-op commits prior entries, which are then replayed.

## 6. Testing

### 6.1 Strategy

- Uses Node's built-in `node:test` runner; no external dependencies.
- Tests spawn real `server.js` child processes on free ports, each cluster with its own temporary data directory.
- Test/demo timings use environment overrides to keep elections fast while preserving protocol behavior.
- Crash tests use `SIGKILL` to terminate processes immediately.
- Synchronization uses condition polling on `/status` and persisted files—not fixed sleeps or timing assertions.
- Cleanup stops all children and removes temporary data directories.

### 6.2 Test suites

| File | Tests | Coverage |
|---|---:|---|
| `test/kv.test.js` | 5 | Deterministic apply, no-op, validation, cloning, dedupe, prototype-safe keys |
| `test/integration.test.js` | 4 | Leader CRUD, follower rejection, failover, idempotent retries, no-quorum behavior |
| `test/storage.test.js` | 7 | Missing file, round-trip, atomic replacement, leftover temp, corrupt JSON, invalid schema, refused invalid save |
| `test/persistence.test.js` | 5 | Vote/term across restart, AppendEntries durability/truncation, full-cluster restart, dead leader catch-up, corrupt-state startup failure |
| `test/crash.test.js` | 3 | Uncommitted leader entry truncation, repeated crash/failover cycles, lagging-node recovery |

Total: **24 tests**.

### 6.3 Crash-test details

**1. Crashed leader discards its uncommitted entry**

- Stop both followers, isolating the leader.
- Submit a write directly to the leader and poll its persisted file until the uncommitted entry appears.
- Confirm the write does not receive a successful response; kill the leader with `SIGKILL`.
- Restart the two followers, elect a new leader, and commit a replacement value.
- Restart the crashed leader and wait for it to rejoin as a follower.
- Verify its old uncommitted request is absent from its log and the replacement entry is present.

**2. Repeated crash/failover cycles preserve every acknowledged write**

- Run three cycles of: write through the current leader, kill that leader, wait for a new higher-term leader, verify every prior key, write another key, restart the crashed node, and wait for catch-up as a follower.
- Verify all four keys remain readable and the leader term increased.

**3. A lagging crashed node cannot win leadership over an up-to-date node**

- Stop one follower and commit two writes with the remaining majority.
- Crash all nodes, restart the stale follower first, then one up-to-date node.
- Verify the up-to-date node becomes leader, serves the latest values, and brings the stale node up to date before the final node rejoins.

### 6.4 Actual test results

Executed on Windows with Node.js `v24.13.0`:

```text
$ npm test
> raft-kv@1.0.0 test
> node --test "test/*.test.js"

✔ set, get, and delete work through the leader while followers reject clients
✔ committed state survives leader failover and the client finds the new leader
✔ retrying the same requestId does not reapply a write
✔ a leader without a quorum neither acknowledges writes nor serves reads
✔ set, overwrite, get, and delete behave deterministically
✔ noop entries do not change KV state
✔ requestId makes set and delete idempotent
✔ input validation rejects malformed keys, values, and requestIds
✔ keys like __proto__ are stored safely as map entries
✔ a granted vote and term survive restart and prevent a second vote in the same term
✔ AppendEntries entries are persisted before replying and conflicts are persisted on truncation
✔ restarting the whole cluster restores committed KV state, terms, logs, and dedupe results
✔ a dead leader restarts from disk, catches up, and the cluster continues after another failover
✔ a node with corrupt persisted state fails to start instead of silently resetting
✔ loading a missing state file returns null
✔ save and load round-trip term, vote, and full log
✔ later saves atomically replace the previous snapshot
✔ a leftover temp file is ignored and overwritten by the next save
✔ corrupt JSON fails loudly and includes the state path
✔ invalid persisted states are rejected
✔ saving invalid state is refused without touching the existing file
✔ a crashed leader discards its uncommitted entry when it restarts
✔ repeated crash/failover cycles preserve every acknowledged write
✔ a lagging crashed node cannot win leadership over an up-to-date node

ℹ tests 24
ℹ pass 24
ℹ fail 0
ℹ duration_ms 21903.748
```

The crash suite can also be run separately:

```powershell
npm run test:crash
```

## 7. Demo

Run:

```powershell
npm run demo
```

The script starts a temporary cluster on free ports with a temporary data directory, prints each step and assertion, and cleans up in `finally`. A representative successful run:

```text
[1] Start a three-node Raft cluster
    Ports: http://127.0.0.1:65431, http://127.0.0.1:65432, http://127.0.0.1:65433
    Data directory: C:\Users\APPDEV~1\AppData\Local\Temp\raft-kv-demo-aGmGAW
    Node 2 is leader for term 2
    PASS  a leader committed its no-op and is ready

[2] Exercise set, get, overwrite, and delete through the leader
    set greeting hello -> {"ok":true,"index":2}
    PASS  set succeeded through the leader
    get greeting -> {"ok":true,"found":true,"value":"hello"}
    PASS  get returned the stored value
    overwrite + get greeting -> {"ok":true,"found":true,"value":{"text":"hello","count":2}}
    PASS  overwrite replaced the value with a JSON object
    delete temporary -> {"ok":true,"index":5,"deleted":true}
    PASS  delete reported the key existed
    get temporary -> {"ok":true,"found":false}
    PASS  deleted key is reported as missing

[3] Show that followers reject client writes with a leader hint
    direct write to follower 1 -> HTTP 409 {"ok":false,"error":"not_leader","leaderId":2,"message":"this node is not the leader"}
    PASS  follower rejected the write and returned the leader id
    PASS  rejected follower write did not modify state

[4] Crash the leader and verify committed state survives failover
    set survives committed-before-crash -> {"ok":true,"index":6}
    killed node 2 with SIGKILL
    Node 1 is the new leader for term 3
    PASS  a different node won a higher-term election
    get survives (client started with stale leader hint) -> {"ok":true,"found":true,"value":"committed-before-crash"}
    PASS  client retried against the new leader and read the committed value
    PASS  client updated its leader hint
    set after-failover ok -> {"ok":true,"index":8}
    PASS  new leader accepts writes

[5] Restart the crashed node and show it rejoins from disk
    node 2: term=3, role=follower, logLength=8, lastApplied=8
    PASS  restarted node loaded its persisted term and rejoined as follower
    PASS  restarted node retained the pre-crash log entry for "survives"
    PASS  restarted node caught up and persisted entries committed while it was down

[6] Restart the entire cluster with the same data directories
    stopped all nodes
    Node 1 is leader for term 4
    PASS  restarted cluster elected a leader in a higher term
    get survives -> {"ok":true,"found":true,"value":"committed-before-crash"}
    PASS  restored value for "survives"
    get after-failover -> {"ok":true,"found":true,"value":"ok"}
    PASS  restored value for "after-failover"
    get greeting -> {"ok":true,"found":true,"value":{"text":"hello","count":2}}
    PASS  restored value for "greeting"
    PASS  deleted key stayed deleted after restart
    set/get final -> {"ok":true,"index":10} / {"ok":true,"found":true,"value":"persistence-works"}
    PASS  restarted cluster accepts new writes

DEMO PASSED
```

Leader IDs, ports, and terms depend on the run.

## 8. Correctness Arguments

### 8.1 Leader uniqueness and log safety

Raft's election restriction is preserved: a candidate includes its restored last log index and term, and voters reject candidates whose logs are less up-to-date. Because votes and terms are persisted before replies, a crash cannot allow two votes in the same term from one node. These properties ensure at most one leader per term and that elected leaders contain all committed entries.

### 8.2 Acknowledged writes are durable

A client receives `200 OK` only after:

1. The entry is appended to the leader's log and persisted.
2. A majority stores the entry (followers persist before acknowledging).
3. `commitIndex` advances to include the entry.
4. `applyCommitted()` applies it and resolves the waiter.

If the leader crashes before the client receives a success, the client may retry with the same `requestId`. The operation is applied at most once because the idempotency result is deterministic and rebuilt from the committed log.

### 8.3 Reads are linearizable

A read requires a current-term committed entry, a majority heartbeat confirmation in the current term, and application through `readIndex`. An old leader partitioned from the majority cannot confirm leadership and fails the read. A new leader cannot serve until its no-op commits, which applies all prior committed entries.

### 8.4 Uncommitted entries

An uncommitted entry may exist on a crashed leader, but it was never acknowledged to the client as committed. If a new leader is elected without that entry, conflicting entries are replaced using the standard AppendEntries consistency check; crash test 1 verifies this directly.

## 9. Limitations and Future Work

- **No snapshots or log compaction:** The full log is stored and rewritten on every persistent mutation. Persistence cost grows with log length. A future step should add snapshots, truncation, and a WAL-style incremental log.
- **Derived state is rebuilt, not checkpointed:** KV and applied-request state are rebuilt by replaying the log after restart. Deduplication memory is therefore bounded only by log length.
- **Fixed membership:** Node count and peer URLs are static configuration.
- **No check-quorum leader stepdown:** A leader that loses contact with the majority remains `role: leader` locally, but it cannot complete writes (timeout) or reads (ReadIndex failure). It steps down when it observes a higher term.
- **Linear conflict backoff:** Replication backs up one entry per retry when logs diverge, which can be slow for very large lags.
- **No security:** No TLS or authentication on client or Raft RPC endpoints.
- **Crash-test scope:** Tests simulate crash-stop failures with `SIGKILL`; they do not simulate power loss, disk write reordering beyond the implemented `fsync` ordering, or arbitrary network partitions.
- **Windows durability caveat:** Directory `fsync` after rename is best-effort and ignored where unsupported.
- **No advanced KV features:** No ranges, transactions, watches, or conditional updates.

## 10. Conclusion

The implementation covers the requested progression: leader election, log replication, a leader-served replicated KV store with linearizable reads and idempotent writes, durable Raft state across crashes, and a complete testing/demo/report package. All 24 automated tests pass, and the demo demonstrates CRUD, follower rejection, leader crash recovery, node restart, and full-cluster persistence end to end.
