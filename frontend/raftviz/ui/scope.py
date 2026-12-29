"""Scope & Notes — feature map, data handling, and honest limitations (hidden reference page)."""

from __future__ import annotations

import streamlit as st

from ..config import FIXTURE_DATA_DIR, REPO_ROOT
from . import get_runtime
from .components import chip, esc, html_table, live_pill, notice, page_header

DESCRIPTION = (
    "What this dashboard covers, where each backend feature appears, what it is allowed to call, and what it cannot "
    "honestly claim. This page is a reference — the four workflow pages are in the sidebar."
)

_MATRIX = [
    (
        "Leader election with randomized timeouts",
        "Role timeline, node cards, topology, observed transitions table",
        "Polled <code>GET /status</code>",
        "Candidate states are transient; periodic polling can miss them. A term jump without a sampled candidate is shown as “term advanced between samples”.",
    ),
    (
        "Persisted terms and votes",
        "Node cards (<code>term</code>, <code>votedFor</code>), term progression, disk-vs-live table",
        "<code>/status</code> + optional read-only disk snapshot",
        "Disk inspector is local-only and read-only; live and disk reads are not atomic, so transient differences are expected.",
    ),
    (
        "Log replication with majority commitment",
        "Replication progress, replication history, disk-vs-live, log map",
        "<code>/status</code> indices + persisted log",
        "The API exposes no per-peer <code>nextIndex</code>/<code>matchIndex</code> or RPC traces. The UI shows observed indices and the durable log only; consistency links are inferred.",
    ),
    (
        "Current-term no-op / leader readiness",
        "Leader <code>ready</code> indicator, cluster verdict, persistence checklist",
        "<code>/status.ready</code>",
        "Followers always report <code>false</code>; shown neutrally as “ready n/a”, never as an error.",
    ),
    (
        "Linearizable reads (ReadIndex-style)",
        "Get result card, request trace, explainer, 503 states",
        "KV endpoint + client-observed timing",
        "Internal ReadIndex phases are not observable; no heartbeat or barrier visualization is fabricated.",
    ),
    (
        "Leader-only KV API and follower hints",
        "Auto-route trace, raw single-node probe (409 + <code>leaderId</code>), verdict leader selection",
        "KV endpoint responses",
        "Raw probe is diagnostic: one request, one node, no redirects or retries. Auto-route mirrors <code>client.js</code>.",
    ),
    (
        "set / get / delete validation and JSON values",
        "KV form checks, result card, server-side 400 mapping",
        "KV endpoint",
        "Client-side checks are convenience only; the server remains the authority. Non-finite numbers are rejected before sending.",
    ),
    (
        "Idempotent writes via requestId",
        "requestId field, auto-retry reuse, replay action, request trace, explainer, persisted duplicate entries",
        "KV endpoint + optional disk log",
        "Deduplication happens at apply time. Replay can append a new entry and returns the cached result with a new index; the HTTP response has no duplicate flag, so the UI never claims to have seen one.",
    ),
    (
        "Client-side leader discovery and retries",
        "Auto-route mode, raw probe mode, full request trace, session latency chart",
        "Client-observed HTTP attempts",
        "Mirrors <code>client.js</code> defaults (10 s overall, 2 s per attempt, 50→300 ms backoff, ≤20 ms redirect, cached leader first). Timings are client-observed, not server-side Raft RPC latency.",
    ),
    (
        "Crash-safe atomic persistence",
        "Snapshot table, disk-vs-live, composition chart, file size",
        "Read-only local <code>raft-state.json</code> + metadata",
        "<code>fsync</code> and atomic rename are backend guarantees; the UI can display size/mtime and temp-file presence but cannot live-verify durability.",
    ),
    (
        "Restart and recovery / replay",
        "Recovery checklist, observed restart/recovery feed, replication history, log map",
        "Polled <code>/status</code> transitions + disk snapshots",
        "A restart cannot be observed directly from <code>/status</code>; it is inferred from reachability transitions, zeroed commit/apply indices, and disk metadata. No restart button exists.",
    ),
    (
        "Corrupt-state fail-fast startup",
        "Invalid persisted-state notice, snapshot table, node offline card",
        "Local file parse + unreachable <code>/status</code>",
        "The live HTTP API cannot report a startup failure. When the file is readable locally the UI shows the validation error; otherwise the node simply appears unreachable.",
    ),
    (
        "No log compaction",
        "Log composition &amp; file size chart, snapshot observations, scope notes",
        "Disk snapshots",
        "The full log is rewritten on every persistence mutation; the page illustrates growth observed across reads and cannot predict future growth.",
    ),
    (
        "Fixed membership, no auth/TLS, no quorum step-down, limited KV features",
        "Verdict behavior, local-only notices, this page",
        "Backend contract",
        "No UI exists for membership changes, auth, TLS, ranges, watches, transactions, compaction, or forced step-down because the backend has none.",
    ),
]

_NON_GOALS = [
    "No node start/stop/restart buttons, fault injection, or network partition controls — failures are produced externally (terminals, kill, or test scripts).",
    "No calls to internal Raft RPC endpoints (<code>/requestVote</code>, <code>/appendEntries</code>) from the dashboard.",
    "No cluster-wide key browser, range queries, or key listing — the backend has no endpoint for it; the KV Workbench “Session keys” list is a local watchlist of keys you touched.",
    "No direct writes, repairs, deletes, or creations in the backend data directory or any raft-state.json.",
    "No fake live data: preview mode is explicitly badged and separated; KV calls are disabled while preview is on.",
]


def render(back_page=None) -> None:
    runtime = get_runtime()
    config = runtime.config

    st.markdown(
        page_header("Reference", "Scope & Notes", DESCRIPTION, right_html=live_pill(runtime)),
        unsafe_allow_html=True,
    )

    # ---------- Top summary cards ----------
    cards = [
        (
            "What this tool is",
            "<p>A local Python dashboard for the existing three-node Node.js Raft KV backend. It observes the cluster "
            "through the same public HTTP endpoints clients use, lets you run KV operations through a "
            "<code>client.js</code>-equivalent router, and optionally reads persisted snapshots from disk.</p>"
            "<p>It is an <b>observer and client</b>, not an admin console. Root privileges and a running backend are never "
            "required on the dashboard side — an offline cluster is a first-class state.</p>",
        ),
        (
            "Endpoints &amp; data access",
            "<ul>"
            "<li><code>GET /status</code> — polled concurrently on every configured node (default 1 s, 0.4 s timeout).</li>"
            "<li><code>POST /kv/set</code>, <code>POST /kv/get</code>, <code>POST /kv/delete</code> — only when you run or replay an operation.</li>"
            "<li>Local <code>RAFT_DATA_DIR/node-&lt;id&gt;/raft-state.json</code> — read-only inspection for the Persistence page.</li>"
            "<li>Never called: <code>/requestVote</code>, <code>/appendEntries</code>, or any admin endpoint (none exist).</li>"
            "<li>No file is ever created, modified, or deleted by the frontend.</li>"
            "</ul>",
        ),
        (
            "Configuration &amp; data handling",
            "<ul>"
            f"<li><code>RAFT_CONFIG</code> — JSON map of node id → URL (default {esc(_default_nodes_text())}).</li>"
            "<li><code>RAFT_DATA_DIR</code> — data directory for the read-only inspector (default <code>./data</code> relative to the repo root).</li>"
            "<li><code>RAFT_REQUEST_TIMEOUT_MS</code> — backend waiter timeout (default 4000). Raw probe timeout is <code>max(6 s, value + 2 s)</code>.</li>"
            "<li><code>RAFTVIZ_PREVIEW=1</code> — fixture-only preview mode with KV calls disabled.</li>"
            "<li>Telemetry is held in memory only: 1,800 samples per node (~30 min at 1 s) and 500 KV operations; history resets when the dashboard process restarts.</li>"
            "<li>No credentials are collected or stored. The backend has no auth/TLS, so bind and use the dashboard locally only.</li>"
            "</ul>",
        ),
    ]
    cols = st.columns(3, gap="medium")
    for col, (title, body) in zip(cols, cards):
        with col:
            st.markdown(f'<div class="ref-card"><h4>{title}</h4>{body}</div>', unsafe_allow_html=True)

    # ---------- Runtime snapshot of current config ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">This process</div>'
        '<div class="section-sub">Resolved configuration for the dashboard process serving this page.</div></div>',
        unsafe_allow_html=True,
    )
    resolved_rows = [
        ["Mode", chip("PREVIEW · fixture data", "candidate") if runtime.preview else chip("LIVE · polling nodes", "good")],
        ["Nodes", "<br>".join(f"Node {nid} → <span class='mono'>{esc(url)}</span>" for nid, url in config.nodes.items())],
        ["Data directory", f"<span class='mono'>{esc(config.data_dir)}</span>" + (" · bundled fixtures" if runtime.preview else "")],
        ["Request timeouts", f"status {config.status_timeout:g} s · per attempt {config.attempt_timeout:g} s · overall {config.overall_timeout:g} s · raw probe {config.raw_probe_timeout:g} s · backend waiter {config.backend_request_timeout_s:g} s"],
        ["Retention", f"{config.max_samples} samples per node · {config.max_traces} KV operations (in memory)"],
        ["Local-only notice", "Backend has no auth/TLS; keep Streamlit bound to localhost (default <span class='mono'>localhost:8501</span>)."],
    ]
    st.markdown(
        html_table(
            [("setting", ""), ("resolved value", "")],
            [[(f"<b>{label}</b>", "strong"), (value, "")] for label, value in resolved_rows],
        ),
        unsafe_allow_html=True,
    )

    # ---------- Feature coverage matrix ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Backend feature coverage</div>'
        '<div class="section-sub">Every backend feature mapped to where it appears, its data source, and its honest limitation.</div></div>',
        unsafe_allow_html=True,
    )
    matrix_rows = []
    for feature, where, source, limitation in _MATRIX:
        matrix_rows.append(
            [
                (feature, "strong"),
                (where, ""),
                (source, "mono"),
                (f'<span class="faint">{limitation}</span>', ""),
            ]
        )
    st.markdown(
        html_table(
            [("backend feature", ""), ("where it appears", ""), ("data source", ""), ("honesty / limitation", "")],
            matrix_rows,
        ),
        unsafe_allow_html=True,
    )

    # ---------- Non-goals ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Explicit non-goals &amp; constraints</div>'
        '<div class="section-sub">Deliberately absent — adding any of these would require backend changes or dishonest UI.</div></div>',
        unsafe_allow_html=True,
    )
    left, right = st.columns(2, gap="medium")
    with left:
        items = "".join(f"<li>{item}</li>" for item in _NON_GOALS)
        st.markdown(f'<div class="ref-card"><h4>Not built, by design</h4><ul>{items}</ul></div>', unsafe_allow_html=True)
    with right:
        st.markdown(
            '<div class="ref-card"><h4>What would need backend changes</h4><ul>'
            "<li>Per-peer <code>nextIndex</code>/<code>matchIndex</code>, RPC latency and trace endpoints, or a log-inspection endpoint.</li>"
            "<li>Cluster key listing, ranges, watches, or transactions.</li>"
            "<li>Administrative controls (step-down, membership, partitions) or a restart trigger.</li>"
            "<li>Authentication, TLS, or multi-cluster management.</li>"
            "</ul>"
            "<p>The core scope keeps the backend untouched; the only optional deep view is the read-only local "
            "<code>raft-state.json</code> inspector.</p></div>",
            unsafe_allow_html=True,
        )

    st.markdown(
        notice(
            f"<b>Files of record:</b> backend contract in the repository root (<span class='mono'>raft.js</span>, "
            f"<span class='mono'>server.js</span>, <span class='mono'>client.js</span>, <span class='mono'>kv.js</span>, "
            f"<span class='mono'>storage.js</span>); implementation notes in <span class='mono'>{esc(REPO_ROOT / 'frontend' / 'README.md')}</span>; "
            f"fixture data in <span class='mono'>{esc(FIXTURE_DATA_DIR)}</span>.",
        ),
        unsafe_allow_html=True,
    )

    if back_page is not None:
        if st.button("← Back to Command Center", key="scope_back", type="primary"):
            st.switch_page(back_page)


def _default_nodes_text() -> str:
    return '{1: "http://localhost:5001", 2: "http://localhost:5002", 3: "http://localhost:5003"}'
