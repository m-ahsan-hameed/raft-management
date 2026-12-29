# Raft KV Store

A small, dependency-free Raft key-value store in Node.js. Three nodes elect a leader, replicate a command log, apply committed entries to an in-memory key-value state machine, and persist Raft term, vote, and log state to disk.

## Features

- Leader election with randomized timeouts and persisted terms/votes.
- Log replication with serialized per-peer AppendEntries and majority commitment.
- Linearizable `get` through the leader using a ReadIndex-style barrier.
- Leader-only `set`, `get`, and `delete` API with follower leader hints.
- Idempotent writes through client-supplied `requestId` values.
- Client-side leader discovery and retry across failures.
- Crash-safe Raft persistence using atomic JSON snapshots.
- Automated unit, integration, persistence, and crash tests, plus a runnable demo.

See [REPORT.md](REPORT.md) for the design, correctness arguments, test matrix, demo transcript, and limitations.

## Requirements

- Node.js 18 or newer (developed and tested on Node.js 24).
- No third-party dependencies and no `npm install` step.

## Project layout

| File | Purpose |
|---|---|
| `server.js` | HTTP server, RPC routing, KV API, startup load |
| `raft.js` | Elections, replication, commit/apply, ReadIndex reads, persistence calls |
| `state.js` | Volatile Raft state, restored fields, KV state containers |
| `kv.js` | Command validation, deterministic state machine, request deduplication |
| `storage.js` | Atomic JSON snapshot persistence and validation |
| `rpc.js` | JSON-over-HTTP Raft RPC helper |
| `client.js` | Leader-aware client library and CLI |
| `config.js` | Node URL mapping (`1..3` → ports `5001..5003`) |
| `scripts/demo.js` | Self-contained demonstration script |
| `test/` | Automated test suites and cluster helper |

## Quick start

Start three nodes, one per terminal, from the project directory:

```powershell
node server.js 1
```

```powershell
node server.js 2
```

```powershell
node server.js 3
```

Within 1.5–3 seconds one node prints a line like:

```text
*** node 2 is LEADER for term 1 ***
```

Use the CLI client from another terminal:

```powershell
node client.js set greeting hello
node client.js get greeting
node client.js set counter 42
node client.js delete greeting
node client.js get greeting
```

The CLI stores JSON literals as JSON values (`42`, `true`, `null`, `{"a":1}`) and other text as strings. `get` misses return `{"ok":true,"found":false}`.

Check cluster state with:

```powershell
Invoke-RestMethod http://localhost:5001/status
Invoke-RestMethod http://localhost:5002/status
Invoke-RestMethod http://localhost:5003/status
```

Each status includes `role`, `term`, `votedFor`, `leaderId`, `commitIndex`, `lastApplied`, `logLength`, and `ready`.

## HTTP API

### Client endpoints (leader only)

| Endpoint | Body | Success response |
|---|---|---|
| `POST /kv/set` | `{"key":"k","value":<json>,"requestId":"optional"}` | `{"ok":true,"index":N}` |
| `POST /kv/get` | `{"key":"k"}` | `{"ok":true,"found":true,"value":<json>}` or `{"ok":true,"found":false}` |
| `POST /kv/delete` | `{"key":"k","requestId":"optional"}` | `{"ok":true,"index":N,"deleted":true\|false}` |

Keys must be non-empty strings. Values may be any JSON value. Clients always generate a fresh UUID `requestId` for each write and reuse it on retries; repeating a `requestId` returns the cached result without applying the mutation again.

Errors:

- `400` — invalid JSON or invalid request fields (`invalid_request`)
- `409` — this node is not the leader; response includes `leaderId` (`not_leader`)
- `503` — no quorum/leadership confirmation, or the server-side wait timed out (`unavailable`)
- `404` — unknown route

### Internal and diagnostic endpoints

- `POST /requestVote` — Raft RequestVote RPC
- `POST /appendEntries` — Raft AppendEntries RPC
- `GET /status` — local diagnostic status (not a leader-forwarding endpoint)

## Persistence

Each node stores its durable Raft state at:

```text
data/node-<id>/raft-state.json
```

The file contains `version`, `currentTerm`, `votedFor`, and the full `log`. Saves write a temporary file, `fsync` it, and atomically rename it over the previous state.

- **Persisted:** `currentTerm`, `votedFor`, `log`
- **Rebuilt after restart:** `commitIndex`, `lastApplied`, the KV `Map`, and applied-request results (by replaying the committed log)
- **Volatile:** `role`, `leaderId`, `nextIndex`, `matchIndex`

A missing file starts a fresh node. A corrupt or invalid file causes startup to fail rather than silently resetting Raft state.

Useful environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `RAFT_DATA_DIR` | `./data` | Root directory for per-node state |
| `RAFT_CONFIG` | built-in localhost mapping | JSON object mapping node IDs to URLs |
| `RAFT_HEARTBEAT_MS` | `500` | Leader heartbeat interval |
| `RAFT_ELECTION_MIN_MS` | `1500` | Minimum election timeout |
| `RAFT_ELECTION_JITTER_MS` | `1500` | Random election jitter |
| `RAFT_RPC_TIMEOUT_MS` | `500` | Per-RPC HTTP timeout |
| `RAFT_REQUEST_TIMEOUT_MS` | `4000` | Server-side write/read waiter timeout |

To reset a local cluster, stop all nodes and delete the data directory:

```powershell
Remove-Item -Recurse -Force .\data
```

## Testing

Run the full suite:

```powershell
npm test
```

Run only crash tests:

```powershell
npm run test:crash
```

Current suite: **24 passing tests**.

| File | Tests | Coverage |
|---|---:|---|
| `test/kv.test.js` | 5 | State machine, validation, overwrite/delete, idempotency |
| `test/integration.test.js` | 4 | Leader CRUD, follower hints, failover, retries, no-quorum behavior |
| `test/storage.test.js` | 7 | Snapshot round-trip, atomic replacement, invalid/corrupt files |
| `test/persistence.test.js` | 5 | Vote/term durability, append durability, full restart, corrupt startup |
| `test/crash.test.js` | 3 | Uncommitted-entry truncation, repeated crash cycles, lagging-node recovery |

Tests spawn isolated clusters on free ports with temporary data directories, shortened timeouts, and `SIGKILL` process crashes. No manually running nodes are required.

## Demo

Run the self-contained demonstration:

```powershell
npm run demo
```

The demo starts a temporary three-node cluster, demonstrates CRUD through the leader, follower rejection, leader `SIGKILL` and failover, restart of the crashed node from disk, and a full-cluster restart. It prints numbered checks, exits nonzero on failure, and always cleans up its child processes and temporary data directory.

A sample transcript is included in [REPORT.md](REPORT.md).

## Limitations

- KV and applied-request state are rebuilt from the committed log on startup; there is no separately persisted state-machine snapshot.
- No log compaction or snapshots yet, so the full log is rewritten on each persistence operation and grows without bound.
- Fixed three-node configuration; no dynamic membership.
- No authentication or TLS.
- Leaders without a quorum fail writes/reads through timeouts and ReadIndex, but do not proactively step down solely due to lost quorum.
- Crash tests use process kills; they do not emulate power loss, disk corruption during `fsync`, or arbitrary network partitions.
