"""Reusable HTML/CSS components for the Control Room pages."""

from __future__ import annotations

import html
from typing import Any, Iterable

from ..models import NodeStatus, ObservedEvent, Verdict
from .runtime import Runtime, age_seconds, fmt_age, fmt_clock, fmt_datetime, local_now

# ---------- escaping & primitives ----------


def esc(value: Any) -> str:
    if value is None:
        return "—"
    return html.escape(str(value), quote=True)


def chip(text: str, kind: str = "neutral") -> str:
    return f'<span class="chip {kind}">{esc(text)}</span>'


def dot(kind: str) -> str:
    return f'<span class="dot {kind}"></span>'


def mono(text: Any) -> str:
    return f'<span class="mono">{esc(text)}</span>'


def page_header(eyebrow: str, title: str, description_html: str, *, right_html: str = "") -> str:
    return (
        '<div class="page-head">'
        "<div>"
        f'<div class="page-eyebrow">{esc(eyebrow)}</div>'
        f'<h1 class="page-title">{esc(title)}</h1>'
        f'<div class="page-desc">{description_html}</div>'
        "</div>"
        f'<div class="page-head-right">{right_html}</div>'
        "</div>"
    )


def live_pill(runtime: Runtime, *, now=None) -> str:
    now = now or local_now()
    monitor = runtime.monitor
    if runtime.preview:
        return '<span class="live-pill preview"><span class="live-dot"></span>Preview · fixture data</span>'
    if monitor.is_paused:
        last = monitor.last_poll_at or monitor.store.last_sample_time()
        return (
            '<span class="live-pill paused"><span class="live-dot"></span>'
            f"Paused · last sample {esc(fmt_clock(last))}</span>"
        )
    last = monitor.last_poll_at or monitor.store.last_sample_time()
    age = age_seconds(last, now)
    age_text = "waiting" if age is None else f"{fmt_age(last, now)} ago"
    return f'<span class="live-pill live"><span class="live-dot"></span>Live · updated {esc(age_text)}</span>'


def empty_state(title: str, body_html: str, *, small: bool = False) -> str:
    cls = "empty-state small" if small else "empty-state"
    return f'<div class="{cls}"><div class="empty-title">{esc(title)}</div><div class="empty-body">{body_html}</div></div>'


def notice(html_text: str, *, kind: str = "") -> str:
    cls = f"notice {kind}".strip()
    return f'<div class="{cls}">{html_text}</div>'


def html_table(
    headers: list[tuple[str, str]],
    rows: Iterable[Iterable[Any]],
    *,
    scroll_class: str = "",
    caption_html: str = "",
    empty_html: str | None = None,
) -> str:
    """Build a styled HTML table.

    ``headers`` is a list of ``(label, css_class)``; each cell may be a raw HTML
    string or a ``(raw_html, css_class)`` tuple. Callers are responsible for
    escaping dynamic text (use ``esc``).
    """

    rows = [list(row) for row in rows]
    if not rows:
        return empty_html or empty_state("Nothing to show", "No rows match the current data.", small=True)
    head_cells = "".join(f'<th class="{esc(cls)}">{label}</th>' for label, cls in headers)
    body_rows = []
    for row in rows:
        cells = []
        for cell in row:
            if isinstance(cell, tuple):
                content, cls = cell
            else:
                content, cls = cell, ""
            cells.append(f'<td class="{esc(cls)}">{content}</td>' if cls else f"<td>{content}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")
    wrap_cls = f"table-wrap {scroll_class}".strip()
    table = (
        f'<div class="{wrap_cls}"><table class="kv-table"><thead><tr>{head_cells}</tr></thead>'
        f"<tbody>{''.join(body_rows)}</tbody></table></div>"
    )
    if caption_html:
        table += f'<div class="table-caption">{caption_html}</div>'
    return table


# ---------- verdict ----------

_VERDICT_ICON = {"good": "✓", "warn": "!", "danger": "×", "info": "…"}
_VERDICT_CHIP = {
    "offline": ("CLUSTER OFFLINE", "danger"),
    "electing": ("ELECTION IN PROGRESS", "info"),
    "leader_unreachable": ("LEADER UNREACHABLE", "warn"),
    "no_leader": ("NO LEADER OBSERVED", "warn"),
    "quorum_unconfirmed": ("QUORUM UNCONFIRMED", "warn"),
    "leader_not_ready": ("LEADER NOT READY", "warn"),
    "degraded": ("DEGRADED", "warn"),
    "nodes_disagree": ("VIEWS DISAGREE", "warn"),
    "healthy": ("HEALTHY", "good"),
}


def verdict_banner(verdict: Verdict, *, last_poll_at=None, interval_s: float = 1.0) -> str:
    icon = _VERDICT_ICON.get(verdict.severity, "…")
    chip_text, chip_kind = _VERDICT_CHIP.get(verdict.code, (verdict.code.upper(), "neutral"))
    meta: list[str] = []
    if verdict.leader_id is not None:
        meta.append(f"selected leader Node {verdict.leader_id} · term {verdict.leader_term if verdict.leader_term is not None else '?'}")
        meta.append(f"quorum evidence {verdict.evidence_count} / {verdict.majority}")
    else:
        meta.append(f"quorum needs {verdict.majority} of {verdict.total_nodes} nodes")
    meta.append(f"reachable {verdict.reachable_count} / {verdict.total_nodes}")
    if last_poll_at is not None:
        meta.append(f"latest sample {fmt_clock(last_poll_at)} local")
    meta.append(f"polling every {interval_s:g} s")
    meta_html = '<span class="sep">/</span>'.join(f"<span>{esc(m)}</span>" for m in meta)
    return (
        f'<div class="verdict {verdict.severity}">'
        f'<div class="verdict-icon">{icon}</div>'
        '<div class="verdict-body">'
        '<div class="verdict-top">'
        f'<span class="verdict-title">{esc(verdict.title)}</span>'
        f'<span class="chip {chip_kind}">{esc(chip_text)}</span>'
        "</div>"
        f'<p class="verdict-detail">{esc(verdict.detail)}</p>'
        f'<div class="verdict-meta">{meta_html}</div>'
        "</div>"
        f'<div class="verdict-time">sampled by frontend<br>{esc(fmt_clock(last_poll_at))}</div>'
        "</div>"
    )


# ---------- KPI tiles ----------


def kpi_grid(items: list[dict[str, str]]) -> str:
    cards = []
    for item in items:
        tone = item.get("tone", "")
        mono_cls = " mono" if item.get("mono") else ""
        cards.append(
            '<div class="kpi">'
            f'<div class="kpi-label">{esc(item["label"])}</div>'
            f'<div class="kpi-value {tone}{mono_cls}">{item["value"]}</div>'
            f'<div class="kpi-sub">{item["sub"]}</div>'
            "</div>"
        )
    return '<div class="kpi-grid">' + "".join(cards) + "</div>"


# ---------- node cards ----------


def _role_label(role: str | None) -> str:
    if role == "leader":
        return "Leader"
    if role == "follower":
        return "Follower"
    if role == "candidate":
        return "Candidate"
    return "Unknown"


def _num(value: Any) -> str:
    if value is None:
        return "—"
    try:
        if value != value:  # NaN
            return "—"
    except Exception:  # noqa: BLE001
        pass
    return str(int(value))


def node_card(
    sample: NodeStatus | None,
    *,
    node_id: int,
    last_known: NodeStatus | None = None,
    verdict: Verdict | None = None,
    now=None,
    poll_interval_s: float = 1.0,
) -> str:
    now = now or local_now()
    flags: list[tuple[str, str]] = []
    if verdict is not None:
        if node_id in verdict.stale_leader_ids:
            flags.append(("Stale leader view", "warn"))
        if node_id in verdict.persistent_lag_ids:
            flags.append(("Persistent lag", "warn"))
        if (
            sample is not None
            and sample.reachable
            and node_id in verdict.divergent_ids
            and node_id not in verdict.stale_leader_ids
        ):
            flags.append(("View differs", "warn"))
    flags_html = ""
    if flags:
        flags_html = '<div class="key-chips">' + "".join(chip(text, kind) for text, kind in flags) + "</div>"

    reachable = sample is not None and sample.reachable and sample.role in {"leader", "follower", "candidate"}
    if not reachable:
        error = sample.error if sample is not None and sample.error else "no /status response yet"
        if last_known is not None:
            last_line = (
                "Last known: "
                f"{_role_label(last_known.role).lower()} · term <b>{_num(last_known.term)}</b> · "
                f"leaderId <b>{_num(last_known.leader_id)}</b> · commit <b>{_num(last_known.commit_index)}</b> · "
                f"applied <b>{_num(last_known.last_applied)}</b> · log <b>{_num(last_known.log_length)}</b>"
            )
            seen_line = f"last seen {fmt_clock(last_known.sampled_at)} local"
        else:
            last_line = "No successful /status sample from this node in this session."
            seen_line = "never seen online"
        return (
            '<div class="node-card role-offline">'
            '<div class="node-head">'
            f'<span class="node-id"><span class="node-glyph offline"></span>NODE {node_id}</span>'
            f'{chip("UNREACHABLE", "offline")}'
            "</div>"
            f'<div class="node-offline-msg">GET /status failed: <b>{esc(error)}</b></div>'
            '<div class="node-foot">'
            f'<span class="state">{dot("offline")} {esc(seen_line)}</span>'
            '<span class="lat">not polled</span>'
            "</div>"
            f'<div class="node-lastknown">{last_line}</div>'
            f"{flags_html}"
            "</div>"
        )

    assert sample is not None
    role = sample.role or "follower"
    glyph = {"leader": "leader", "follower": "follower", "candidate": "candidate"}.get(role, "offline")
    card_cls = f"node-card role-{role}"
    if node_id in (verdict.stale_leader_ids if verdict else []):
        card_cls += " stale-leader"

    if role == "leader":
        if sample.ready:
            state_html = f'<span class="state tone-good">{dot("good")} Leader ready</span>'
        else:
            state_html = f'<span class="state tone-warn">{dot("warn")} Leader not ready</span>'
        role_chip = chip("LEADER", "leader")
    elif role == "candidate":
        state_html = f'<span class="state tone-warn">{dot("warn")} Campaigning · ready n/a</span>'
        role_chip = chip("CANDIDATE", "candidate")
    else:
        state_html = f'<span class="state">{dot("info")} Follower · ready n/a</span>'
        role_chip = chip("FOLLOWER", "follower")

    latency = f"poll {sample.latency_ms:.1f} ms" if sample.latency_ms is not None else "poll —"
    meta = (
        f"term <b>{_num(sample.term)}</b> · votedFor <b>{_num(sample.voted_for)}</b> · "
        f"leaderId <b>{_num(sample.leader_id)}</b>"
    )
    indices = (
        '<div class="node-indices">'
        f'<div class="node-index commit"><span>COMMIT</span><b>{_num(sample.commit_index)}</b></div>'
        f'<div class="node-index applied"><span>APPLIED</span><b>{_num(sample.last_applied)}</b></div>'
        f'<div class="node-index log"><span>LOG LEN</span><b>{_num(sample.log_length)}</b></div>'
        "</div>"
    )
    return (
        f'<div class="{card_cls}">'
        '<div class="node-head">'
        f'<span class="node-id"><span class="node-glyph {glyph}"></span>NODE {node_id}</span>'
        f"{role_chip}"
        "</div>"
        f'<div class="node-meta">{meta}</div>'
        f"{indices}"
        '<div class="node-foot">'
        f"{state_html}"
        f'<span class="lat">{esc(latency)}</span>'
        "</div>"
        f'<div class="node-lastknown">sampled {esc(fmt_clock(sample.sampled_at))} local</div>'
        f"{flags_html}"
        "</div>"
    )


# ---------- observed events feed ----------


def event_feed_html(
    events: list[ObservedEvent],
    *,
    limit: int = 8,
    footer: str = "Observed via /status polling · 1 s sampling can miss short candidate states",
    empty_title: str = "No transitions observed yet",
    empty_body: str = "Events appear when reachability, role, term, or leader hint changes between /status samples.",
    title: str = "Observed events",
    subtitle: str = "",
) -> str:
    head = (
        '<div class="panel-head">'
        f'<div class="panel-title">{esc(title)}</div>'
        f'<div class="panel-sub">{esc(subtitle)}</div>'
        "</div>"
    )
    if not events:
        return (
            '<div class="feed">'
            f"{head}"
            '<div style="padding: 4px 8px 12px 8px;">'
            f"{empty_state(empty_title, esc(empty_body), small=True)}"
            "</div>"
            f'<div class="feed-footer">{esc(footer)}</div>'
            "</div>"
        )
    items = []
    for event in events[:limit]:
        items.append(
            '<div class="event">'
            f'<div class="event-time">{esc(fmt_clock(event.timestamp))}</div>'
            f'{dot(event.severity)}'
            "<div>"
            f'<div class="event-title">{esc(event.title)}</div>'
            f'<div class="event-detail">{esc(event.detail)}</div>'
            "</div>"
            "</div>"
        )
    more = ""
    if len(events) > limit:
        more = f' · showing {limit} of {len(events)}; full list on Timeline & Elections'
    return (
        '<div class="feed">'
        f"{head}"
        f'<div class="events">{"".join(items)}</div>'
        f'<div class="feed-footer">{esc(footer)}{esc(more)}</div>'
        "</div>"
    )
