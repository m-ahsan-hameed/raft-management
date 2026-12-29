"""Command Center — what is the cluster doing right now?"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from ..charts import leadership_timeline_figure, replication_figure, topology_figure
from ..theme import plt
from . import get_runtime, local_now
from .components import (
    chip,
    empty_state,
    esc,
    event_feed_html,
    kpi_grid,
    live_pill,
    node_card,
    notice,
    page_header,
    verdict_banner,
)

DESCRIPTION = (
    "Live cluster state inferred from each node's local <code>GET /status</code> response. "
    "The verdict separates <b>reports leader</b> from <b>majority confirms leader</b> — it never treats a "
    "follower's <code>ready: false</code> as an error."
)


def render() -> None:
    runtime = get_runtime()
    st.markdown(
        page_header("Command Center", "Cluster overview", DESCRIPTION, right_html=live_pill(runtime)),
        unsafe_allow_html=True,
    )
    if runtime.preview:
        st.markdown(
            notice(
                "<b>Preview mode.</b> Every number, event, trace and log entry on this dashboard is synthetic fixture data "
                "built from <span class='mono'>raftviz/fixtures.py</span>. No cluster is contacted and KV operations are disabled. "
                "Run without <span class='mono'>RAFTVIZ_PREVIEW</span> to monitor a real cluster.",
                kind="",
            ),
            unsafe_allow_html=True,
        )
    run_every = None if runtime.preview else 1.0
    st.fragment(_live_body, run_every=run_every)()


def _setup_card_html(runtime, last_known) -> str:
    commands = ", ".join(f"<span class='mono'>node server.js {nid}</span>" for nid in runtime.node_ids)
    urls = " · ".join(f"Node {nid}: <span class='mono'>{esc(url)}</span>" for nid, url in runtime.config.nodes.items())
    if last_known:
        last_ok = max(s.sampled_at for s in last_known.values())
        from .runtime import fmt_clock

        last_ok_text = f"{fmt_clock(last_ok)} local"
    else:
        last_ok_text = "never in this session"
    return notice(
        "<b>Cluster offline — no node answered <span class='mono'>GET /status</span>.</b><br>"
        f"Start the nodes from the repository root: {commands}.<br>"
        f"Configured URLs: {urls}.<br>"
        f"Last successful poll: <span class='mono'>{esc(last_ok_text)}</span>. "
        "Sampling continues in the background; this page recovers on its own when a node responds.",
        kind="warn",
    )


def _live_body() -> None:
    runtime = get_runtime()
    now = local_now()
    samples = runtime.samples()
    latest = runtime.latest()
    last_known = runtime.last_known()
    verdict = runtime.verdict(latest, samples)
    events = runtime.events(samples)
    node_ids = runtime.node_ids
    last_poll = runtime.monitor.last_poll_at or runtime.monitor.store.last_sample_time()
    interval = runtime.monitor.interval if not runtime.preview else 1.0

    # ---------- Verdict banner ----------
    st.markdown(
        verdict_banner(verdict, last_poll_at=last_poll, interval_s=interval),
        unsafe_allow_html=True,
    )

    if verdict.code == "offline":
        st.markdown(_setup_card_html(runtime, last_known), unsafe_allow_html=True)
        if not runtime.preview:
            cols = st.columns([1.3, 4.7, 4.0])
            with cols[0]:
                if st.button("Poll all nodes now", key="overview_poll_now", width="stretch"):
                    runtime.monitor.poll_once()
                    st.rerun()

    reachable_status = [s for s in latest.values() if s.reachable and s.role is not None]
    max_commit = max((int(s.commit_index or 0) for s in reachable_status), default=None)
    max_log = max((int(s.log_length or 0) for s in reachable_status), default=None)
    distinct_terms = sorted({int(s.term) for s in reachable_status if s.term is not None})
    active = latest.get(verdict.leader_id) if verdict.leader_id is not None else None
    active_ready = bool(active is not None and active.reachable and active.ready)

    # ---------- KPI tiles ----------
    if verdict.leader_id is not None:
        leader_value = f"Node {verdict.leader_id}"
        leader_tone = "warn"
        leader_sub = (
            f"term {verdict.leader_term} · {'leader ready' if active_ready else 'leader not ready yet'}"
            if verdict.evidence_count >= verdict.majority
            else f"term {verdict.leader_term} · majority has not confirmed"
        )
    else:
        leader_value = "None observed"
        leader_tone = "danger" if verdict.code == "offline" else "warn"
        leader_sub = "no reachable node reports role: leader"

    if distinct_terms:
        term_value = str(distinct_terms[-1])
        term_tone = ""
        term_sub = (
            "all reachable nodes agree"
            if len(distinct_terms) == 1
            else f"terms seen: {', '.join(str(t) for t in distinct_terms)}"
        )
    else:
        term_value = "—"
        term_tone = "warn"
        term_sub = "no reachable node"

    reach = verdict.reachable_count
    total = verdict.total_nodes or 1
    share = reach / total
    reach_tone = "good" if reach == total else ("warn" if reach >= verdict.majority else "danger")
    evidence_tone = "good" if verdict.leader_id is not None and verdict.evidence_count >= verdict.majority else "warn"
    if verdict.leader_id is None:
        evidence_value = "—"
        evidence_sub = f"majority of {verdict.majority} required for any read or write"
    else:
        evidence_value = f"{verdict.evidence_count} / {verdict.majority}"
        evidence_sub = "leader + same-term supporters naming it"

    if max_commit is None:
        commit_value = "—"
        commit_sub = "no reachable node"
    else:
        commit_value = str(max_commit)
        tail = max(0, (max_log or 0) - max_commit)
        commit_sub = f"max logLength {max_log} · uncommitted tail {tail}"

    kpis = [
        {"label": "Active leader", "value": esc(leader_value), "sub": esc(leader_sub), "tone": leader_tone},
        {"label": "Term", "value": esc(term_value), "sub": esc(term_sub), "tone": term_tone, "mono": True},
        {
            "label": "Reachable",
            "value": f"{reach} / {total}",
            "sub": f"majority requires {verdict.majority} of {total}",
            "tone": reach_tone if reach < total else "good",
            "mono": True,
        },
        {
            "label": "Quorum evidence",
            "value": evidence_value,
            "sub": evidence_sub,
            "tone": evidence_tone,
            "mono": True,
        },
        {"label": "Max commit index", "value": commit_value, "sub": esc(commit_sub), "tone": "", "mono": True},
    ]
    st.markdown(kpi_grid(kpis), unsafe_allow_html=True)

    # ---------- Node cards + topology ----------
    left, right = st.columns([5.0, 7.0], gap="medium")
    with left:
        for nid in node_ids:
            st.markdown(
                node_card(
                    latest.get(nid),
                    node_id=nid,
                    last_known=last_known.get(nid),
                    verdict=verdict,
                    now=now,
                    poll_interval_s=interval,
                ),
                unsafe_allow_html=True,
            )
    with right:
        fig = topology_figure(latest, verdict, node_ids, figsize=(7.6, 4.7))
        st.pyplot(fig, width="stretch")
        plt.close(fig)

    # ---------- Replication progress ----------
    fig = replication_figure(latest, node_ids, figsize=(11.6, 3.6))
    st.pyplot(fig, width="stretch")
    plt.close(fig)

    # ---------- Timeline + events ----------
    window_s = 600
    window_df = samples
    if not samples.empty:
        cutoff = samples["sampled_at"].max() - pd.Timedelta(seconds=window_s)
        window_df = samples[samples["sampled_at"] >= cutoff]
    tl_col, feed_col = st.columns([7.3, 4.7], gap="medium")
    with tl_col:
        fig = leadership_timeline_figure(
            window_df, node_ids, events=events, figsize=(7.9, 4.55), compact=True
        )
        st.pyplot(fig, width="stretch")
        plt.close(fig)
    with feed_col:
        recent_count = sum(1 for e in events)
        st.markdown(
            event_feed_html(
                events,
                limit=8,
                subtitle=f"{recent_count} observed · newest first",
                footer=(
                    "Observed via /status polling · events are derived from sample transitions, not backend logs · "
                    "1 s sampling can miss short candidate states"
                ),
            ),
            unsafe_allow_html=True,
        )

    # ---------- Footer note ----------
    st.markdown(
        '<div class="table-caption" style="margin-top:10px;">'
        "Every value on this page is observed by this dashboard from <b>GET /status</b> and shown in local time; "
        "node clocks are not involved. History lives in an in-memory ring buffer (1,800 samples per node) and resets when the "
        "dashboard process restarts. <b>ready</b> is only meaningful on a leader: followers always report <b>false</b>, which is "
        "displayed neutrally."
        "</div>",
        unsafe_allow_html=True,
    )
