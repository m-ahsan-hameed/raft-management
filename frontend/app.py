"""Raft KV Control Room — Streamlit entrypoint and navigation."""

from __future__ import annotations

from urllib.parse import urlparse

import streamlit as st

from raftviz import theme
from raftviz.ui import age_seconds, fmt_age, fmt_clock, get_runtime, local_now
from raftviz.ui import overview, persistence, scope, workbench
from raftviz.ui import timeline as timeline_page
from raftviz.ui.components import dot, esc

st.set_page_config(
    page_title="Raft KV Control Room",
    layout="wide",
    initial_sidebar_state="expanded",
)

theme.inject_css()

# (key, title, icon) — order matches the sidebar.
_NAV_ITEMS = [
    ("command-center", "Command Center", ":material/dashboard:"),
    ("kv-workbench", "KV Workbench", ":material/tune:"),
    ("timeline", "Timeline & Elections", ":material/timeline:"),
    ("persistence", "Persistence & Recovery", ":material/database:"),
]


# --------------------------------------------------------------------------- pages


def _command_center() -> None:
    overview.render()


def _kv_workbench() -> None:
    workbench.render()


def _timeline() -> None:
    timeline_page.render()


def _persistence() -> None:
    persistence.render()


def _build_pages() -> tuple[list[st.Page], dict[str, st.Page], st.Page]:
    home = st.Page(
        _command_center,
        title="Command Center",
        icon=":material/dashboard:",
        url_path="command-center",
        default=True,
    )
    pages: dict[str, st.Page] = {
        "command-center": home,
        "kv-workbench": st.Page(
            _kv_workbench, title="KV Workbench", icon=":material/tune:", url_path="kv-workbench"
        ),
        "timeline": st.Page(
            _timeline, title="Timeline & Elections", icon=":material/timeline:", url_path="timeline"
        ),
        "persistence": st.Page(
            _persistence, title="Persistence & Recovery", icon=":material/database:", url_path="persistence"
        ),
    }
    scope_page = st.Page(
        lambda: scope.render(back_page=home),
        title="Scope & Notes",
        icon=":material/article:",
        url_path="scope",
        visibility="hidden",
    )
    return [*pages.values(), scope_page], pages, scope_page


# --------------------------------------------------------------------------- sidebar


def _brand_html() -> str:
    return (
        '<div class="brand">'
        '<div class="brand-mark">R/3</div>'
        "<div>"
        '<div class="brand-kicker">Raft KV · local</div>'
        '<div class="brand-title">Control Room</div>'
        '<div class="brand-sub">visual frontend · backend untouched</div>'
        "</div>"
        "</div>"
    )


def _render_nav(current_page: st.Page, pages: dict[str, st.Page]) -> None:
    with st.container(key="side_nav"):
        for key, title, icon in _NAV_ITEMS:
            page = pages[key]
            # Compare url_path safely; if the attribute is missing (e.g. StreamlitPage
            # created by st.navigation() internally), fall back to comparing the page
            # callables' module/qualname, which are stable identifiers.
            try:
                active = current_page.url_path == page.url_path
            except AttributeError:
                # Fall back: compare the __module__ and __qualname__ of the page functions,
                # which Streamlit uses internally to identify pages.
                current_mod = getattr(getattr(current_page, '_func', None), '__module__', '')
                current_qual = getattr(getattr(current_page, '_func', None), '__qualname__', '')
                page_mod = getattr(getattr(page, '_func', None), '__module__', '')
                page_qual = getattr(getattr(page, '_func', None), '__qualname__', '')
                active = (current_mod, current_qual) == (page_mod, page_qual)
            clicked = st.button(
                title,
                key=f"nav_{key}",
                icon=icon,
                type="primary" if active else "secondary",
                width="stretch",
            )
            if clicked and not active:
                st.switch_page(page)


def _side_live_html(runtime, now) -> str:
    monitor = runtime.monitor
    if runtime.preview:
        return (
            '<div class="side-live preview">'
            '<div class="side-live-left"><span class="side-live-dot"></span>PREVIEW</div>'
            '<div class="side-live-right">fixture scenario<br>KV calls disabled</div>'
            "</div>"
        )
    last = monitor.last_poll_at or monitor.store.last_sample_time()
    if monitor.is_paused:
        return (
            '<div class="side-live paused">'
            '<div class="side-live-left"><span class="side-live-dot"></span>PAUSED</div>'
            f'<div class="side-live-right">last sample {esc(fmt_clock(last))}<br>background polling stopped</div>'
            "</div>"
        )
    age = age_seconds(last, now)
    age_text = "waiting for first poll" if age is None else f"updated {fmt_age(last, now)} ago"
    return (
        '<div class="side-live">'
        '<div class="side-live-left"><span class="side-live-dot"></span>LIVE</div>'
        f'<div class="side-live-right">{esc(age_text)}<br>every {monitor.interval:g} s</div>'
        "</div>"
    )


def _side_verdict_html(runtime, verdict) -> str:
    if verdict.leader_id is not None:
        sub = (
            f"leader Node {verdict.leader_id} · term {verdict.leader_term} · evidence "
            f"{verdict.evidence_count}/{verdict.majority}"
        )
    else:
        sub = f"no active leader · majority needs {verdict.majority}"
    if verdict.persistent_lag_ids:
        lag = "lag: " + ", ".join(f"Node {nid}" for nid in verdict.persistent_lag_ids)
    else:
        lag = "no persistent lag flagged"
    return (
        f'<div class="side-verdict {verdict.severity}">'
        f'<div class="sv-title">{dot(verdict.severity)} {esc(verdict.title)}</div>'
        f'<div class="sv-sub">{esc(sub)}</div>'
        f'<div class="sv-data"><span>reachable <b>{verdict.reachable_count}/{verdict.total_nodes}</b></span>'
        f"<span>{esc(lag)}</span></div>"
        "</div>"
    )


def _short_endpoint(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
        return port or "local"
    return f"{host}{port}"


def _side_nodes_html(runtime, latest) -> str:
    rows = []
    for nid in runtime.node_ids:
        url = runtime.config.nodes.get(nid, "")
        short_url = _short_endpoint(url)
        sample = latest.get(nid)
        if sample is None:
            dot_cls, text = "", "waiting for sample…"
        elif not sample.reachable or sample.role is None:
            dot_cls, text = "bad", "offline"
        elif sample.role == "leader":
            dot_cls, text = "leader", f"leader · t{sample.term}"
        elif sample.role == "candidate":
            dot_cls, text = "candidate", f"candidate · t{sample.term}"
        else:
            dot_cls, text = "good", f"follower · t{sample.term}"
        rows.append(
            '<div class="side-node">'
            f'<span class="ndot {dot_cls}"></span>'
            f'<span class="ntext">Node {nid} · {esc(text)}</span>'
            f'<span class="url" title="{esc(url)}">{esc(short_url)}</span>'
            "</div>"
        )
    return '<div class="side-nodes">' + "".join(rows) + "</div>"


def _sidebar_live_body() -> None:
    runtime = get_runtime()
    now = local_now()
    samples = runtime.samples()
    latest = runtime.latest()
    verdict = runtime.verdict(latest, samples)
    monitor = runtime.monitor

    st.markdown('<div class="side-label">Sampling</div>', unsafe_allow_html=True)
    st.markdown(_side_live_html(runtime, now), unsafe_allow_html=True)

    if not runtime.preview:
        paused = monitor.is_paused
        if st.button(
            "Resume sampling" if paused else "Pause sampling",
            key="side_pause_btn",
            width="stretch",
            help="Pause or resume background GET /status polling. KV operations remain available while paused.",
        ):
            if paused:
                monitor.resume()
            else:
                monitor.pause()
            st.rerun(scope="app")
        options = [0.5, 1.0, 2.0, 5.0]
        if st.session_state.get("side_interval") not in options:
            current = monitor.interval
            st.session_state["side_interval"] = current if current in options else 1.0
        chosen = st.selectbox(
            "Sampling interval",
            options=options,
            key="side_interval",
            format_func=lambda v: f"every {v:g} s",
        )
        if chosen is not None and abs(float(chosen) - float(monitor.interval)) > 1e-9:
            monitor.set_interval(float(chosen))
            st.rerun(scope="app")
    else:
        st.markdown(
            '<div class="form-caption" style="margin:2px 2px 6px 2px;">Frozen 9-minute fixture scenario. '
            "Sampling controls are disabled in preview.</div>",
            unsafe_allow_html=True,
        )

    st.markdown('<div class="side-label">Cluster verdict</div>', unsafe_allow_html=True)
    st.markdown(_side_verdict_html(runtime, verdict), unsafe_allow_html=True)

    st.markdown('<div class="side-label">Nodes</div>', unsafe_allow_html=True)
    st.markdown(_side_nodes_html(runtime, latest), unsafe_allow_html=True)


def _render_footer(scope_page: st.Page) -> None:
    st.markdown(
        '<div class="side-local-note">'
        "<b>Local tool · no auth / TLS.</b> The backend is unchanged; this dashboard calls only "
        "<span class='mono' style='font-size:0.65rem;'>GET /status</span> and "
        "<span class='mono' style='font-size:0.65rem;'>POST /kv/{get,set,delete}</span>, plus optional read-only "
        "<span class='mono' style='font-size:0.65rem;'>raft-state.json</span> reads. Keep it bound to localhost. "
        "Telemetry is in memory and resets with the process."
        "</div>",
        unsafe_allow_html=True,
    )
    if st.button("Scope & Notes  →", key="side_scope_btn", width="stretch"):
        st.switch_page(scope_page)


# --------------------------------------------------------------------------- layout


def main() -> None:
    pages, page_map, scope_page = _build_pages()
    # Routing is driven by the custom sidebar nav below, so the built-in nav is hidden.
    current_page = st.navigation(list(pages), position="hidden")

    runtime = get_runtime()
    with st.sidebar:
        st.markdown(_brand_html(), unsafe_allow_html=True)
        _render_nav(current_page, page_map)
        side_run_every = None if (runtime.preview or runtime.monitor.is_paused) else 2.0
        st.fragment(_sidebar_live_body, run_every=side_run_every)()
        _render_footer(scope_page)

    current_page.run()
    # Hidden sentinel emitted last so screenshot tooling can detect a finished render.
    st.markdown('<div id="raftviz-page-end" aria-hidden="true" style="display:none;"></div>', unsafe_allow_html=True)


main()
