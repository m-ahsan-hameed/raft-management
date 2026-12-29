"""Persistence & Recovery — read-only inspection of durable Raft snapshots."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import pandas as pd
import streamlit as st

from ..charts import log_composition_figure, log_map_figure
from ..models import NodeStatus
from ..persistence import (
    STATE_FILE_NAME,
    DiskNodeState,
    ReadOnlyStateInspector,
    format_bytes,
    snapshot_entries_frame,
)
from ..theme import plt
from . import age_seconds, fmt_clock, get_runtime, local_now, to_local
from .components import (
    chip,
    dot,
    empty_state,
    esc,
    event_feed_html,
    html_table,
    live_pill,
    notice,
    page_header,
)
from .runtime import Runtime

DESCRIPTION = (
    "Read persisted <code>raft-state.json</code> snapshots from the local data directory and compare them with live "
    "<code>/status</code> fields. This inspector is <b>optional and strictly read-only</b>: it never writes, creates, "
    "deletes, or repairs files. Everything it shows is one local read of the filesystem plus the latest sample."
)

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def render() -> None:
    runtime = get_runtime()
    ss = st.session_state
    config = runtime.config
    node_ids = runtime.node_ids
    now = local_now()

    st.markdown(
        page_header("Persistence & Recovery", "Durable state & recovery", DESCRIPTION, right_html=live_pill(runtime, now=now)),
        unsafe_allow_html=True,
    )

    if runtime.preview:
        st.markdown(
            notice(
                "<b>Preview mode.</b> Snapshots are read read-only from the bundled fixture directory "
                f"<span class='mono'>{esc(config.data_dir)}</span> — not from a live cluster.",
                kind="warn",
            ),
            unsafe_allow_html=True,
        )

    st.markdown(
        notice(
            "<b>Read-only local inspector.</b> Snapshots are read from disk for display only; files are never modified. "
            "It works only when this dashboard runs on the same host/filesystem as the nodes; if the nodes run on another "
            "host, this page is unavailable — live pages still work. <span class='mono'>fsync</span> and atomic rename are "
            "backend guarantees and are not independently verifiable from the UI.",
        ),
        unsafe_allow_html=True,
    )

    # ---------- Read snapshots (read-only) ----------
    inspector = ReadOnlyStateInspector(config.data_dir, node_ids)
    snapshots = inspector.read_all()
    read_at = local_now()
    latest = runtime.latest()
    last_known = runtime.last_known()
    samples = runtime.samples()
    verdict = runtime.verdict(latest, samples)
    events = runtime.events(samples)

    # Track changes since the previous read of this page and observed size history in this session.
    prev_meta = dict(ss.get("ps_prev_meta") or {})
    changes = _compare_previous(snapshots, prev_meta)
    ss["ps_prev_meta"] = {nid: _meta_of(snap) for nid, snap in snapshots.items()}
    history = _record_history(ss.get("ps_history") or [], snapshots, read_at)
    ss["ps_history"] = history[-80:]

    _render_controls(runtime, snapshots, read_at, now)
    _render_access_notices(runtime, config.data_dir, snapshots)

    # ---------- Snapshot table ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Snapshot files</div>'
        '<div class="section-sub">One read of <span class="mono">RAFT_DATA_DIR/node-&lt;id&gt;/raft-state.json</span> per '
        "page render · schema version 1 · live column comes from the latest /status sample.</div></div>",
        unsafe_allow_html=True,
    )
    _render_snapshot_table(runtime, snapshots, latest, last_known, changes)

    # ---------- Disk vs live ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Disk vs. live</div>'
        '<div class="section-sub">Durable <span class="mono">currentTerm</span>, <span class="mono">votedFor</span>, and '
        "log entries next to the latest observed <span class='mono'>/status</span> fields. The two reads are not atomic, "
        "so a mismatch can simply mean a save or a poll happened in between.</div></div>",
        unsafe_allow_html=True,
    )
    _render_disk_vs_live(snapshots, latest, last_known, verdict)

    # ---------- Recovery checklist + events ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Recovery observation</div>'
        '<div class="section-sub">Checklist steps update from the disk read and live telemetry. The frontend cannot know a '
        "restart directly from <code>/status</code>; it infers restarts and catch-up from sample transitions and durable "
        "state.</div></div>",
        unsafe_allow_html=True,
    )
    check_col, events_col = st.columns([6.6, 5.4], gap="medium")
    with check_col:
        _render_checklist(snapshots, latest, verdict)
        st.markdown(
            '<div class="table-caption">A restarted node legitimately reports <b>commitIndex 0 / lastApplied 0</b> while '
            "its durable log is intact; commit and apply indices are rebuilt from the leader. That is recovery, not "
            "corruption. Corrupt or schema-invalid files prevent the backend from starting at all — the live API cannot "
            "report that error, which is why the disk read matters.</div>",
            unsafe_allow_html=True,
        )
    with events_col:
        recovery_events = [
            e
            for e in events
            if e.kind in {"online", "offline"}
        ]
        st.markdown(
            event_feed_html(
                recovery_events,
                limit=8,
                title="Observed restart & recovery events",
                subtitle=f"{len(recovery_events)} reachability transitions · newest first",
                empty_title="No restarts or reachability changes observed",
                empty_body=(
                    "Events appear when a node stops or starts answering /status between samples. The feed lives in "
                    "memory and resets when the dashboard restarts."
                ),
                footer=(
                    "Inferred from /status reachability transitions, not backend logs · 1 s sampling can miss short "
                    "outages · “back online” with commit 0 / applied 0 is the observable signature of a restart."
                ),
            ),
            unsafe_allow_html=True,
        )

    # ---------- Log map ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Persisted log map</div>'
        '<div class="section-sub">Each cell is one log entry read from <span class="mono">raft-state.json</span> — color '
        "encodes term, glyph encodes the command. Hatched cells are entries missing on that node or nodes without a valid "
        "snapshot. The index-0 sentinel is drawn as a boundary marker, not a cell.</div></div>",
        unsafe_allow_html=True,
    )
    valid_lengths = [snap.log_length for snap in snapshots.values() if snap.valid]
    max_entries = max(valid_lengths) if valid_lengths else 0
    slider_max = max(10, min(120, max(40, max_entries)))
    if "ps_window" not in ss or not isinstance(ss.get("ps_window"), int) or ss["ps_window"] > slider_max:
        ss["ps_window"] = 40
    if "ps_window" not in ss:
        ss["ps_window"] = 40
    win_cols = st.columns([3.6, 6.4], vertical_alignment="bottom")
    with win_cols[0]:
        window = st.slider(
            "Entries shown in log map",
            min_value=10,
            max_value=slider_max,
            step=10,
            key="ps_window",
            help="Show only the last N persisted log indices; totals and exact log lengths stay in the captions and tables.",
        )
    with win_cols[1]:
        st.markdown(
            f'<div class="table-caption" style="padding-bottom:7px;">Longest readable log: <b>{max_entries}</b> entries · '
            f"showing the last <b>{window}</b> indices per node · snapshot age "
            f"<b>{esc(_age_text(read_at, now))}</b>.</div>",
            unsafe_allow_html=True,
        )
    fig = log_map_figure(snapshots, node_ids, window=int(window), figsize=(12.4, 3.95))
    st.pyplot(fig, width="stretch")
    plt.close(fig)
    st.markdown(
        '<div class="table-caption">Rows with no valid file show the failure inline instead of inventing entries. Compare '
        "row lengths across nodes to see which node is missing committed or uncommitted entries on disk; terms are read "
        "from each entry rather than inferred from live status.</div>",
        unsafe_allow_html=True,
    )

    # ---------- Log composition + observations ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Log composition &amp; file size</div>'
        '<div class="section-sub">Persisted entries by command op with full <span class="mono">raft-state.json</span> size. '
        "The backend rewrites the whole log on every persistence mutation and never compacts it.</div></div>",
        unsafe_allow_html=True,
    )
    comp_col, hist_col = st.columns([6.4, 5.6], gap="medium")
    with comp_col:
        fig = log_composition_figure(snapshots, node_ids, figsize=(6.6, 3.6))
        st.pyplot(fig, width="stretch")
        plt.close(fig)
        st.markdown(
            '<div class="table-caption">Bars count persisted entries excluding the sentinel; file size includes JSON '
            "formatting, votes, and term metadata. No compaction or snapshotting exists, so size grows with every "
            "appended entry — duplicate-requestId entries included.</div>",
            unsafe_allow_html=True,
        )
    with hist_col:
        _render_history_table(history)

    # ---------- Persisted entries ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Persisted log entries</div>'
        '<div class="section-sub">Latest entries per readable snapshot, newest first. Values are summarised as type and '
        "size by default; reveal a truncated preview only if you need to inspect payloads.</div></div>",
        unsafe_allow_html=True,
    )
    reveal = st.toggle(
        "Reveal value preview (truncated)",
        key="ps_reveal_values",
        help="Shows a truncated JSON preview of persisted set values instead of the type/size summary.",
    )
    _render_entries_table(snapshots, reveal_values=bool(reveal))


# --------------------------------------------------------------------------- helpers


def _meta_of(snap: DiskNodeState) -> dict[str, Any]:
    return {
        "exists": snap.exists,
        "size_bytes": snap.size_bytes,
        "modified_at": snap.modified_at.isoformat() if snap.modified_at else None,
        "valid": snap.valid,
        "error": snap.error,
        "log_length": snap.log_length,
        "current_term": snap.current_term,
        "voted_for": snap.voted_for,
    }


def _compare_previous(snapshots: dict[int, DiskNodeState], prev_meta: dict[int, Any]) -> dict[int, tuple[str, str]]:
    result: dict[int, tuple[str, str]] = {}
    for nid, snap in snapshots.items():
        current = _meta_of(snap)
        old = prev_meta.get(nid)
        if old is None:
            result[nid] = ("first read", "neutral")
            continue
        if old == current:
            result[nid] = ("unchanged", "neutral")
            continue
        bits = []
        if old.get("size_bytes") != current["size_bytes"]:
            bits.append(f"size {format_bytes(old.get('size_bytes'))} → {format_bytes(current['size_bytes'])}")
        if old.get("log_length") != current["log_length"]:
            bits.append(f"log {old.get('log_length')} → {current['log_length']}")
        if old.get("current_term") != current["current_term"]:
            bits.append(f"term {old.get('current_term')} → {current['current_term']}")
        if old.get("voted_for") != current["voted_for"]:
            bits.append(f"votedFor {old.get('voted_for')} → {current['voted_for']}")
        if old.get("valid") != current["valid"]:
            bits.append("validity changed")
        if old.get("modified_at") != current["modified_at"] and not bits:
            bits.append("mtime changed")
        if not bits:
            bits.append("metadata changed")
        result[nid] = (" · ".join(bits), "warn")
    return result


def _record_history(history: list[dict[str, Any]], snapshots: dict[int, DiskNodeState], read_at: datetime) -> list[dict[str, Any]]:
    records = list(history)
    for nid, snap in snapshots.items():
        if not snap.exists:
            continue
        sig = [
            snap.valid,
            snap.size_bytes,
            snap.log_length,
            snap.current_term,
            snap.voted_for,
            snap.error,
        ]
        last_index = next((i for i in range(len(records) - 1, -1, -1) if records[i]["node_id"] == nid), None)
        if last_index is not None and records[last_index].get("sig") == sig:
            continue
        previous_size = records[last_index]["size_bytes"] if last_index is not None else None
        records.append(
            {
                "at": read_at.isoformat(),
                "node_id": nid,
                "valid": snap.valid,
                "current_term": snap.current_term,
                "log_length": snap.log_length if snap.valid else None,
                "size_bytes": snap.size_bytes,
                "delta_bytes": (snap.size_bytes - previous_size)
                if (previous_size is not None and snap.size_bytes is not None)
                else None,
                "sig": sig,
            }
        )
    return records


def _age_text(read_at: datetime, now: datetime) -> str:
    seconds = age_seconds(read_at, now)
    if seconds is None:
        return "unknown"
    if seconds < 1:
        return "<1 s ago"
    return f"{seconds:.0f} s ago"


def _render_controls(runtime: Runtime, snapshots: dict[int, DiskNodeState], read_at: datetime, now: datetime) -> None:
    cols = st.columns([2.5, 5.2, 4.3], vertical_alignment="center")
    with cols[0]:
        clicked = st.button("Refresh snapshots & status", key="ps_refresh", width="stretch", help="Re-read snapshot files and poll /status once")
    with cols[1]:
        st.markdown(
            f'<div class="table-caption" style="margin-top:0;">Data directory: '
            f'<span class="mono" style="color:#D6E2F2;">{esc(runtime.config.data_dir)}</span></div>',
            unsafe_allow_html=True,
        )
    with cols[2]:
        st.markdown(
            f'<div class="table-caption" style="margin-top:0;text-align:right;">Files read <b>{esc(fmt_clock(read_at))}</b> local '
            f"({esc(_age_text(read_at, now))}) · live columns from latest /status sample</div>",
            unsafe_allow_html=True,
        )
    if clicked:
        if not runtime.preview:
            try:
                runtime.monitor.poll_once()
            except Exception:  # noqa: BLE001 - refreshing snapshots should still work when polling fails
                pass
        st.rerun()


def _render_access_notices(runtime: Runtime, data_dir, snapshots: dict[int, DiskNodeState]) -> None:
    hosts = sorted({urlparse(url).hostname or "" for url in runtime.config.nodes.values()})
    non_local = [h for h in hosts if h and h not in _LOCAL_HOSTS]
    if non_local:
        st.markdown(
            notice(
                "<b>Non-local node host(s) configured:</b> "
                + ", ".join(f"<span class='mono'>{esc(h)}</span>" for h in non_local)
                + ". Persisted snapshots can only be inspected if that host's data directory is mounted at the path above; "
                "otherwise the file rows below will read as missing or stale.",
                kind="warn",
            ),
            unsafe_allow_html=True,
        )

    missing = [nid for nid, snap in snapshots.items() if not snap.exists]
    if len(missing) == len(snapshots) and snapshots:
        dir_exists = data_dir.exists()
        dir_note = "The directory exists on this machine." if dir_exists else "The directory itself does not exist on this machine."
        st.markdown(
            notice(
                f"<b>No snapshot files found</b> under <span class='mono'>{esc(data_dir)}</span> for nodes "
                f"{', '.join(str(n) for n in missing)}. {dir_note} Fresh nodes create "
                f"<span class='mono'>node-&lt;id&gt;/{STATE_FILE_NAME}</span> on their first persistence write. If the cluster "
                "runs on another host or with a different <span class='mono'>RAFT_DATA_DIR</span>, point this dashboard at "
                "that directory. Live pages are unaffected.",
                kind="warn",
            ),
            unsafe_allow_html=True,
        )
    elif missing:
        st.markdown(
            notice(
                "<b>Missing snapshot file(s)</b> for "
                + ", ".join(f"Node {n}" for n in missing)
                + f" under <span class='mono'>{esc(data_dir)}</span>. A node that has never persisted state writes the file on "
                "its first save; if the node has been running and serving writes, check <span class='mono'>RAFT_DATA_DIR</span>.",
                kind="warn",
            ),
            unsafe_allow_html=True,
        )

    for nid, snap in snapshots.items():
        if snap.exists and not snap.valid:
            st.markdown(
                notice(
                    f"<b>Node {nid}: invalid persisted state.</b> The file at "
                    f"<span class='mono'>{esc(snap.path)}</span> failed local validation: {esc(snap.error or 'unknown error')}. "
                    "The backend refuses to start with invalid state, so this node should not be answering the API; the live "
                    "API cannot report the startup error itself.",
                    kind="danger",
                ),
                unsafe_allow_html=True,
            )


def _live_cell(sample: NodeStatus | None, last_known: NodeStatus | None) -> str:
    if sample is not None and sample.reachable and sample.role:
        kind = {"leader": "leader", "candidate": "candidate"}.get(sample.role, "follower")
        return chip(sample.role, kind)
    detail = sample.error if sample is not None and sample.error else "no /status response yet"
    extra = f'<span class="sub">last seen {esc(fmt_clock(last_known.sampled_at))} local</span>' if last_known else ""
    return chip("unreachable", "offline") + f'<span class="sub">{esc(detail)}</span>' + extra


def _render_snapshot_table(runtime, snapshots, latest, last_known, changes) -> None:
    node_ids = runtime.node_ids
    rows = []
    for nid in node_ids:
        snap = snapshots.get(nid)
        if snap is None:
            continue
        rel_path = f"node-{nid}/{STATE_FILE_NAME}"
        if snap.valid:
            status_cell = chip("valid", "good") + f'<span class="sub">v{snap.version} · parsed &amp; schema-checked</span>'
        elif snap.exists and snap.error:
            status_cell = chip("invalid", "danger") + f'<span class="sub">{esc(snap.error[:96])}</span>'
        elif snap.exists:
            status_cell = chip("unreadable", "danger")
        else:
            status_cell = chip("missing", "offline") + '<span class="sub">no file at this path</span>'

        if snap.valid:
            version_cell = f'<span class="mono">v{snap.version}</span>'
            term_cell = f'<span class="mono">{snap.current_term}</span>'
            voted_cell = f'<span class="mono">{"null" if snap.voted_for is None else snap.voted_for}</span>'
            entries_cell = f'<span class="mono">{snap.log_length}</span>'
        else:
            version_cell = term_cell = voted_cell = entries_cell = '<span class="faint">—</span>'

        size_cell = f'<span class="mono">{esc(format_bytes(snap.size_bytes))}</span>' if snap.size_bytes is not None else '<span class="faint">—</span>'
        if snap.modified_at is not None:
            local_mod = to_local(snap.modified_at)
            modified_cell = (
                f'<span class="mono">{esc(local_mod.strftime("%H:%M:%S"))}</span>'
                f'<span class="sub">{esc(local_mod.strftime("%Y-%m-%d"))} · age {esc(_file_age(snap.modified_at))}</span>'
            )
        else:
            modified_cell = '<span class="faint">—</span>'

        change_text, change_kind = changes.get(nid, ("first read", "neutral"))
        if change_kind == "neutral":
            change_cell = f'<span class="faint">{esc(change_text)}</span>'
        else:
            change_cell = chip("changed", "warn") + f'<span class="sub">{esc(change_text)}</span>'

        temp_note = '<span class="sub">temp file present next to snapshot (.tmp)</span>' if snap.temp_exists else ""
        rows.append(
            [
                (f'<span class="mono">Node {nid}</span>', "strong"),
                (f'<span class="mono">{esc(rel_path)}</span>{temp_note}', "mono"),
                (status_cell, ""),
                (version_cell, ""),
                (term_cell, "num"),
                (voted_cell, "num"),
                (entries_cell, "num"),
                (size_cell, "num"),
                (modified_cell, ""),
                (_live_cell(latest.get(nid), last_known.get(nid)), ""),
                (change_cell, ""),
            ]
        )
    headers = [
        ("node", ""),
        ("file", ""),
        ("parse / schema", ""),
        ("version", ""),
        ("currentTerm", "num"),
        ("votedFor", "num"),
        ("log entries", "num"),
        ("file size", "num"),
        ("modified (local)", ""),
        ("live reachability", ""),
        ("since last read", ""),
    ]
    table = html_table(headers, rows, scroll_class="tall")
    st.markdown(
        table
        + '<div class="table-caption">Paths are relative to the data directory shown above. Schema checks mirror '
        "<span class='mono'>storage.js</span>: version 1, <span class='mono'>log[0]</span> sentinel, non-decreasing terms, "
        "and valid commands. The backend remains the authority — this validator exists to explain failures, not to replace "
        "the backend's.</div>",
        unsafe_allow_html=True,
    )


def _file_age(modified_at: datetime) -> str:
    seconds = age_seconds(modified_at)
    if seconds is None:
        return "unknown"
    if seconds < 1:
        return "<1 s"
    if seconds < 60:
        return f"{seconds:.0f} s"
    if seconds < 3600:
        return f"{seconds / 60:.1f} min"
    return f"{seconds / 3600:.1f} h"


def _fdiff(value: int | None) -> str:
    return "—" if value is None else ("null" if value == 0 else str(value))


def _render_disk_vs_live(snapshots, latest, last_known, verdict) -> None:
    rows = []
    for nid in sorted(snapshots):
        snap = snapshots[nid]
        sample = latest.get(nid)
        live_ok = sample is not None and sample.reachable and sample.role is not None

        if snap.valid:
            disk_cell = (
                f'<span class="mono">term <b>{snap.current_term}</b></span>'
                f'<span class="sub">votedFor {esc("null" if snap.voted_for is None else snap.voted_for)} · '
                f"log {snap.log_length} entries · size {esc(format_bytes(snap.size_bytes))}</span>"
            )
        elif snap.exists:
            disk_cell = chip("invalid file", "danger") + f'<span class="sub">{esc((snap.error or "")[:84])}</span>'
        else:
            disk_cell = chip("no file", "offline")

        if live_ok and sample is not None:
            live_cell = (
                f'<span class="mono">{esc(str(sample.role).upper())} · term {sample.term}</span>'
                f'<span class="sub">leaderId {_fdiff(sample.leader_id)} · logLength {sample.log_length} · '
                f"commit {sample.commit_index} · applied {sample.last_applied}</span>"
            )
        elif sample is not None:
            live_cell = chip("unreachable", "offline")
            if last_known is not None and nid in last_known:
                lk = last_known[nid]
                live_cell += (
                    f'<span class="sub">last known {esc(lk.role or "")} · term {lk.term} · log {lk.log_length} · '
                    f"seen {esc(fmt_clock(lk.sampled_at))}</span>"
                )
        else:
            live_cell = chip("no data yet", "offline")

        comparison_parts: list[str] = []
        notes: list[str] = []
        if snap.valid and live_ok and sample is not None:
            if sample.term == snap.current_term:
                comparison_parts.append(chip("term matches", "good"))
            else:
                comparison_parts.append(chip("term differs", "warn"))
                notes.append("Live term differs from the durable currentTerm — a term change may not be persisted yet, or the live sample predates the file write.")
            if (sample.voted_for or None) == (snap.voted_for or None):
                comparison_parts.append(chip("votedFor matches", "neutral"))
            else:
                comparison_parts.append(chip("votedFor differs", "warn"))
            diff = int(sample.log_length or 0) - snap.log_length
            if diff == 0:
                comparison_parts.append(chip("log length matches", "good"))
            elif diff > 0:
                comparison_parts.append(chip(f"live ahead by {diff}", "info"))
                notes.append(f"Live logLength is {diff} ahead of the persisted snapshot — a save may be in flight or the file read happened mid-write (backend writes atomically via temp file + rename).")
            else:
                comparison_parts.append(chip(f"disk ahead by {abs(diff)}", "warn"))
                notes.append(f"Persisted log has {abs(diff)} more entries than the live logLength — the live sample may be stale or the node is still loading.")
            if (
                sample.commit_index == 0
                and sample.last_applied == 0
                and snap.log_length > 0
            ):
                comparison_parts.append(chip("restart bootstrap — awaiting leader", "warn"))
                notes.append(
                    f"Live commitIndex and lastApplied are 0 while the durable log keeps {snap.log_length} entries — "
                    "normal immediately after a restart; indices are rebuilt as the node hears from the leader."
                )
            elif sample.commit_index is not None and sample.last_applied is not None and sample.last_applied < sample.commit_index:
                notes.append(f"Apply lag {sample.commit_index - sample.last_applied}: commitIndex is ahead of lastApplied.")
        elif snap.valid and not live_ok:
            comparison_parts.append(chip("live unreachable", "offline"))
            notes.append(
                "The node is not answering /status, so live fields cannot be compared. A readable, valid snapshot means the durable file itself is intact; "
                "the node may be stopped, partitioned, or failed for another reason."
            )
        elif snap.exists and not snap.valid:
            comparison_parts.append(chip("disk invalid", "danger"))
            notes.append("The local file failed schema validation; the backend would refuse to start this node (or is already down).")
        elif not snap.exists and live_ok:
            comparison_parts.append(chip("no snapshot on disk", "warn"))
            notes.append("The node answers /status but no snapshot file exists yet at the configured path — check RAFT_DATA_DIR, or the node has not persisted state.")
        else:
            comparison_parts.append(chip("no comparison", "neutral"))
            if not snap.exists:
                notes.append("No snapshot file and no live status for this node.")

        rows.append(
            [
                (f'<span class="mono">Node {nid}</span>', "strong"),
                (disk_cell, ""),
                (live_cell, ""),
                ('<div class="key-chips" style="margin:0;">' + "".join(comparison_parts) + "</div>", ""),
                (f'<span class="faint">{" ".join(esc(n) for n in notes) if notes else "Disk and live fields agree in this read."}</span>', ""),
            ]
        )
    headers = [
        ("node", ""),
        ("persisted on disk", ""),
        ("live (/status sample)", ""),
        ("comparison", ""),
        ("notes", ""),
    ]
    st.markdown(html_table(headers, rows), unsafe_allow_html=True)


def _check_step(status: str, label: str, text: str) -> str:
    icon = {"pass": "✓", "warn": "!", "fail": "×", "pending": "…"}.get(status, "…")
    return (
        f'<div class="check-step {status}"><span class="cs-ico">{icon}</span>'
        f"<div><b>{label}</b> — {esc(text)}</div></div>"
    )


def _node_checks(
    snap: DiskNodeState,
    sample: NodeStatus | None,
    verdict,
    leader_sample: NodeStatus | None = None,
) -> list[tuple[str, str, str]]:
    checks: list[tuple[str, str, str]] = []
    # 1. Disk snapshot present and valid.
    if snap.valid:
        checks.append(
            (
                "pass",
                "Disk snapshot",
                f"valid v{snap.version} · term {snap.current_term} · votedFor {'null' if snap.voted_for is None else snap.voted_for} · {snap.log_length} entries",
            )
        )
    elif snap.exists:
        checks.append(("fail", "Disk snapshot", f"invalid persisted state — {snap.error or 'validation failed'}"))
    else:
        checks.append(("pending", "Disk snapshot", "no file yet (a fresh node writes it on first persist)"))

    reachable = sample is not None and sample.reachable and sample.role is not None
    # 2. Reachable.
    if reachable and sample is not None:
        checks.append(("pass", "Node reachable", f"{sample.role} · term {sample.term} · leaderId {_fdiff(sample.leader_id)}"))
    else:
        reason = sample.error if sample is not None and sample.error else "no /status response yet"
        checks.append(("fail", "Node reachable", f"GET /status failed — {reason}"))

    leader_id = verdict.leader_id
    leader_sample = None
    # 3. Synced to leader term / following the observed leader.
    if leader_id is None:
        if reachable and sample is not None and sample.role == "candidate":
            checks.append(("warn", "Synced to leader term", f"campaigning in term {sample.term}; no leader observed yet"))
        else:
            checks.append(("pending", "Synced to leader term", "no leader observed to sync with"))
    elif not reachable or sample is None:
        checks.append(("pending", "Synced to leader term", "not observable while the node is unreachable"))
    elif snap.node_id == leader_id:
        if not verdict.quorum_confirmed:
            checks.append(("warn", "Synced to leader term", f"reports leader in term {sample.term}, but no other node confirms it"))
        elif not sample.ready:
            checks.append(("warn", "Synced to leader term", f"leader in term {sample.term}; committing its current-term entry"))
        else:
            checks.append(("pass", "Synced to leader term", f"leader in term {sample.term} with majority evidence"))
    elif sample.term == verdict.leader_term and sample.leader_id == leader_id:
        checks.append(("pass", "Synced to leader term", f"term {sample.term} · follows Node {leader_id}"))
    else:
        checks.append(
            (
                "warn",
                "Synced to leader term",
                f"reports term {sample.term} · leaderId {_fdiff(sample.leader_id)} (observed leader: Node {leader_id}, term {verdict.leader_term})",
            )
        )

    # 4. lastApplied caught up to commitIndex and the leader's commit.
    if not reachable or sample is None:
        checks.append(("pending", "Applied caught up", "not observable while the node is unreachable"))
    else:
        commit = int(sample.commit_index or 0)
        applied = int(sample.last_applied or 0)
        leader_commit: int | None = None
        if (
            leader_sample is not None
            and leader_sample.reachable
            and leader_sample.commit_index is not None
            and snap.node_id != leader_id
        ):
            leader_commit = int(leader_sample.commit_index)
        if applied < commit:
            checks.append(("warn", "Applied caught up", f"apply lag {commit - applied} — commit {commit} · applied {applied}"))
        elif leader_commit is not None and applied < leader_commit:
            why = (
                "awaiting leader (restart bootstrap)"
                if (commit == 0 and applied == 0 and snap.valid and snap.log_length > 0)
                else "replicating from the leader"
            )
            checks.append(
                (
                    "warn",
                    "Applied caught up",
                    f"applied {applied} is behind leader commit {leader_commit} by {leader_commit - applied} — {why}",
                )
            )
        else:
            suffix = f" · matches leader commit {leader_commit}" if leader_commit is not None else ""
            checks.append(("pass", "Applied caught up", f"applied {applied} = commit {commit}{suffix}"))
    return checks


def _render_checklist(snapshots, latest, verdict) -> None:
    cards = []
    leader_sample = latest.get(verdict.leader_id) if verdict.leader_id is not None else None
    for nid in sorted(snapshots):
        snap = snapshots[nid]
        sample = latest.get(nid)
        checks = _node_checks(snap, sample, verdict, leader_sample)
        statuses = [c[0] for c in checks]
        if all(s == "pass" for s in statuses):
            overall = chip("all checks pass", "good")
        elif "fail" in statuses:
            overall = chip("attention needed", "danger")
        else:
            overall = chip("in progress", "warn")
        steps = "".join(_check_step(status, label, text) for status, label, text in checks)
        cards.append(
            '<div class="check-card">'
            f'<div class="check-head"><span class="check-node">NODE {nid}</span>{overall}</div>'
            f"{steps}"
            "</div>"
        )
    st.markdown('<div class="check-grid">' + "".join(cards) + "</div>", unsafe_allow_html=True)


def _render_history_table(history: list[dict[str, Any]]) -> None:
    st.markdown(
        '<div class="panel-title" style="font-size:0.9rem;margin-bottom:4px;">Snapshot size observations</div>'
        '<div class="table-caption" style="margin-top:0;margin-bottom:8px;">Each distinct file state seen by this page '
        "during this browser session (read-only). Refresh after cluster activity to record growth — file size is the "
        "full rewritten snapshot, not a delta file.</div>",
        unsafe_allow_html=True,
    )
    if not history:
        st.markdown(
            empty_state("No snapshot observations yet", "A row is recorded whenever a snapshot file exists during a page read.", small=True),
            unsafe_allow_html=True,
        )
        return
    recent = list(reversed(history))[:14]
    rows = []
    for rec in recent:
        delta = rec.get("delta_bytes")
        if delta is None:
            delta_cell = '<span class="faint">first read</span>'
        elif delta == 0:
            delta_cell = '<span class="faint">+0 B</span>'
        elif delta > 0:
            delta_cell = f'<span class="tone-warn mono">+{esc(format_bytes(delta))}</span>'
        else:
            delta_cell = f'<span class="mono">−{esc(format_bytes(abs(delta)))}</span>'
        valid = bool(rec.get("valid"))
        rows.append(
            [
                (f'<span class="mono">{esc(fmt_clock(datetime.fromisoformat(rec["at"])))}</span>', "mono"),
                (f'<span class="mono">N{rec["node_id"]}</span>', ""),
                (f'<span class="mono">{rec.get("current_term") if valid else "—"}</span>', "num"),
                (f'<span class="mono">{rec.get("log_length") if valid and rec.get("log_length") is not None else "—"}</span>', "num"),
                (f'<span class="mono">{esc(format_bytes(rec.get("size_bytes")))}</span>', "num"),
                (delta_cell, ""),
            ]
        )
    headers = [("when (local)", ""), ("node", ""), ("term", "num"), ("entries", "num"), ("file size", "num"), ("Δ growth", "")]
    table = html_table(headers, rows, scroll_class="scroll")
    shown_note = f"latest {len(recent)} of {len(history)} observations" if len(history) > len(recent) else f"{len(history)} observations"
    st.markdown(table + f'<div class="table-caption">{shown_note}. Observation history is held in browser-session memory only.</div>', unsafe_allow_html=True)


def _render_entries_table(snapshots, *, reveal_values: bool) -> None:
    rows_data = snapshot_entries_frame(snapshots, per_node_limit=8, reveal_values=reveal_values)
    if not rows_data:
        st.markdown(
            empty_state(
                "No readable log entries",
                "Entries appear for nodes whose raft-state.json exists and passes validation. Invalid or missing files are listed in the snapshot table above.",
                small=True,
            ),
            unsafe_allow_html=True,
        )
        return
    rows = []
    for rec in rows_data:
        op = str(rec["op"])
        op_kind = {"set": "good", "delete": "danger", "noop": "neutral"}.get(op, "neutral")
        request_id = str(rec["request_id"]) if rec["request_id"] not in (None, "—") else "—"
        value_text = str(rec["value"])
        rows.append(
            [
                (f'<span class="mono">Node {rec["node_id"]}</span>', ""),
                (f'<span class="mono">{rec["index"]}</span>', "num"),
                (f'<span class="mono">t{rec["term"]}</span>', "num"),
                (chip(op, op_kind), ""),
                (f'<span class="mono">{esc(rec["key"])}</span>', ""),
                (f'<span class="mono">{esc(_shorten(request_id, 38))}</span>', ""),
                (f'<span class="mono">{esc(_shorten(value_text, 96 if reveal_values else 64))}</span>', ""),
            ]
        )
    headers = [
        ("node", ""),
        ("index", "num"),
        ("term", "num"),
        ("op", ""),
        ("key", ""),
        ("requestId", ""),
        ("value / summary", ""),
    ]
    table = html_table(headers, rows, scroll_class="tall")
    total = sum(snap.log_length for snap in snapshots.values() if snap.valid)
    st.markdown(
        table
        + f'<div class="table-caption">Showing up to the latest 8 persisted entries per readable node '
        f"(<b>{len(rows)}</b> rows shown; <b>{total}</b> persisted entries exist across valid snapshots, sentinel excluded). "
        + ("<b>Reveal is on:</b> set values are shown as truncated JSON previews." if reveal_values else "<b>Reveal is off:</b> set values are summarised by type and size only.")
        + " The index-0 sentinel is omitted.</div>",
        unsafe_allow_html=True,
    )


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
