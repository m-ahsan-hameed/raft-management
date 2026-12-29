# Frontend Plan — Raft KV Control Room

> **Status:** Proposal for review. No frontend application code has been written yet.
>
> **Working title:** Raft KV Control Room
>
> **Scope:** A local Python visual frontend for the existing three-node Node.js Raft KV backend. The backend stays unchanged for the core scope.

---

## 1. What we are building

A local, Python-based operations dashboard and KV workbench that makes the Raft backend's behavior visible and testable:

- See which node is leader, each node's role and term, and whether the cluster has observed quorum evidence.
- Watch replication and application progress using the backend's real index fields.
- Perform `set`, `get`, and `delete` operations through a client that mirrors `client.js` routing, retries, and idempotency.
- Inspect leader hints, retries, timeouts, and request IDs during real failures.
- Observe restarts and recovery when nodes are stopped, killed, or restarted externally.
- Read persisted Raft snapshots in read-only mode to visualize the durable log.

### Design principles

1. **Honest telemetry.** Only display data the backend exposes or the frontend directly observes. Anything inferred from polling is labeled as inferred/observed, never presented as an internal Raft fact.
2. **Follow the backend contract.** Use only existing endpoints and status codes. Do not invent endpoints, admin actions, or hidden behavior.
3. **Show state, not decoration.** Every card, chart, and badge maps to a Raft or KV concept in the backend.
4. **Degrade visibly.** Offline nodes, elections, no-quorum leaders, corrupt disk state, and missing disk access each get a deliberate UI state.
5. **Local-first security.** The backend has no auth or TLS, so the dashboard binds explicitly to localhost by default and never exposes credentials.

### Explicit non-goals

- No node start/stop/restart buttons, fault injection, or network partition controls. The backend has no admin API; failures are produced externally (terminals, `npm run demo`, test scripts).
- No calls to internal Raft RPC endpoints (`/requestVote`, `/appendEntries`) from the frontend.
- No cluster-wide key browser or range queries. The backend has no key-listing endpoint.
- No membership editor, auth UI, TLS setup UI, or multi-cluster management.
- No direct writes to `raft-state.json` or any data file.
- No fake live data. Fixture-backed previews are badge-labeled and separate from live mode.

---

## 2. Backend contract the frontend must respect

### 2.1 Cluster and status

- Fixed three-node cluster. Configuration comes from `RAFT_CONFIG` if set, otherwise `config.js` defaults: `1 → localhost:5001`, `2 → localhost:5002`, `3 → localhost:5003`.
- `GET /status` is a **local** diagnostic call. It works on any reachable node and is not forwarded to the leader.
- `/status` fields:

  | Field | Meaning | Frontend implication |
  |---|---|---|
  | `id` | Node ID | Node cards and topology |
  | `role` | `follower`, `candidate`, or `leader` | Role badges, timeline, topology |
  | `term` | Current Raft term | Term step chart, consistency checks |
  | `votedFor` | Node ID or `null` | Node detail table |
  | `leaderId` | Known leader ID or `null` | Leader discovery, consistency checks |
  | `commitIndex` | Highest known committed log index | Replication progress |
  | `lastApplied` | Highest log index applied to KV state | Apply lag = `commitIndex - lastApplied` |
  | `logLength` | Current last log index (sentinel at index `0` excluded) | Log length, uncommitted tail = `logLength - commitIndex` |
  | `ready` | `true` only when a **leader** has committed an entry from its current term and has applied through `commitIndex` | Leader readiness only; followers always report `false`, which is **not** an error |

- A leader that loses quorum **stays** `role: "leader"` locally. It does not step down proactively. Reads and writes fail with `503 unavailable` after timeout. The UI must distinguish "reports leader" from "has quorum evidence".
- A node that has just restarted starts with `commitIndex = 0`, `lastApplied = 0`, an empty KV map, and its persisted log. Its indices recover as it hears from a leader; this is normal recovery, not corruption.

### 2.2 KV endpoints

All KV operations are leader-only.

| Endpoint | Request | Success `200` | Meaning |
|---|---|---|---|
| `POST /kv/set` | `{key, value, requestId?}` | `{ok: true, index}` | Entry persisted, replicated to a majority, committed, applied. `index` is the committed entry's log index. |
| `POST /kv/get` | `{key}` | `{ok: true, found: true, value}` or `{ok: true, found: false}` | Linearizable ReadIndex-style read on the leader after majority confirmation and application. |
| `POST /kv/delete` | `{key, requestId?}` | `{ok: true, index, deleted}` | `deleted` reflects whether the key existed when the command was first applied. |

Error responses:

| HTTP | `error` | Extra fields | Frontend behavior |
|---|---|---|---|
| `400` | `invalid_request` | `message` | Do not retry. Show validation message next to the field/result. |
| `409` | `not_leader` | `leaderId`, `message` | Auto-route mode follows `leaderId`; raw probe shows it unchanged. |
| `503` | `unavailable` | `leaderId`, `message` | Auto-route mode retries until its deadline; show final failure and attempts. Covers no quorum, failed leadership confirmation, and waiter timeouts. |
| `404` | `not_found` | `message` | Surface as an unexpected/route-mismatch error. |
| `500` | `internal_error` | `message` | Surface as a backend error with technical detail collapsed. |

Validation rules to honor in the form and request builder:

- `key`: non-empty string.
- `value`: required for `set` (even if `null`); any JSON value (string, number, boolean, `null`, array, plain object); finite numbers only; no circular references; nesting depth limit 100.
- `requestId`: optional non-empty string, at most 256 characters.
- Python's `json` must be called with `allow_nan=False`; reject `NaN` / `Infinity` before sending.

### 2.3 Idempotency and retries

- `client.js` generates a fresh UUID once per write operation and sends the same `requestId` on every retry attempt.
- Deduplication happens at **apply time**. A later resubmission with the same `requestId` can append another log entry, but the cached result is returned and the KV map is not mutated again.
  - Example: after a successful delete, resubmitting the same `requestId` still returns `deleted: true` even though the key is already gone.
  - The returned `index` on a resubmission is the new duplicate entry's index, not the original index. The HTTP response does not include a `duplicate` flag; the UI should explain the semantics without claiming it observed an internal dedupe flag.
- The frontend's normal operation mode mirrors `client.js`:
  - Try the cached leader first, then other configured nodes.
  - On `409`, immediately jump to the hinted leader (short delay, capped at 20 ms).
  - Retry loop: 10 s overall deadline, 2 s per-attempt timeout, backoff 50 ms doubling to 300 ms.
  - Reads are safe to retry across nodes; writes reuse one `requestId` for the whole operation.
  - `400 invalid_request` is never retried.
- Diagnostic raw-probe mode sends one request to one selected node with no redirects or retries. Its timeout must exceed the backend waiter timeout (default 4 s, so use at least 6–8 s) so the real `409` or `503` response body can be observed.

### 2.4 Persistence

- Path: `RAFT_DATA_DIR/node-<id>/raft-state.json` (default `./data`). File schema version 1: `{version, currentTerm, votedFor, log}`.
- Persisted: term, vote, full log. Rebuilt after restart: `commitIndex`, `lastApplied`, KV map, dedupe cache. Volatile: role, leader info, `nextIndex`, `matchIndex`.
- Saves validate the full snapshot, write a temp file, `fsync`, and atomically rename over the previous file. Directory `fsync` is best-effort.
- Corrupt or invalid state prevents startup and exits with an error. The live HTTP API cannot report that error.
- No log compaction or state-machine snapshots; the log is rewritten in full on each persistence mutation.
- Frontend access to persisted state is an **optional, read-only local inspector**. It works only when the dashboard runs on the same host/filesystem as the nodes. It never edits, deletes, or creates files. `fsync` and atomic rename are backend guarantees and are not independently verifiable from the UI.
- If disk access is unavailable, the page reports why and keeps all live status pages working.

### 2.5 Transport constraints

- The backend sends no CORS headers. A Python server-side data layer avoids browser CORS issues and keeps all HTTP calls in one place.
- No auth/TLS: run Streamlit locally (`localhost`) and show a local-only notice.

---

## 3. Stack and architecture

### 3.1 Chosen stack

- **Shell/UI:** Streamlit (installed: 1.58.0) with custom CSS and small HTML card components.
- **Charts/topology:** Matplotlib (`Agg` backend, embedded via `st.pyplot`; also exportable PNG/SVG for the design sheet).
- **Data:** pandas for telemetry/trace tables and derived frames; NumPy for timelines, index arrays, and progress geometry.
- **HTTP:** httpx (installed: 0.28.1) for concurrent status polling and KV calls.
- **Tests:** pytest (to add to `requirements-dev.txt`).
- **Offline-friendly:** no CDN fonts, chart libraries, or JS frameworks. Visual identity comes from CSS, inline SVG badges, and a shared Matplotlib theme.

Environment check: Python 3.14.3, pandas 3.0.3, numpy 2.4.4, Streamlit 1.58.0, httpx 0.28.1, Pillow 12.1.1 are installed. `matplotlib` and `pytest` are not currently installed and will be added to the frontend requirements.

### 3.2 Runtime architecture

```text
Browser
  │  Streamlit session
  ▼
Streamlit process (frontend/app.py)
  ├─ ClusterMonitor thread ──────► GET /status on nodes 1..3 (concurrent, periodic)
  │     └─ TelemetryStore (thread-safe ring buffers → pandas snapshots)
  ├─ LeaderAwareKVClient ────────► POST /kv/set | /kv/get | /kv/delete
  ├─ RawProbeClient ─────────────► single-node diagnostic POST (no retries)
  ├─ Derivation layer (pandas/NumPy) → verdict, progress, events, traces
  ├─ Charts (Matplotlib Agg) + HTML/CSS cards (Streamlit)
  └─ ReadOnlyStateInspector ─────► raft-state.json files (optional, local, read-only)
```

Key decisions:

- **Monitoring runs on a background thread** shared through Streamlit's resource cache. HTTP polling does not block form input, and telemetry does not depend on widget reruns.
- **Live panels refresh in isolated Streamlit fragments** (`run_every=...`), separate from the KV form so typing and widget state are never reset by a poll tick.
- **Sampling:** 1 s default, selectable 0.5 s / 1 s / 2 s / 5 s; per-node request timeout ~0.4 s; polls run concurrently across nodes. Sampling can be paused/resumed.
- **Retention:** ring buffers in memory (default: 1,800 samples per node = 30 min at 1 s; 500 request attempts). History resets when the dashboard process restarts. Optional CSV export of telemetry/traces via pandas.
- **Timestamps:** stored in UTC by the frontend, displayed in local time with the label "sampled by frontend"; node clocks are not involved.
- **All data is observations of the existing API** except the clearly separated, optional read-only disk inspector.

### 3.3 Planned file layout

```text
frontend/
  PLAN.md
  README.md
  requirements.txt
  requirements-dev.txt
  app.py                          # Streamlit entrypoint and navigation
  raftviz/
    __init__.py
    config.py                     # RAFT_CONFIG, RAFT_DATA_DIR, defaults, constants
    models.py                     # StatusSnapshot, Attempt, RequestResult, ObservedEvent
    http_clients.py               # LeaderAwareKVClient, RawProbeClient, StatusPoller
    monitor.py                    # ClusterMonitor thread + TelemetryStore ring buffers
    derive.py                     # pandas/NumPy frames, verdicts, event detection
    persistence.py                # read-only disk snapshot inspector
    theme.py                      # design tokens, CSS injection, Matplotlib rcParams
    charts/
      topology.py
      replication.py
      timeline.py
      requests.py
      logmap.py
    ui/
      components.py               # verdict banner, node cards, badges, KPI tiles
      overview.py                 # Command Center
      workbench.py                # KV Workbench + trace
      timeline.py                 # Timeline & Elections
      persistence.py              # Persistence & Recovery
      scope.py                    # Scope, feature map, limitations
  fixtures/                       # clearly labeled sample telemetry for preview/tests
  scripts/
    render_designs.py             # renders the visual design sheet using fixtures
  tests/
    test_http_clients.py
    test_derive.py
    test_persistence.py
    test_charts.py
```

---

## 4. Information architecture and screen designs

Persistent sidebar:

- Cluster identity/config (`RAFT_CONFIG`, default 3 localhost nodes).
- Live indicator ("LIVE · updated 0.3 s ago" vs "PAUSED · last sample 14:02:11"), sampling interval, Pause/Resume.
- Active leader and a compact cluster verdict.
- Navigation: **Command Center**, **KV Workbench**, **Timeline & Elections**, **Persistence & Recovery**.
- Footer: "Local tool · no auth/TLS · backend unchanged" and an expander linking to Scope & Limitations.

### 4.1 Command Center (default page)

Purpose: answer "what is the cluster doing right now?" in one screen.

```text
┌ Cluster verdict banner ─ evidence sentence ─ Live/Paused ─ last poll ─────────┐
│  Healthy / Electing / Quorum unconfirmed / Degraded / Nodes disagree / Offline │
├───────────────────────────────────────────────────────────────────────────────┤
│ KPI tiles: Leader · Term · Reachable · Quorum evidence · Max commit index     │
├───────────────────────────────┬───────────────────────────────────────────────┤
│ Node cards (3)                │ Topology & consistency (Matplotlib)           │
│ role · term · leader ·        │ leader ring · inferred consistency links ·    │
│ commit/apply/log progress     │ down nodes hatched · evidence caption         │
├───────────────────────────────┴───────────────────────────────────────────────┤
│ Replication progress (Matplotlib)                                             │
│ per-node lanes: lastApplied → commitIndex → logLength, apply lag, tail        │
├───────────────────────────────────────────────────────────────────────────────┤
│ Leadership & term timeline (Matplotlib)  |  Observed events feed (last 8)     │
└───────────────────────────────────────────────────────────────────────────────┘
```

- **Verdict banner** is the first read: plain-language state plus evidence, e.g. "Node 2 is leader in term 4; nodes 1 and 3 reach the same term and name node 2. Leader is ready." Never just "OK".
- **Node cards:** role chip (leader/follower/candidate), term, `votedFor`, `leaderId`, `commitIndex`, `lastApplied`, `logLength`, and `ready` (displayed as "Leader ready" for leaders; neutral "—" for followers, never a red failure), plus last-seen time and per-node status latency. Unreachable nodes show a hatched/offline card, not stale numbers as live.
- **Topology diagram:** fixed three-node layout. Leader has a distinct outer ring and crown/label; followers and candidates have distinct shapes/colors. Links encode *inferred consistency* from `/status` (same term + matching `leaderId`), not observed RPC traffic. Unreachable nodes are dashed/hollow. No leader → no invented links.
- **Replication progress:** direct labels for all three indices; filled segment = applied through `lastApplied`; committed segment = through `commitIndex`; hatched amber tail = uncommitted log suffix. Shows `apply lag` and `uncommitted tail` numerically. Missing data breaks the lane rather than plotting zero.
- **Leadership & term timeline:** three lanes over the sampling window; colored spans by role, hatched gaps for unreachable, annotations for observed role/leader/term changes. A term step strip/chart sits beneath or alongside.
- **Observed events feed:** derived from sample transitions, e.g. "Node 2 became leader (term 3)", "Node 1 unreachable", "Node 2 back online, term 3", "Node 3 caught up to commit 12". Labeled "Observed via /status polling".

Empty/offline state: helpful setup card with node commands (`node server.js 1|2|3`), configured URLs, last successful poll, and a retry action. Not an error stack trace.

### 4.2 KV Workbench

Purpose: perform and understand KV operations through the real leader-only protocol.

```text
┌ Operation form ────────────────────────┬ Result card ───────────────────────────┐
│ Tabs: Set | Get | Delete               │ Result badge (200/409/503/400/network) │
│ Mode: Auto-route (client.js-like)      │ key · leader used · duration · attempts│
│       Raw single-node probe            │ value / index / deleted / message      │
│ Key [__________]                       │ [Replay same requestId] (after write)  │
│ Value JSON editor (Set only)           │ idempotency note                        │
│ requestId (writes; UUID generated)     ├────────────────────────────────────────┤
│ [Run operation]                        │ Session keys (local only)              │
│                                        │ chips: last op/result, prefill actions │
├────────────────────────────────────────┴────────────────────────────────────────┤
│ Request trace: # · node · endpoint · HTTP/error · leader hint · ms · outcome    │
├──────────────────────────────────────────────┬──────────────────────────────────┤
│ Session request latency chart (Matplotlib)   │ Session summary counts           │
└──────────────────────────────────────────────┴──────────────────────────────────┘
```

Details:

- **Operation form** keeps its state across live refresh ticks.
  - Key input; Set value editor with "Format JSON" and inline parse/type checks; JSON preview (e.g., `object · 3 keys`).
  - Writes always carry a generated UUID shown in a monospace field with copy support. The same ID is reused across every retry of that run.
  - "Replay same requestId" re-runs the last write using its existing ID and explains: mutation is applied at most once, but resubmission can add another log entry and normally returns a new `index`; for deletes, the cached `deleted` value is returned. Observed `logLength`/`commitIndex` before and after are shown when available.
  - Only the last write can be replayed unless the user chooses a custom requestId (≤256 chars); invalid client-side values are blocked before any request, server-side `400` is still surfaced.
- **Mode selector:**
  - `Auto-route` mirrors `client.js` and produces a multi-attempt trace. This is the default and the way normal KV use happens.
  - `Raw single-node probe` targets one selected node once, with no auto-retry and a timeout long enough to receive `409`/`503` bodies. A caption states this is diagnostic and bypasses client retry behavior. Result card shows raw status, JSON body, latency, and leader hint.
- **Result card:**
  - `get`: "Found" with pretty-printed JSON value, or "Not found" (a valid `200`, not an error).
  - `set`: committed entry index.
  - `delete`: committed entry index and whether the key existed at first application.
  - Errors are mapped: 400 validation (field-level), 409 follower/leader hint (with explanation in raw mode), 503 no quorum/leadership not confirmed/timed out (with retry note), network timeout/refused, offline.
- **Request trace:** every HTTP attempt in the operation, including redirects, backoff skips, timeouts, and final outcome. Columns: attempt, timestamp, node, endpoint, HTTP status or error class, error code, `leaderId` hint, client-measured latency, note. This makes leader discovery and retry behavior visible without reading terminal logs.
- **Session latency chart:** frontend-measured request/attempt durations by operation, colored by outcome. Explicitly labeled "client-observed latency, not server-side Raft RPC latency". Shows empty state before the first request.
- **Session keys:** a session-local watchlist of keys the user has touched. It is **not** a cluster key listing; there is no backend endpoint for that. Entries can be stale if other clients change them; "Get" always refetches from the current leader.
- **Explainers (short, inline/expanders):** why a write `200` means committed and applied (not just appended), why reads use a quorum barrier, and what happens when no quorum exists.

Failure scenario walkthroughs this page makes observable (triggered externally):

| Scenario | What the user sees |
|---|---|
| Direct write to follower in raw probe | `409 not_leader`, hint pointing at leader; state unchanged |
| Leader killed | Auto-route trace: timeout/refused on old leader → redirect/retry → success on new leader; timeline shows new leader |
| No quorum | Raw probe shows `503 unavailable` after waiter timeout while leader card still says `leader`; verdict says quorum unconfirmed; polling shows `logLength` growing while `commitIndex` stays flat (uncommitted tail) |
| Duplicate retry | Resubmitting same `requestId` does not change the value/delete result; value stays "first", delete cache still returns `deleted: true` |

### 4.3 Timeline & Elections

Purpose: inspect Raft leadership history over the sampling window.

```text
┌ Leadership timeline: roles per node · unreachable gaps · leader changes ───────┐
├───────────────────────────────────┬────────────────────────────────────────────┤
│ Term progression (step chart)     │ Observed elections & changes table         │
├───────────────────────────────────┴────────────────────────────────────────────┤
│ Replication history (commitIndex / logLength per node over time)               │
├────────────────────────────────────────────────────────────────────────────────┤
│ Glossary: term, votedFor, leaderId, majority, ready, observed vs inferred      │
└────────────────────────────────────────────────────────────────────────────────┘
```

- Full-window role timeline with event annotations.
- Term step chart: one line per reachable node; breaks in unreachable periods; labels show terms.
- Observed changes table: time, node, from → to, term before → after, evidence/notes. Clearly marked "observed transitions"; 1 s polling can miss very short candidate states, so a term jump without a visible candidate state is shown as "term advanced between samples".
- Replication history: `commitIndex`, `lastApplied`, and `logLength` over time, using step/line plots with gaps for unreachable samples. Not cumulative traffic; it is the state fields over time.
- If no election occurred in the window, state "No leadership changes observed in this window."

### 4.4 Persistence & Recovery

Purpose: connect live state to the durable snapshot files and make recovery behavior visible.

```text
┌ Read-only local notice · data directory · [Refresh snapshots] ─────────────────┐
│ Snapshot table: node · file · valid · version · currentTerm · votedFor · log N │
│                 file size · modified · live reachability                       │
├───────────────────────────────────┬────────────────────────────────────────────┤
│ Disk vs live: currentTerm / votedFor / log length side by side                 │
│ Recovery notes and observed restart/catch-up events                            │
├───────────────────────────────────┴────────────────────────────────────────────┤
│ Log map (Matplotlib): rows = nodes, columns = log indices, color = term,       │
│ glyph = op (noop / set / delete / missing); windowed to last N entries        │
├────────────────────────────────────────────────────────────────────────────────┤
│ Log composition per node: stacked counts by op · file-size growth trend        │
└────────────────────────────────────────────────────────────────────────────────┘
```

- **Read-only notice** always visible: "Snapshots are read from disk for display only; files are never modified. If the nodes run on another host, this page is unavailable; live pages still work."
- **Snapshot table:** from `RAFT_DATA_DIR/node-<id>/raft-state.json`: exists/missing, parse/schema status, `version`, `currentTerm`, `votedFor`, log entry count, file size, mtime; plus live reachability (from telemetry) and a difference summary if the file changed since the previous snapshot read (file mtime/size change).
- **Disk vs live comparison:** durable `currentTerm`/`votedFor`/log length vs live `term`/`votedFor`/`logLength`. A follower showing `commitIndex = 0` and `lastApplied = 0` right after restart is highlighted as "restart bootstrap — awaiting leader", not corruption.
- **Log map:** each cell represents one log entry; color encodes term, mark/letter encodes `noop` / `set` / `delete`. Missing cells (disk behind another node) are hatched. Shows the last N entries (default 40, configurable) with exact totals in the caption; index 0 sentinel shown as a boundary marker only. This makes divergence, truncation, and uncommitted tails visible when logs differ on disk.
- **Log composition:** stacked bar of operations per node plus persisted file size; explains no-compaction growth. Values are shown as summaries (op, key, requestId presence); full `set` values are hidden by default behind a "Reveal value preview" toggle, truncated for long values. Local-only prototype data handling.
- **Recovery observation:** explicit checklist that updates from telemetry: disk snapshot present → node reachable → follower synced to leader term → `lastApplied` caught up to `commitIndex`/leader commit. Backed by observed events (e.g., "Node 2 restarted: live term 3, persisted term 3, commitIndex rebuilt 0 → 8"). Frontend cannot know a restart directly from `/status`; it infers "restarted/caught up" from sample transitions and disk metadata.
- **Failure states:** files missing (fresh node), corrupt JSON, schema mismatch (show "invalid persisted state" with file path; backend would fail startup), access denied, directory absent, non-local host. None of these crash the page.
- **No write controls.** Refresh only re-reads files.

### 4.5 Scope & Feature Map

Accessible from the sidebar/footer expander (not a primary workflow page) and mirrored in `frontend/README.md`: a compact table of backend feature → where it appears → data source → limitation. It states current constraints plainly: fixed 3 nodes, no compaction, no check-quorum stepdown, no auth/TLS, no ranges/watches/transactions, linear conflict backoff not observable, atomic/fsync behavior not live-verifiable.

---

## 5. Visual design system

### 5.1 Concept

**Raft Control Room:** a calm, dark operations console with editorial precision — deep ink background, crisp one-pixel borders, monospaced data numerals, warm amber for leadership, cyan for followers, violet for candidates, and clear emerald/coral semantics. It should feel like a purpose-built distributed-systems instrument panel, not a default Streamlit app.

### 5.2 Design tokens

| Token | Value | Use |
|---|---|---|
| `bg/base` | `#0B1220` | Page background |
| `bg/surface` | `#111A2C` | Cards, panels |
| `bg/raised` | `#17233A` | Inputs, hover, table headers |
| `border/subtle` | `#22314C` | Card and chart borders |
| `border/strong` | `#33486B` | Focus, selected |
| `text/primary` | `#E8EEF8` | Headings, key values |
| `text/muted` | `#93A6C4` | Labels, captions |
| `role/leader` | `#F6B84B` | Leader ring, chip, timeline span |
| `role/follower` | `#5BC8FF` | Follower chip, span |
| `role/candidate` | `#B996FF` | Candidate chip, span |
| `state/healthy` | `#3DDC97` | Healthy verdict, consistent links |
| `state/warning` | `#F6B84B` | Unconfirmed, catching up, uncommitted hatch |
| `state/danger` | `#FF6B6B` | Errors, offline verdict, 503 |
| `state/offline` | `#5E6E88` | Unreachable nodes, gaps, hatching |
| `data/applied` | `#2DD4BF` | Applied progress |
| `data/committed` | `#3B82F6` | Committed progress |
| `data/uncommitted` | `#F6B84B` + hatch | Uncommitted log suffix |

- **Palette background:** choose dark as default for the control-room feel and chart contrast; a light token set is intentionally out of scope unless requested.
- **Typography:** UI uses `"Segoe UI", system-ui, sans-serif`; data/code uses `"Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace`; Matplotlib falls back to bundled DejaVu Sans / DejaVu Sans Mono so no downloads are required.
- **Geometry:** 8 px spacing grid; cards ~14 px radius; 1 px borders; generous line-height in tables; no gradients or glass effects beyond a subtle top-edge highlight on the verdict banner.
- **Motion:** minimal. Only a live-status dot and refresh transitions; no distracting chart animation.

### 5.3 Role and state encoding (never color alone)

| Meaning | Color | Shape / label cue |
|---|---|---|
| Leader | Amber | Double ring in topology + "LEADER" chip |
| Follower | Cyan | Filled dot + "FOLLOWER" chip |
| Candidate | Violet | Diamond/triangle + "CANDIDATE" chip |
| Unreachable | Slate | Hollow node, dashed edge, hatched background, "UNREACHABLE" |
| Consistent with leader | Emerald | Solid link, "same term · confirms leader" caption/tooltip |
| Inconsistent view | Amber | Dashed link, term mismatch text |
| Leader without observed quorum | Amber | Verdict text + hollow evidence segment, not just a red "leader" chip |
| Committed vs uncommitted | Blue / amber hatch | Legend + numeric labels near lanes |
| Applied | Teal | Filled bar segment |

### 5.4 Chart specifications (Matplotlib)

All charts share a custom `rcParams` theme: dark transparent canvas, token colors, 1 px borders, no top/right spines, muted grid lines, direct labels, typographic hierarchy (title states the takeaway; subtitle states window/context), source caption. No smoothed/interpolated values over missing samples.

1. **Topology & consistency** (~760 × 380 px): three fixed node positions; role glyphs; leader ring; inferred links with term/consistency caption; per-node mini-labels (term, commit index). Separate legend explains inferred links. Empty state when no nodes reachable.
2. **Replication progress** (~1100 × 320 px): three horizontal lanes on a log-index axis; bar segments applied/committed/uncommitted; markers and direct labels for `lastApplied`, `commitIndex`, `logLength`; annotation for apply lag and uncommitted tail; inaccessible nodes show a "no data" lane.
3. **Leadership & term timeline** (~1200 × 400 px): role spans per node lane, hatched offline gaps, annotated role/leader changes; optional term step strip sharing the time axis. Uses `pandas` resampling/compose logic, broken line segments across gaps.
4. **Term progression** (~620 × 300 px): step lines per node, one marker per observed term change; x = sample time, y = integer term; no line across unreachable gaps.
5. **Replication history** (~1100 × 320 px): `commitIndex`/`lastApplied`/`logLength` traces per node in small multiples or one chart with clear grouping; exact index fields, not a throughput metric. If busy, use three small multiples.
6. **Session request latency** (~620 × 300 px): per-attempt bars/points against sequence or time, colored by outcome; markers for 409 redirects, timeouts, final outcome; subtitle "client-observed, this session".
7. **Log map** (~1200 × 380 px): rows = nodes, columns = log indices (windowed), color = term from a distinguishable cyclic palette (plus numeric term labels where space allows), op glyphs `N` / `S` / `D` / hatch for missing; legend maps colors to disk terms and glyphs to ops. Clearly captioned "read from raft-state.json; last N entries".
8. **Log composition & size** (~620 × 300 px): stacked horizontal bars by op per node, with persisted bytes annotated; supports the no-compaction limitation.

Optional exports: each chart can return both a Matplotlib Figure for Streamlit and a PNG buffer for the design sheet/download.

### 5.5 Streamlit chrome

- Hide default Streamlit header/footer chrome where safe; retain keyboard-accessible native widgets.
- Custom HTML/CSS for the verdict banner, KPI tiles, node cards, status chips, and empty states.
- Tables through styled `st.dataframe` (pandas) with column configuration; numeric columns right-aligned; error codes monospaced.
- Inline SVG icons/badges only (no icon dependency).
- Every panel has a clear empty state, and the sidebar always shows live/paused status truthfully.

---

## 6. Feature coverage matrix

| Backend feature | UI surface(s) | Data source | Honesty / limitation note |
|---|---|---|---|
| Leader election with randomized timeouts | Role timeline, node cards, observed elections table, topology | Polled `/status` | Candidate states are transient; 1 s polling can miss them. Show term jumps as "advanced between samples". |
| Persisted terms and votes | Node cards (`term`, `votedFor`), disk-vs-live table, term history | `/status` + optional disk state | Disk inspector is local-only read-only. |
| Log replication with majority commitment | Replication progress, replication history, log map | `/status` indices + disk log | API exposes no per-peer `nextIndex`/`matchIndex` or RPC traces; UI shows indices, gaps, inferred consistency, disk log only. |
| Current-term no-op / leader readiness | Leader `ready` indicator, verdict | `/status.ready` | Followers always report `false`; displayed neutrally, never as an error. |
| Linearizable reads (ReadIndex-style) | Get result card, request trace, explainer; 503 states | KV endpoint + client timing | Internal ReadIndex phases are not observable; no fabricated heartbeat visualization. |
| Leader-only KV API and follower hints | Auto-route trace, raw follower probe (`409` + `leaderId`), verdict leader selection | KV endpoint responses | Raw probe is explicitly diagnostic; auto mode mirrors client behavior. |
| `set`, `get`, `delete` validation and JSON values | KV form validation, result card, server error mapping | KV endpoint | Client-side checks are convenience; server remains authority. |
| Idempotent writes via `requestId` | RequestId display, auto retry reuse, replay action, trace, explainer | KV endpoint + disk log for duplicate entries if accessible | Replay can append a new log entry; HTTP doesn't expose dedupe flag. UI explains semantics rather than claiming unseen internals. |
| Client-side leader discovery and retries | Auto-route mode, full attempt trace, latency chart | Frontend HTTP client observations | Client-observed timings only; algorithm mirrors `client.js` defaults. |
| Crash-safe atomic persistence | Persistence snapshot table, disk-vs-live, log composition, file size | Read-only local `raft-state.json` + metadata | `fsync`/atomic rename cannot be live-verified; labels describe the backend guarantee. |
| Restart and recovery / replay | Recovery checklist, observed events, commit/apply history, log map | Polled `/status` transitions + disk snapshots | Frontend cannot know a restart happened directly; infers from sampled transitions and disk changes. No restart button. |
| Corrupt-state fail-fast startup | Disk inspector invalid state; offline node state | Local file parse + unreachable status | Live API cannot report startup failure; UI shows corresponding file/offline evidence when available. |
| No log compaction | Log-size / composition chart, counts, scope note | Disk snapshots | Illustrates growth; cannot predict future growth. |
| Fixed membership, no auth/TLS, no quorum-stepdown, linear conflict backoff, limited KV features | Verdict behavior, local-only notice, Scope & Limitations | Backend contract | No UI for membership, auth, ranges, watches, transactions, or forced stepdown. |

---

## 7. Derived semantics and state rules

### 7.1 Cluster verdict (computed, never overclaimed)

Inputs: latest reachable `/status` per node, staleness, and optionally recent KV failures.

1. **Offline:** no reachable nodes.
2. **Identifying the leader:** among nodes reporting `role: leader`, prefer the one with the most same-term supporters (reachable nodes with `leaderId == leader.id` and `term == leader.term`), then the highest term. If multiple distinct leaders remain, show **Nodes disagree** with each leader's evidence; do not hide the conflict.
3. **Electing / no leader observed:** no node reports leader; if any candidate is observed, label "Election in progress"; if followers hint at a leader that is unreachable, label "Leader unreachable — awaiting re-election".
4. **Quorum evidence:** leader itself + supporting peers. Majority is 2 of 3.
   - Less than 2 consistent nodes: **Quorum unconfirmed** (the leader may still be waiting or isolated; mention if recent requests returned 503).
   - 2+ consistent nodes: majority evidence is present.
5. **Leader readiness:** if the chosen leader reports `ready: false`, show "Leader committing current-term no-op / not ready" as a transitional state.
6. **Degraded:** majority evidence present, but at least one node is unreachable, on a different term, naming a different leader, or persistently behind. Describe which node and which condition.
7. **Healthy:** all 3 nodes reachable, same term, same leader ID, leader `ready: true`, and no lag flagged after transient settlement. Copy is "Observed healthy" with evidence, not a guarantee about unseen internals.
8. A reachable former leader with a lower term is labeled "stale leader view"; the majority-backed higher-term leader is shown as active.

Verdict logic lives in pure functions in `derive.py` with unit tests for each state.

### 7.2 Derived metrics

- `uncommitted_tail = logLength - commitIndex`
- `apply_lag = commitIndex - lastApplied`
- `stored_not_applied = logLength - lastApplied`
- `supporters(leader)` = reachable nodes with same `term` and `leaderId == leader.id`
- Reachability counts, max commit index, observed leader changes, distinct observed terms, per-node last-seen age.
- Events are emitted from consecutive samples (role change, reachability change, term change, leader change, catch-up after a restart-like drop). Events include sample timestamps and are described as observed transitions.
- Missing/unreachable data is represented as `NaN`/absent, not `0`; chart lanes break accordingly.

### 7.3 Client rules

- Total operation deadline: 10 s default; per-attempt timeout: 2 s; backoff 50 ms doubling to 300 ms cap; redirect delay ≤20 ms; mirrors `client.js`.
- Node order: cached leader first, then configured nodes in config order.
- On `409` with a different non-null `leaderId`: update cached leader and retry promptly. On `409` with null hint: clear cache and continue rotating.
- On `503`, timeout, connection error, invalid JSON: continue until deadline with backoff; writes keep the same `requestId`.
- On `400 invalid_request`: raise immediately; no further attempts.
- Raw probe: single request, no retry, timeout `max(6 s, RAFT_REQUEST_TIMEOUT_MS + 2 s)` if the env var is known; displays raw status/body/error.
- All attempts are recorded in the trace with sanitized error summaries (no stack traces in primary UI).

### 7.4 UI state and error rules

- Unreachable: card shows offline state, last seen values moved to a dim "last known" line, poll error in tooltip/expander.
- No leader: operations remain available with a clear warning so the user can witness `503` responses and timeouts; auto mode may take up to its deadline.
- Stale/paused: values shown with frozen timestamp; live badge changes to "PAUSED".
- Data directory not accessible: Persistence page shows configuration/path and failure reason; all live pages unaffected.
- Long values/keys: truncated preview with expander; exact JSON displayed on demand.
- Unknown endpoint/status from backend: generic error card with raw body (truncated), never a crash.

---

## 8. Delivery milestones and acceptance criteria

### Milestones

- **M0 — Plan and visual direction (this document).** Confirm stack, theme, scope.
- **M1 — Core data layer.** Config, models, HTTP clients (auto-route + raw probe), monitor thread/store, derivation/verdict/event logic, read-only persistence reader; unit tests against a fake/in-process server or mocked httpx transport.
- **M2 — Design system and design sheet.** Tokens, Matplotlib theme, CSS, fixture telemetry; `render_designs.py` renders representative screen/chart mockups for review without a running cluster.
- **M3 — Command Center.** Verdict banner, node cards, topology, replication chart, timeline, events feed; live/pause controls; offline states.
- **M4 — KV Workbench.** Form/validation, auto and raw modes, result card, replay, trace table, latency chart, session keys.
- **M5 — Timeline & Elections + Persistence & Recovery.** History charts, observed changes, disk inspector, log map, recovery checklist; Scope panel.
- **M6 — Polish, docs, verification.** README, screenshots, end-to-end pass on real clusters, accessibility/responsive pass at 1440×900 and 1280×800.

### Acceptance criteria

1. ✅ Backend source files are untouched for P0; the frontend calls only `GET /status` and `POST /kv/{get,set,delete}` plus optional read-only disk reads.
2. ✅ Works with the normal three-node local cluster from the repo README and with 0/1/2/3 nodes running; no uncaught exceptions on unreachable nodes or malformed responses.
3. ✅ Auto-route behavior matches `client.js` semantics, verified by tests: 409 leader-hint redirect, one requestId reused across retries, no retry on 400, bounded overall deadline, raw probe never retries.
4. ✅ `/status` polling is concurrent, non-overlapping, pausable, and keeps forms unaffected; history gaps are displayed truthfully.
5. ✅ Persistence inspector never writes/deletes files and fails soft on missing/corrupt/unreadable paths.
6. ✅ Unit tests cover verdict branches, derived metrics, event detection, JSON validation, HTTP clients, and persistence parsing; chart smoke tests render headlessly with `Agg`; fixture rendering produces the design sheet.
7. ⚠️ Manual end-to-end checks pending: healthy cluster, follower 409 probe, leader kill + failover + retry trace, no-quorum 503 with leader still reporting leader, duplicate requestId replay, node restart/catch-up, full-cluster restart and KV restoration, corrupt-state/unreachable disk path.
8. ✅ Every chart has title, context/time window, legend/direct labels, empty/offline state, and non-color cues; live vs paused vs preview badges are always truthful.
9. ✅ Sidebar/footer includes local-only/no-auth notice; Scope panel lists all limitations; README documents run commands, env vars, and data handling.

---

## 9. Decisions to confirm before implementation

1. **Stack:** Streamlit shell + server-side Python + Matplotlib charts (recommended; installed and fits the requested stack). Alternative: FastAPI + static HTML/JS shell using the same Python data layer, or image-only mockups.
2. **Theme:** dark "Control Room" (recommended) vs light "Lab Notebook". A tokenized theme keeps a later light variant inexpensive.
3. **Persistence inspector:** include the optional read-only local disk panel (recommended, gives log/recovery visuals) vs keep the frontend strictly API-only (then the log map/recovery visuals shrink to live index charts).
4. **Backend changes:** keep backend untouched (recommended). Deeper internals (per-peer replication indices, RPC latency, log via API) would require optional future backend endpoints and are out of scope now.

**Next step after confirmation:** build M1–M2 first — core data layer plus fixture-backed visual design sheet — so the look and state logic can be reviewed before wiring every page.
