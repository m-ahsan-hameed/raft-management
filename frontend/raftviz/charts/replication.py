"""Replication progress chart: lastApplied → commitIndex → logLength per node."""

from __future__ import annotations

import numpy as np
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator

from ..models import NodeStatus
from ..theme import (
    APPLIED,
    BORDER,
    COMMITTED,
    FAINT,
    FOLLOWER,
    LEADER,
    MUTED,
    OFFLINE,
    ROLE_COLORS,
    SURFACE,
    TEXT,
    TRACK,
    UNCOMMITTED,
    apply_mpl_theme,
    rgba,
)
from ._common import plt


def _value(value: float | None) -> int:
    if value is None:
        return 0
    try:
        if np.isnan(value):
            return 0
    except TypeError:
        pass
    return int(value)


def replication_figure(
    latest: dict[int, NodeStatus],
    node_ids: list[int],
    *,
    figsize: tuple[float, float] = (11.6, 3.8),
) -> Figure:
    """Horizontal lanes show how far each node has stored, committed, and applied."""

    apply_mpl_theme()
    fig = Figure(figsize=figsize, facecolor=SURFACE)
    ax = fig.add_axes([0.115, 0.165, 0.675, 0.585])
    info = fig.add_axes([0.802, 0.165, 0.185, 0.585])
    info.set_xlim(0, 1)
    info.set_ylim(-0.62, max(1, len(node_ids)) - 0.38)
    info.axis("off")

    fig.text(0.025, 0.945, "Replication progress", color=TEXT, fontsize=12.5, fontweight="bold")
    fig.text(
        0.025,
        0.892,
        "Latest /status indices per node · applied → committed → stored log suffix",
        color=MUTED,
        fontsize=8.0,
    )

    handles = [
        Patch(facecolor=APPLIED, edgecolor=APPLIED, label="Applied"),
        Patch(facecolor=rgba(APPLIED, 0.34), edgecolor=rgba("#9ADBD3", 0.8), linewidth=0.8, label="Committed"),
        Patch(facecolor=rgba(UNCOMMITTED, 0.20), edgecolor=UNCOMMITTED, hatch="////", label="Uncommitted log"),
    ]
    legend = fig.legend(
        handles=handles,
        loc="upper right",
        bbox_to_anchor=(0.982, 0.955),
        ncol=3,
        frameon=False,
        fontsize=7.6,
        handlelength=1.25,
        columnspacing=1.1,
        handletextpad=0.5,
    )
    for text in legend.get_texts():
        text.set_color(MUTED)

    reachable_nodes = [
        node_id
        for node_id in node_ids
        if node_id in latest and latest[node_id].reachable and latest[node_id].role is not None
    ]
    if not reachable_nodes:
        ax.axis("off")
        fig.text(
            0.48,
            0.42,
            "No live node data",
            ha="center",
            va="center",
            color=MUTED,
            fontsize=10.2,
            fontweight="bold",
        )
        fig.text(
            0.48,
            0.31,
            "Replication indices appear when at least one node answers /status.",
            ha="center",
            va="center",
            color=FAINT,
            fontsize=8.2,
        )
        return fig

    max_index = 1
    for node_id in reachable_nodes:
        status = latest[node_id]
        max_index = max(
            max_index,
            _value(status.commit_index),
            _value(status.last_applied),
            _value(status.log_length),
            1,
        )
    x_limit = max_index + max(1.4, max_index * 0.07)

    for row_index, node_id in enumerate(node_ids):
        y = len(node_ids) - 1 - row_index
        status = latest.get(node_id)
        reachable = node_id in reachable_nodes and status is not None
        role = (status.role if status is not None else None) or "offline"
        role_color = ROLE_COLORS.get(role, OFFLINE)

        # Lane label (node id + role) drawn to the left of the axis.
        trans = ax.get_yaxis_transform()
        ax.text(-0.022, y + 0.11, f"NODE {node_id:02d}", transform=trans, ha="right", va="center", color=TEXT, fontsize=8.0, fontweight="bold", family="monospace", clip_on=False)
        role_text = "UNREACHABLE" if not reachable else role.upper()
        ax.text(-0.022, y - 0.17, role_text, transform=trans, ha="right", va="center", color=role_color if reachable else OFFLINE, fontsize=6.8, fontweight="bold", family="monospace", clip_on=False)

        # Full-width background track.
        ax.barh(y, x_limit, left=0, height=0.38, color=TRACK, edgecolor="none", zorder=1)

        if not reachable:
            assert status is not None
            ax.barh(
                y,
                x_limit,
                left=0,
                height=0.38,
                color=rgba(OFFLINE, 0.10),
                edgecolor="none",
                hatch="////",
                zorder=2,
            )
            ax.text(0.12, y, "no /status response", va="center", ha="left", color=OFFLINE, fontsize=7.6, style="italic", zorder=4)
            info.text(0.0, y + 0.09, "no live data", color=FAINT, fontsize=7.4, va="center")
            info.text(0.0, y - 0.17, "—", color=FAINT, fontsize=7.2, va="center", family="monospace")
            continue

        assert status is not None
        log_length = _value(status.log_length)
        commit_index = min(_value(status.commit_index), log_length) if log_length else 0
        commit_index = max(commit_index, 0)
        last_applied = min(_value(status.last_applied), commit_index) if commit_index else 0
        last_applied = max(last_applied, 0)
        apply_lag = max(0, _value(status.commit_index) - _value(status.last_applied))
        uncommitted_tail = max(0, log_length - _value(status.commit_index))

        if last_applied > 0:
            ax.barh(y, last_applied, left=0, height=0.38, color=APPLIED, edgecolor="none", zorder=3)
        if commit_index > last_applied:
            ax.barh(y, commit_index - last_applied, left=last_applied, height=0.38, color=rgba(APPLIED, 0.34), edgecolor="none", zorder=3)
        if log_length > commit_index:
            ax.barh(
                y,
                log_length - commit_index,
                left=commit_index,
                height=0.38,
                color=rgba(UNCOMMITTED, 0.18),
                edgecolor=rgba(UNCOMMITTED, 0.8),
                hatch="////",
                linewidth=0.8,
                zorder=3,
            )

        # Markers: applied circle, committed diamond, log end bar.
        if last_applied > 0:
            ax.plot([last_applied], [y], marker="o", markersize=4.6, color=APPLIED, markeredgecolor="#0A1322", markeredgewidth=0.8, zorder=5)
        if _value(status.commit_index) > 0:
            ax.plot([_value(status.commit_index)], [y], marker="D", markersize=4.4, color=COMMITTED, markeredgecolor="#0A1322", markeredgewidth=0.7, zorder=5)
        if log_length > 0:
            ax.plot([log_length], [y], marker="|", markersize=11, color=UNCOMMITTED, markeredgewidth=1.9, zorder=5)

        # Right-side monospaced readout.
        applied_val = _value(status.last_applied)
        commit_val = _value(status.commit_index)
        info.text(0.0, y + 0.10, f"A {applied_val}", color=APPLIED, fontsize=7.4, fontweight="bold", family="monospace", va="center")
        info.text(0.34, y + 0.10, f"C {commit_val}", color="#8BBEFF", fontsize=7.4, fontweight="bold", family="monospace", va="center")
        info.text(0.66, y + 0.10, f"L {log_length}", color="#F6D38C", fontsize=7.4, fontweight="bold", family="monospace", va="center")
        tail_color = UNCOMMITTED if uncommitted_tail else MUTED
        lag_color = UNCOMMITTED if apply_lag else MUTED
        info.text(0.0, y - 0.18, f"tail {uncommitted_tail}", color=tail_color, fontsize=7.0, family="monospace", va="center")
        info.text(0.47, y - 0.18, f"lag {apply_lag}", color=lag_color, fontsize=7.0, family="monospace", va="center")
        if status.role == "leader":
            info.text(0.865, y - 0.18, "READY" if status.ready else "NOT READY", color=LEADER if status.ready else FOLLOWER, fontsize=6.3, fontweight="bold", family="monospace", va="center")

    # Axis styling.
    ax.set_xlim(0, x_limit)
    ax.set_ylim(-0.62, len(node_ids) - 0.38)
    ax.set_yticks([])
    ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=8))
    ax.tick_params(axis="x", colors=MUTED, labelsize=7.6, pad=6)
    ax.set_xlabel("Log index", color=FAINT, fontsize=7.8, labelpad=4)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BORDER)
    ax.grid(axis="x", color=BORDER, linewidth=0.7, alpha=0.55, zorder=0)
    ax.set_axisbelow(True)
    info.text(0.0, len(node_ids) - 0.27, "A applied · C commit · L log", color=FAINT, fontsize=6.6, family="monospace", va="center")
    return fig
