# Raft KV Control Room

**A local Python visual frontend for the existing three-node Node.js Raft KV backend.**

## Overview

The Raft KV Control Room is a dark-themed operations dashboard built with **Streamlit**, **pandas**, **NumPy**, and **Matplotlib**. It makes the Raft backend's behavior visible and testable through a local-only Python interface.

> **Important:** The backend source files are **untouched** for this frontend. The dashboard calls only `GET /status` and `POST /kv/{get,set,delete}`, plus optional read-only `raft-state.json` reads.

## Stack

- **Shell/UI:** Streamlit (1.58.0) with custom CSS and HTML card components
- **Charts/topology:** Matplotlib (`Agg` backend, embedded via `st.pyplot`)
- **Data:** pandas for telemetry/trace tables; NumPy for timelines and progress geometry
- **HTTP:** httpx (0.28.1) for concurrent status polling and KV calls
- **Tests:** pytest (added to `requirements-dev.txt`)

**Environment check:** Python 3.14.3, pandas 3.0.3, numpy 2.4.4, Streamlit 1.58.0, httpx 0.28.1, Pillow 12.1.1, matplotlib 3.11.2, pytest 9.2.0 are installed.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Start the Streamlit server (from frontend/)
python -X utf8 -m streamlit run app.py \
    --server.port 8501 \
    --server.headless true

# 3. Open your browser at http://localhost:8501

# 4. (Optional) Run in preview mode with fixture data:
RAFTVIZ_PREVIEW=1 python -X utf8 -m streamlit run app.py \
    --server.port 8501 --server.headless true
```

## Pages

The dashboard has 5 pages, accessible via the custom sidebar navigation:

| Page | URL Path | Description |
|------|----------|-------------|
| **Command Center** (default) | `/` / `command-center` | Cluster verdict, node cards, topology, replication chart, timeline, events feed |
| **KV Workbench** | `/kv-workbench` | Perform and understand KV operations (set/get/delete) through the real leader-only protocol |
| **Timeline & Elections** | `/timeline` | Leadership history, term progression chart, observed changes table, replication history |
| **Persistence & Recovery** | `/persistence` | Read-only snapshot inspector, disk vs live comparison, log map, recovery checklist |
| **Scope & Notes** | `/scope` | Feature map, limitations, and scope notes (accessible from sidebar) |

**Note:** The built-in Streamlit navigation is hidden (`position="hidden"`) with a custom sidebar. Deep links (`/kv-workbench`, `/timeline`, `/persistence`, `/scope`) all work. The home page serves as the default Command Center.

## Preview Mode

Set `RAFTVIZ_PREVIEW=1` to run the dashboard with **fixture-seeded data** instead of a live cluster. In preview mode:

- KV calls are **disabled** (form uses fixture-seeded data)
- Run/Replay buttons are disabled
- A "PREVIEW · fixture scenario" badge appears in the sidebar
- A 9-minute deterministic scenario plays out over the course of the session
- All 5 pages render with fixture-backed telemetry

```bash
RAFTVIZ_PREVIEW=1 python -X utf8 -m streamlit run app.py \
    --server.port 8501 --server.headless true
```

## Navigation

The app uses **custom sidebar navigation** instead of Streamlit's built-in `st.navigation`:

- Brand (`R/3`) and active page buttons live in the sidebar
- Active page is `type="primary"` with amber left inset
- Deep links (`/kv-workbench`, `/timeline`, `/persistence`, `/scope`) still work
- Home page has `url_path="command-center"` and `default=True`
- Root `/` serves the Command Center

## CLI & Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `RAFT_CONFIG` | `1 → localhost:5001, 2 → localhost:5002, 3 → localhost:5003` | Custom cluster configuration (JSON or Python dict) |
| `RAFT_DATA_DIR` | `./data` (relative to repo root) | Directory containing `node-<id>/raft-state.json` files |
| `RAFTVIZ_PREVIEW` | (unset) | If set to `1`, runs with fixture-seeded data |
| `RAFTTVIZ_VERIFY` | (unset) | (for future real-cluster verification) |

## Data Access Limitations

- **Backend untouched:** The Node.js Raft KV backend is never modified or reverted
- **API calls only:** The frontend calls `GET /status` and `POST /kv/{get,set,delete}` only
- **No admin/fault-injection:** No cluster-wide key listing, no fault injection buttons
- **Read-only disk inspector:** `raft-state.json` files are read-only; never created, deleted, or repaired
- **Local-only:** Bind to localhost by default; no auth/TLS
- **Fixed 3-node cluster:** Configuration comes from `RAFT_CONFIG` or `config.js` defaults

## Screenshots

Design sheet and page screenshots are available in `frontend/docs/`:
- `design-sheet.png` — Matplotlib tokens + all 8 charts rendered from fixture data
- `shots-preview/` — Preview mode screenshots for all 5 pages

Run the screenshot harness from `frontend/`:

```bash
python -X utf8 scripts/capture_screenshots.py --out docs/screenshots --viewport 1440x900
```

## Tests

Run the test suite from `frontend/`:

```bash
python -X utf8 -m pytest tests/ -v --tb=short
```

Test coverage includes:

- **test_http_clients.py** — Mock transport tests for auto-route, 409 leader-hint redirect, no retry on 400, bounded deadline, raw probe never retries
- **test_validation.py** — Key/requestId validation, dump_request_body
- **test_persistence.py** — format_bytes, load_config, DiskNodeState, fixture data roundtrip
- **test_charts.py** — Smoke render all 8 charts + empty/offline/corner cases
- **test_derive.py** — Verdict branches, lag flags, event detection, JSON validation

Expected results: `python -X utf8 -m pytest` passes all 50+ tests.

## Real-Cluster Verification

To verify against a real three-node Node.js cluster:

```bash
# 1. Start 3-node cluster on temp ports (outside repo)
#    env RAFT_CONFIG, RAFT_DATA_DIR pointing outside repo

# 2. Start Streamlit instance (preview off)
python -X utf8 -m streamlit run app.py --server.port 8501 --server.headless true

# 3. Verify:
#    - Auto-route, 409 follower raw probe, failover
#    - Leader kill + retry trace, no-quorum 503 with leader still reporting leader
#    - Duplicate requestId replay (cached result, new index)
#    - Restart recovery/KV restoration
#    - Persistence inspector, corrupt-state path
#    - Sidebar pause/interval, demo of live controls

# 4. Stop servers when done.
```

## Design Sheet

The visual design sheet (`docs/design-sheet.png`) shows theControl Room tokens alongside all 8 Matplotlib charts, rendered from fixture data for design review without a running cluster.

Generated with:

```bash
python -X utf8 scripts/render_designs.py --out docs/design-sheet.png
```

## License

This frontend is generated for the Raft KV project. The Node.js backend remains the authoritative source and is completely untouched.
