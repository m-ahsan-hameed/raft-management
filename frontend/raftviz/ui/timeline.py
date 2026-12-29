"""Timeline & Elections — leadership history, observed transitions, and glossary."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from ..charts import (
    leadership_timeline_figure,
    replication_history_figure,
    term_history_figure,
)
from ..theme import plt
from . import fmt_age, fmt_clock, get_runtime, local_now
from .components import chip, dot, empty_state, esc, html_table, live_pill, notice, page_header
from .runtime import Runtime

DESCRIPTION = (
    "Raft leadership history reconstructed from consecutive <code>GET /status</code> samples. "
    "Everything here is <b>observed by polling</b>, not read from backend logs: role spans, term steps, replication "
    "indices, and every detected transition with its evidence. Short candidate states can fall between samples."
)

_GLOSSARY = [
    (
        "Term",
        "Monotonically increasing election epoch (<code>term</code>). Every election or leader contact with a higher "
        "term moves a node forward. A term jump between two samples usually means an election finished inside the "
        "sampling gap.",
    ),
    (
        "votedFor",
        "Node ID this node voted for in its current term, or <code>null</code>. A node grants at most one vote per "
        "term and clears the vote when it advances to a higher term.",
    ),
    (
        "leaderId",
        "Each node's local belief about the leader (<code>leaderId</code>). A leader reports itself; followers learn "
        "it from <code>appendEntries</code> or a rejected vote. Hints can be stale during transitions.",
    ),
    (
        "Majority &amp; quorum evidence",
        "With three nodes, two form a majority. The dashboard counts a leader's evidence as itself plus reachable nodes "
        "on the <b>same term</b> naming it as <code>leaderId</code>. Reports leader ≠ confirmed by a majority.",
    ),
    (
        "ready",
        "True only for a leader that has committed and applied an entry from its own current term (the no-op appended "
        "on election). Followers always report <code>false</code>; that is neutral, never an error.",
    ),
    (
        "commitIndex / lastApplied",
        "<code>commitIndex</code> is the highest index known committed (a majority stored it); <code>lastApplied</code> "
        "is the highest index already applied to the KV map. <code>logLength</code> is the last stored index, which "
        "may include an uncommitted tail.",
    ),
    (
        "Observed vs. inferred",
        "Roles, terms, hints and indices are <i>observed</i> directly from <code>/status</code>. Consistency links, "
        "elections, restarts, and catch-up events are <i>inferred</i> from changes between consecutive samples.",
    ),
    (
        "What polling can miss",
        "Sampling runs at the selected interval (default 1 s) and keeps 1,800 samples per node (~30 min at 1 s) in "
        "memory. A candidate state shorter than the interval may never be sampled, and events are as coarse as the "
        "sample tick. History resets when the dashboard process restarts.",
    ),
]


def render() -> None:
    runtime = get_runtime()
    samples = runtime.samples()
    node_ids = runtime.node_ids
    events = runtime.events(samples)
    now = local_now()

    st.markdown(
        page_header("Timeline & Elections", "Leadership & election history", DESCRIPTION, right_html=live_pill(runtime, now=now)),
        unsafe_allow_html=True,
    )
    if runtime.preview:
        st.markdown(
            notice(
                "<b>Preview mode.</b> The 9-minute fixture scenario in <span class='mono'>raftviz/fixtures.py</span> is "
                "rendered here: an initial election, a leader kill and re-election, an isolated leader appending an "
                "uncommitted tail, and nodes restarting and catching up.",
                kind="warn",
            ),
            unsafe_allow_html=True,
        )

    transitions = _transitions(samples, node_ids)
    leader_changes = [t for t in transitions if t["category"] == "Leadership" and t["became_leader"]]
    polls = _poll_count(samples)
    distinct_terms = sorted(
        {int(t) for t in samples.loc[samples["reachable"], "term"].dropna().unique().tolist()}
    ) if not samples.empty else []
    window_text = _window_text(samples)
    context_bits = [
        f"<span><b>Window</b> {esc(window_text)}</span>",
        f"<span><b>Polls</b> {polls} tick{'s' if polls != 1 else ''} · {len(samples)} samples</span>",
        f"<span><b>Terms observed</b> <span class='mono'>{esc(', '.join(str(t) for t in distinct_terms) if distinct_terms else '—')}</span></span>",
        f"<span><b>Leader changes observed</b> <span class='mono'>{len(leader_changes)}</span></span>",
    ]
    st.markdown('<div class="context-strip">' + '<span class="sep">/</span>'.join(context_bits) + "</div>", unsafe_allow_html=True)

    # ---------- Full-window leadership timeline ----------
    fig = leadership_timeline_figure(samples, node_ids, events=events, figsize=(12.4, 4.35))
    st.pyplot(fig, width="stretch")
    plt.close(fig)
    st.markdown(
        '<div class="table-caption">Each lane shows the role reported on every <span class="mono">/status</span> sample. '
        "Hatched spans are unreachable samples — they are never interpolated. The strip below tracks the term of the "
        "highest-evidence leader observed at each tick. Dashed lines mark observed leader changes.</div>",
        unsafe_allow_html=True,
    )

    # ---------- Term progression + observed transitions ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Term progression &amp; observed transitions</div>'
        '<div class="section-sub">Step lines break where a node is unreachable. The table lists every change detected '
        "between consecutive samples, newest first — <b>observed transitions</b>, not backend-internal events.</div></div>",
        unsafe_allow_html=True,
    )
    left, right = st.columns([5.5, 6.5], gap="medium")
    with left:
        fig = term_history_figure(samples, node_ids, figsize=(6.0, 3.95))
        st.pyplot(fig, width="stretch")
        plt.close(fig)
        st.markdown(
            '<div class="table-caption">Markers sit on observed term changes. Lines stop across unreachable samples '
            "instead of bridging the gap, and step-hold each sampled value until the next tick.</div>",
            unsafe_allow_html=True,
        )
    with right:
        _render_transitions(runtime, transitions, leader_changes, samples)

    # ---------- Replication history ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Replication history</div>'
        '<div class="section-sub">The state fields <span class="mono">logLength</span>, '
        '<span class="mono">commitIndex</span>, and <span class="mono">lastApplied</span> over time, one panel per node. '
        "Not a throughput metric — lines break at unreachable samples.</div></div>",
        unsafe_allow_html=True,
    )
    fig = replication_history_figure(samples, node_ids, figsize=(12.4, 4.0))
    st.pyplot(fig, width="stretch")
    plt.close(fig)
    st.markdown(
        '<div class="table-caption">A gap between <b>logLength</b> and <b>commitIndex</b> is an uncommitted tail (the '
        "leader stored entries that no majority has committed). A gap between <b>commitIndex</b> and <b>lastApplied</b> "
        "is apply lag. After a restart a node legitimately drops to commit 0 / applied 0 and catches up from the leader "
        "— that is recovery, not corruption.</div>",
        unsafe_allow_html=True,
    )

    # ---------- Glossary ----------
    st.markdown(
        '<div class="section-head"><div class="section-title">Glossary</div>'
        '<div class="section-sub">Terms used across the Control Room, with what is observed and what is inferred.</div></div>',
        unsafe_allow_html=True,
    )
    cards = "".join(
        f'<div class="ref-card"><h4>{title}</h4><p>{body}</p></div>' for title, body in _GLOSSARY
    )
    st.markdown(
        '<div class="kpi-grid" style="grid-template-columns: repeat(auto-fit, minmax(270px, 1fr));">' + cards + "</div>",
        unsafe_allow_html=True,
    )

    # ---------- Optional export ----------
    _render_export(samples, transitions, runtime)


# --------------------------------------------------------------------------- helpers


def _ival(value: Any) -> int | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return int(value)


def _poll_count(samples: pd.DataFrame) -> int:
    if samples is None or samples.empty:
        return 0
    return int(samples["sampled_at"].nunique())


def _window_text(samples: pd.DataFrame) -> str:
    if samples is None or samples.empty:
        return "no samples yet"
    start = pd.Timestamp(samples["sampled_at"].min()).to_pydatetime()
    end = pd.Timestamp(samples["sampled_at"].max()).to_pydatetime()
    span = max(0.0, (end - start).total_seconds())
    span_text = f"{span / 60:.1f} min" if span >= 120 else f"{span:.0f} s"
    return f"{fmt_clock(start)}–{fmt_clock(end)} local · {span_text}"


def _transitions(samples: pd.DataFrame, node_ids: list[int]) -> list[dict[str, Any]]:
    """Every observed change between consecutive samples of one node, newest first."""

    rows: list[dict[str, Any]] = []
    if samples is None or samples.empty:
        return rows
    for nid in sorted(node_ids):
        node_rows = (
            samples[samples["node_id"] == nid].sort_values("sampled_at", kind="stable").to_dict("records")
        )
        for prev, curr in zip(node_rows, node_rows[1:]):
            ts = pd.Timestamp(curr["sampled_at"]).to_pydatetime()
            prev_ok, curr_ok = bool(prev["reachable"]), bool(curr["reachable"])
            pt, ct = _ival(prev.get("term")), _ival(curr.get("term"))
            p_role, c_role = prev.get("role") or "unknown", curr.get("role") or "unknown"
            p_leader, c_leader = _ival(prev.get("leader_id")), _ival(curr.get("leader_id"))
            base = {"time": ts, "node_id": nid, "became_leader": False}

            if prev_ok and not curr_ok:
                rows.append(
                    {
                        **base,
                        "category": "Reachability",
                        "change": "went unreachable",
                        "term_text": f"t{pt} → offline" if pt is not None else "→ offline",
                        "detail": str(curr.get("error") or "No /status response"),
                        "tone": "danger",
                    }
                )
                continue
            if not prev_ok and curr_ok:
                detail = (
                    f"Reports {c_role} in term {ct} · commit {_ival(curr.get('commit_index'))}, "
                    f"applied {_ival(curr.get('last_applied'))}, log {_ival(curr.get('log_length'))}"
                )
                if _ival(curr.get("commit_index")) == 0 and _ival(curr.get("last_applied")) == 0:
                    detail += ". Restarted nodes rebuild commit/applied from the leader"
                rows.append(
                    {
                        **base,
                        "category": "Reachability",
                        "change": f"back online as {c_role}",
                        "term_text": f"offline → t{ct}" if ct is not None else "offline → online",
                        "detail": detail,
                        "tone": "good",
                    }
                )
                continue
            if not prev_ok and not curr_ok:
                continue

            term_changed = pt != ct
            role_changed = p_role != c_role
            if role_changed:
                became_leader = c_role == "leader"
                if became_leader:
                    detail = f"Leader for term {ct}"
                    if p_role == "follower" and term_changed:
                        detail += "; candidate state not sampled — term advanced between samples"
                    elif p_role == "candidate":
                        detail += "; won the election after campaigning"
                    tone = "good"
                elif c_role == "candidate":
                    detail = f"Campaigning for votes in term {ct}"
                    tone = "warn"
                else:
                    detail = f"Term {pt} → {ct}" if term_changed else f"Term {ct}"
                    if p_role == "leader":
                        detail += "; stepped down after seeing a higher term or leader"
                    tone = "info"
                rows.append(
                    {
                        **base,
                        "category": "Leadership",
                        "change": f"{p_role} → {c_role}",
                        "term_text": f"t{pt} → t{ct}" if term_changed else f"t{ct}",
                        "detail": detail,
                        "tone": tone,
                        "became_leader": became_leader,
                    }
                )
                continue

            if term_changed:
                rows.append(
                    {
                        **base,
                        "category": "Terms & hints",
                        "change": "term advanced between samples",
                        "term_text": f"t{pt} → t{ct}",
                        "detail": f"Role stayed {c_role}; no intermediate candidate state was sampled",
                        "tone": "info",
                    }
                )
                continue

            if c_role == "follower" and p_leader != c_leader:
                if c_leader is not None:
                    change = f"leader hint → Node {c_leader}"
                else:
                    change = "leader hint cleared"
                rows.append(
                    {
                        **base,
                        "category": "Terms & hints",
                        "change": change,
                        "term_text": f"t{ct}",
                        "detail": (
                            f"Follower's leaderId changed from "
                            f"{'Node ' + str(p_leader) if p_leader is not None else 'null'} to "
                            f"{'Node ' + str(c_leader) if c_leader is not None else 'null'}"
                        ),
                        "tone": "info",
                    }
                )
    rows.sort(key=lambda item: (item["time"], item["node_id"]), reverse=True)
    return rows


def _render_transitions(runtime: Runtime, transitions, leader_changes, samples) -> None:
    options = ["All", "Leadership", "Reachability", "Terms & hints"]
    if "tl_filter" not in st.session_state or st.session_state["tl_filter"] not in options:
        st.session_state["tl_filter"] = "All"
    selected = st.segmented_control(
        "Filter observed transitions",
        options,
        key="tl_filter",
        required=True,
        label_visibility="collapsed",
        width="stretch",
    ) or "All"

    if not leader_changes and samples is not None and not samples.empty:
        st.markdown(
            notice(
                "<b>No leadership changes observed in this window.</b> No node was sampled transitioning to leader; "
                "term advances without a sampled candidate appear below as “term advanced between samples”.",
            ),
            unsafe_allow_html=True,
        )
    elif samples is None or samples.empty:
        st.markdown(
            empty_state(
                "No samples yet",
                "Observed transitions appear after the first two /status polls. The background monitor keeps sampling "
                "even while this page is open.",
                small=True,
            ),
            unsafe_allow_html=True,
        )
        return

    filtered = transitions if selected == "All" else [t for t in transitions if t["category"] == selected]
    if not filtered:
        empty_msg = (
            "No leadership transitions observed in this window."
            if selected == "Leadership"
            else f"No {selected.lower()} transitions observed in this window."
        )
        st.markdown(empty_state("Nothing in this filter", esc(empty_msg), small=True), unsafe_allow_html=True)
        return

    rows = []
    for t in filtered:
        rows.append(
            [
                (f'<span class="mono">{esc(fmt_clock(t["time"]))}</span>', "mono"),
                (f'<span class="mono">Node {t["node_id"]}</span>', ""),
                (
                    f'{dot(t["tone"])} {esc(t["change"])}'
                    + (f'<span class="sub">{esc(t["category"])}</span>' if selected == "All" else ""),
                    "strong",
                ),
                (f'<span class="mono">{esc(t["term_text"])}</span>', "nowrap"),
                (f'<span class="faint">{esc(t["detail"])}</span>', ""),
            ]
        )
    headers = [
        ("time (local)", ""),
        ("node", ""),
        ("observed change", ""),
        ("term", ""),
        ("evidence / notes", ""),
    ]
    table = html_table(headers, rows, scroll_class="tall")
    shown = len(filtered)
    st.markdown(
        table
        + f'<div class="table-caption"><b>{shown}</b> observed transition{"s" if shown != 1 else ""}'
        + (f" in “{esc(selected)}”" if selected != "All" else f" of {len(transitions)} total")
        + " · newest first · a term jump without a sampled candidate is reported as “advanced between samples”.</div>",
        unsafe_allow_html=True,
    )


def _render_export(samples: pd.DataFrame, transitions, runtime: Runtime) -> None:
    with st.expander("Export observed data (CSV)", expanded=False):
        st.markdown(
            '<div class="table-caption" style="margin-top:0;margin-bottom:8px;">Downloads are produced from this '
            "session's in-memory telemetry (timestamps in UTC). They are a convenience for offline analysis; nothing is "
            "written to the backend data directory.</div>",
            unsafe_allow_html=True,
        )
        cols = st.columns(2)
        with cols[0]:
            export = samples.copy()
            if not export.empty:
                export["sampled_at"] = pd.to_datetime(export["sampled_at"], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            st.download_button(
                "Download /status samples CSV",
                data=export.to_csv(index=False).encode("utf-8"),
                file_name="raftviz-status-samples.csv",
                mime="text/csv",
                key="tl_dl_samples",
                width="stretch",
                disabled=export.empty,
            )
        with cols[1]:
            if transitions:
                tdf = pd.DataFrame(
                    [
                        {
                            "observed_at_utc": pd.Timestamp(t["time"]).tz_convert("UTC").isoformat(),
                            "node_id": t["node_id"],
                            "category": t["category"],
                            "change": t["change"],
                            "term": t["term_text"],
                            "evidence": t["detail"],
                        }
                        for t in transitions
                    ]
                )
            else:
                tdf = pd.DataFrame(columns=["observed_at_utc", "node_id", "category", "change", "term", "evidence"])
            st.download_button(
                "Download observed transitions CSV",
                data=tdf.to_csv(index=False).encode("utf-8"),
                file_name="raftviz-observed-transitions.csv",
                mime="text/csv",
                key="tl_dl_transitions",
                width="stretch",
                disabled=tdf.empty,
            )
