"""Session request/attempt latency chart (client-observed timings only)."""

from __future__ import annotations

from collections import OrderedDict

import numpy as np
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator

from ..derive import attempts_frame
from ..models import RequestResult
from ..theme import FAINT, MUTED, SURFACE, TEXT, apply_mpl_theme, outcome_color, rgba
from ._common import empty_chart, plt, style_open_axes

_OUTCOME_LABELS = {
    "success": "Success",
    "redirect": "409 redirect",
    "not_leader": "409 not leader",
    "unavailable": "503 unavailable",
    "timeout": "Client timeout",
    "network_error": "Network error",
    "client_error": "400 invalid",
    "server_error": "5xx server error",
    "http_error": "Other HTTP error",
    "unknown": "Unknown",
}


def _attempt_label(row: dict) -> str:
    status = row.get("http_status")
    if status is not None and status == status:
        return f"N{int(row['node_id'])} · {int(status)}"
    code = str(row.get("error_code") or row.get("outcome") or "err")
    short = {
        "timeout": "timeout",
        "network_error": "network",
        "unavailable": "503",
        "not_leader": "409",
    }.get(code, code[:8])
    return f"N{int(row['node_id'])} · {short}"


def session_latency_figure(
    traces: list[RequestResult],
    *,
    figsize: tuple[float, float] = (7.4, 3.85),
) -> Figure:
    """Bars for every HTTP attempt in this session, coloured by outcome."""

    apply_mpl_theme()
    fig = Figure(figsize=figsize, facecolor=SURFACE)
    fig.text(0.03, 0.948, "Session request latency", color=TEXT, fontsize=12.5, fontweight="bold")
    frame = attempts_frame(traces)
    if frame.empty:
        fig.text(
            0.03,
            0.888,
            "Client-observed per-attempt duration, not server-side Raft RPC latency",
            color=MUTED,
            fontsize=8.0,
        )
        empty_chart(
            fig,
            "No requests in this session yet",
            "Run a get, set, or delete operation to record attempts and latency.",
        )
        return fig

    n_ops = len(traces)
    fig.text(
        0.03,
        0.888,
        f"One bar per HTTP attempt, client-observed (not server-side Raft RPC time) · {len(frame)} attempts across {n_ops} operation"
        + ("" if n_ops == 1 else "s")
        + " · this session",
        color=MUTED,
        fontsize=8.0,
    )

    ax = fig.add_axes([0.085, 0.205, 0.895, 0.575])
    style_open_axes(ax, grid_axis="y")

    records = frame.to_dict("records")
    x = np.arange(len(records), dtype=float)
    latencies = np.array([max(0.5, float(r["latency_ms"] or 0.0)) for r in records])
    outcomes = [str(r["outcome"]) for r in records]
    max_latency = float(latencies.max())
    y_top = max_latency * 1.34 + 4.0

    for idx, (record, outcome) in enumerate(zip(records, outcomes)):
        color = outcome_color(outcome)
        is_success = outcome == "success"
        hatch = None if is_success else ("xx" if outcome in {"unavailable", "timeout", "server_error", "network_error"} else "//")
        ax.bar(
            x[idx],
            latencies[idx],
            width=0.56,
            color=rgba(color, 0.82 if is_success else 0.42),
            edgecolor=color,
            linewidth=1.25 if is_success else 1.05,
            hatch=hatch,
            zorder=3,
        )
        # Marker at the bar top: filled dot for success, cross for failures.
        ax.plot(
            [x[idx]],
            [latencies[idx]],
            marker="o" if is_success else "X",
            markersize=4.4 if is_success else 6.0,
            color=color,
            markeredgecolor=SURFACE,
            markeredgewidth=0.7,
            zorder=5,
        )
        if len(records) <= 18:
            value_text = f"{latencies[idx]:,.0f} ms" if latencies[idx] >= 10 else f"{latencies[idx]:.1f} ms"
            ax.text(
                x[idx],
                latencies[idx] + y_top * 0.018,
                value_text,
                ha="center",
                va="bottom",
                color=TEXT if is_success else color,
                fontsize=6.9,
                fontweight="bold",
                family="monospace",
                zorder=6,
            )
            if len(records) <= 12:
                ax.text(
                    x[idx],
                    latencies[idx] + y_top * 0.092,
                    _attempt_label(record),
                    ha="center",
                    va="bottom",
                    color=MUTED if is_success else color,
                    fontsize=6.5,
                    family="monospace",
                    zorder=6,
                )

    ax.set_xlim(-0.62, len(records) - 0.38)
    ax.set_ylim(0, y_top)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
    ax.set_ylabel("Latency (ms)", color=MUTED, fontsize=7.8)
    ax.tick_params(axis="y", labelsize=7.4)
    ax.tick_params(axis="x", labelsize=0, length=0)
    tick_step = 1 if len(records) <= 12 else max(1, len(records) // 10)
    tick_positions = list(range(0, len(records), tick_step))
    labels = []
    for pos in tick_positions:
        record = records[pos]
        op = str(record["operation"]).upper()
        mode = "R" if record["mode"] == "raw" else "A"
        labels.append(f"#{int(record['sequence'])}\n{op[:3]}·{mode}")
    ax.set_xticks(tick_positions)
    ax.set_xticklabels(labels, fontsize=6.8, family="monospace", color=MUTED, linespacing=1.35)
    ax.tick_params(axis="x", pad=4)

    # Legend of outcomes present, in first-seen order.
    seen: "OrderedDict[str, int]" = OrderedDict()
    for outcome in outcomes:
        seen[outcome] = seen.get(outcome, 0) + 1
    handles = []
    for outcome, count in seen.items():
        color = outcome_color(outcome)
        is_success = outcome == "success"
        hatch = None if is_success else ("xx" if outcome in {"unavailable", "timeout", "server_error", "network_error"} else "//")
        handles.append(
            Patch(
                facecolor=rgba(color, 0.82 if is_success else 0.42),
                edgecolor=color,
                hatch=hatch,
                label=f"{_OUTCOME_LABELS.get(outcome, outcome)} ×{count}",
            )
        )
    legend = ax.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.0, 1.035),
        ncol=min(len(handles), 4),
        frameon=False,
        fontsize=7.2,
        handlelength=1.3,
        columnspacing=0.9,
        handletextpad=0.45,
    )
    for text in legend.get_texts():
        text.set_color(MUTED)
    fig.text(
        0.03,
        0.026,
        "A = auto-route (may retry)   ·   R = raw probe (one attempt)   ·   labels: node · HTTP status/error",
        color=FAINT,
        fontsize=6.9,
        family="monospace",
    )
    return fig


__all__ = ["session_latency_figure"]
