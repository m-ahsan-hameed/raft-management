"""Leadership, term, and replication history charts over the sampling window."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator

from ..derive import compute_verdict
from ..models import NodeStatus, ObservedEvent
from ..theme import (
    APPLIED,
    BORDER,
    CANDIDATE,
    COMMITTED,
    FAINT,
    FOLLOWER,
    LEADER,
    MUTED,
    NODE_COLORS,
    OFFLINE,
    ROLE_COLORS,
    SURFACE,
    TEXT,
    UNCOMMITTED,
    apply_mpl_theme,
    node_color,
    rgba,
    term_color,
)
from ._common import (
    empty_chart,
    format_time_axis,
    plot_step_segments,
    plt,
    style_open_axes,
    tick_interval_seconds,
    to_local_naive,
)

_NODE_MARKERS = {0: "o", 1: "s", 2: "^", 3: "D", 4: "v", 5: "P"}


def _node_marker(index: int) -> str:
    return _NODE_MARKERS.get(index % 6, "o")


def _fmt_clock(ts: pd.Timestamp) -> str:
    return ts.strftime("%H:%M:%S")


def _global_ticks(samples_df: pd.DataFrame) -> pd.Series:
    return pd.Series(pd.to_datetime(samples_df["sampled_at"], utc=True).unique()).sort_values().reset_index(drop=True)


def _node_matrix(samples_df: pd.DataFrame, node_ids: list[int], column: str) -> pd.DataFrame:
    """Pivot one column to ticks x node_ids, keeping missing samples as NaN."""

    df = samples_df.copy()
    df["sampled_at"] = pd.to_datetime(df["sampled_at"], utc=True)
    pivoted = df.pivot_table(index="sampled_at", columns="node_id", values=column, aggfunc="last")
    pivoted = pivoted.sort_index()
    for node_id in node_ids:
        if node_id not in pivoted.columns:
            pivoted[node_id] = np.nan
    return pivoted[node_ids]


def _reachable_matrix(samples_df: pd.DataFrame, node_ids: list[int]) -> pd.DataFrame:
    pivoted = _node_matrix(samples_df, node_ids, "reachable")
    return pivoted.fillna(False).astype(bool)


def _role_matrix(samples_df: pd.DataFrame, node_ids: list[int]) -> pd.DataFrame:
    roles = _node_matrix(samples_df, node_ids, "role").astype("object")
    reach = _reachable_matrix(samples_df, node_ids)
    return roles.where(reach, other="offline").fillna("offline")


def _window_caption(samples_df: pd.DataFrame, interval: float) -> str:
    times = to_local_naive(samples_df["sampled_at"])
    start, end = times.min(), times.max()
    span = max(0.0, (end - start).total_seconds())
    if span >= 120:
        span_text = f"{span / 60:.1f} min"
    else:
        span_text = f"{span:.0f} s"
    return f"window {_fmt_clock(start)}–{_fmt_clock(end)} local · {span_text} · sampled every ~{interval:.1f} s"


def leadership_timeline_figure(
    samples_df: pd.DataFrame,
    node_ids: list[int],
    *,
    events: Iterable[ObservedEvent] = (),
    figsize: tuple[float, float] = (12.0, 4.25),
    compact: bool = False,
) -> Figure:
    """Role spans per node lane, hatched offline gaps, leader annotations, and a leader-term strip."""

    apply_mpl_theme()
    fig = Figure(figsize=figsize, facecolor=SURFACE)
    interval = tick_interval_seconds(samples_df)
    left_margin = 0.092 if compact else 0.078

    fig.text(0.022, 0.952, "Leadership timeline", color=TEXT, fontsize=12.5, fontweight="bold")
    if samples_df is None or samples_df.empty:
        fig.text(
            0.022,
            0.893,
            "Observed roles from /status polling · gaps are not interpolated",
            color=MUTED,
            fontsize=8.0,
        )
        empty_chart(fig, "No samples in this window", "Leadership spans appear after the first /status poll.")
        return fig
    if compact:
        times = to_local_naive(samples_df["sampled_at"])
        start_c, end_c = times.min(), times.max()
        span_s = max(0.0, (end_c - start_c).total_seconds())
        span_txt = f"{span_s / 60:.1f} min" if span_s >= 120 else f"{span_s:.0f} s"
        subtitle = (
            f"Observed role per /status sample · {start_c.strftime('%H:%M')}–{end_c.strftime('%H:%M')} local · "
            f"{span_txt} · hatched = unreachable"
        )
        sub_size = 7.5
    else:
        subtitle = f"Observed role on every /status sample · {_window_caption(samples_df, interval)} · hatched = unreachable"
        sub_size = 8.0
    fig.text(0.022, 0.892, subtitle, color=MUTED, fontsize=sub_size)

    node_ids = sorted(node_ids)
    roles = _role_matrix(samples_df, node_ids)
    tick_index = pd.DatetimeIndex(roles.index.tz_convert("UTC"))
    local_dt = tick_index.tz_convert(_local_tz_name())
    x_values = local_dt.to_pydatetime()
    step_end = (local_dt[-1] + pd.Timedelta(seconds=interval)).to_pydatetime()

    ax = fig.add_axes([left_margin, 0.305, 0.975 - left_margin, 0.505])
    ax.set_facecolor(SURFACE)
    lane_y = {node_id: float(len(node_ids) - 1 - idx) for idx, node_id in enumerate(node_ids)}
    bar_height = 0.54

    # ---- Spans ----
    for node_id in node_ids:
        y = lane_y[node_id]
        states = roles[node_id].tolist()
        n_ticks = len(states)
        run_start = 0
        spans: list[tuple[int, int, str]] = []
        for i in range(1, n_ticks + 1):
            if i == n_ticks or states[i] != states[run_start]:
                spans.append((run_start, i - 1, states[run_start]))
                run_start = i
        for start_i, end_i, state in spans:
            x0 = local_dt[start_i].to_pydatetime()
            if end_i + 1 < n_ticks:
                x1 = local_dt[end_i + 1].to_pydatetime()
            else:
                x1 = step_end
            width_days = (x1 - x0).total_seconds() / 86400.0
            if state == "offline":
                ax.barh(
                    y,
                    width_days,
                    left=x0,
                    height=bar_height,
                    color=rgba(OFFLINE, 0.16),
                    edgecolor=rgba(OFFLINE, 0.85),
                    linewidth=0.9,
                    hatch="////",
                    zorder=3,
                )
            else:
                color = ROLE_COLORS.get(state, OFFLINE)
                ax.barh(
                    y,
                    width_days,
                    left=x0,
                    height=bar_height,
                    color=rgba(color, 0.82 if state == "leader" else 0.62),
                    edgecolor=color,
                    linewidth=0.9,
                    zorder=3,
                )
                # Thin top highlight on leader spans for a non-color cue.
                if state == "leader":
                    ax.plot(
                        [x0, x1],
                        [y + bar_height / 2 - 0.035, y + bar_height / 2 - 0.035],
                        color=rgba("#FFF3D6", 0.85),
                        linewidth=1.2,
                        solid_capstyle="butt",
                        zorder=4,
                    )

    # ---- Leader-change annotations ----
    change_events = [e for e in events if e.kind == "role" and "became leader" in e.title]
    change_events = sorted(change_events, key=lambda e: e.timestamp)[-4:]
    ax_top = len(node_ids) - 0.5 + 0.12
    for idx, event in enumerate(change_events):
        event_local = pd.Timestamp(event.timestamp).tz_convert("UTC").tz_convert(_local_tz_name())
        x = event_local.to_pydatetime()
        ax.axvline(x, color=rgba(LEADER, 0.5), linewidth=1.0, linestyle=(0, (3, 3)), zorder=2)
        y_text = ax_top + 0.12 + 0.12 * (idx % 2)
        label = event.title.replace(" became leader", " → leader")
        ax.annotate(
            label,
            xy=(x, len(node_ids) - 0.5 + bar_height / 2),
            xytext=(x, y_text),
            ha="center",
            va="bottom",
            color=LEADER,
            fontsize=7.0,
            fontweight="bold",
            family="monospace",
            arrowprops={"arrowstyle": "-", "color": rgba(LEADER, 0.65), "linewidth": 0.8},
            bbox={"boxstyle": "round,pad=0.22", "facecolor": SURFACE, "edgecolor": "none", "alpha": 0.96},
            zorder=7,
        )

    ax.set_xlim(local_dt[0].to_pydatetime(), step_end)
    ax.set_ylim(-0.62, len(node_ids) - 0.02 + (0.28 if change_events else 0.0))
    ax.set_yticks([lane_y[nid] for nid in node_ids])
    ax.set_yticklabels([f"NODE {nid}" for nid in node_ids], color=TEXT, fontsize=8.2, fontweight="bold", family="monospace")
    ax.tick_params(axis="y", length=0, pad=8)
    ax.tick_params(axis="x", labelbottom=False, length=0)
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    ax.grid(axis="x", color=BORDER, linewidth=0.7, alpha=0.55, zorder=0)
    ax.set_axisbelow(True)
    # Subtle lane separators.
    for y in np.arange(0.5, len(node_ids) - 0.5, 1.0):
        ax.axhline(y, color=rgba(BORDER, 0.55), linewidth=0.7, zorder=0)

    # ---- Legend ----
    handles = [
        Patch(facecolor=rgba(LEADER, 0.82), edgecolor=LEADER, label="Leader"),
        Patch(facecolor=rgba(FOLLOWER, 0.62), edgecolor=FOLLOWER, label="Follower"),
        Patch(facecolor=rgba(CANDIDATE, 0.62), edgecolor=CANDIDATE, label="Candidate"),
        Patch(facecolor=rgba(OFFLINE, 0.16), edgecolor=rgba(OFFLINE, 0.85), hatch="////", label="Unreachable"),
    ]
    legend = fig.legend(
        handles=handles,
        loc="upper right",
        bbox_to_anchor=(0.978, 0.965),
        ncol=4,
        frameon=False,
        fontsize=7.6,
        handlelength=1.2,
        columnspacing=1.0,
        handletextpad=0.45,
    )
    for text in legend.get_texts():
        text.set_color(MUTED)

    # ---- Leader term strip ----
    ax_term = fig.add_axes([left_margin, 0.105, 0.975 - left_margin, 0.135], sharex=ax)
    ax_term.set_facecolor(SURFACE)
    terms_df = _node_matrix(samples_df, node_ids, "term")
    leader_rows = roles.eq("leader") & _reachable_matrix(samples_df, node_ids)
    leader_term = pd.Series(np.nan, index=roles.index, dtype="float64")
    for ts in roles.index:
        candidates = [
            (float(terms_df.at[ts, nid]), nid)
            for nid in node_ids
            if leader_rows.at[ts, nid] and pd.notna(terms_df.at[ts, nid])
        ]
        if candidates:
            leader_term.at[ts] = max(candidates)[0]
    y_terms = leader_term.to_numpy(dtype=float)
    plot_step_segments(ax_term, x_values, step_end, y_terms, color=LEADER, linewidth=1.6, zorder=4)
    valid = np.isfinite(y_terms)
    if valid.any():
        fill_x = list(x_values) + [step_end]
        fill_y = list(np.where(valid, y_terms, 0.0)) + [y_terms[-1] if valid[-1] else 0.0]
        ax_term.fill_between(
            fill_x,
            fill_y,
            0,
            step="post",
            where=np.asarray(fill_y) > 0,
            color=rgba(LEADER, 0.12),
            zorder=1,
        )
        top_term = int(np.nanmax(y_terms))
        ax_term.set_ylim(0, max(1, top_term) + 0.55)
    else:
        ax_term.set_ylim(0, 2)
    ax_term.yaxis.set_major_locator(MaxNLocator(integer=True, nbins=3))
    for side in ("top", "right", "left"):
        ax_term.spines[side].set_visible(False)
    ax_term.spines["bottom"].set_color(BORDER)
    ax_term.spines["bottom"].set_linewidth(0.8)
    ax_term.grid(axis="y", color=BORDER, linewidth=0.6, alpha=0.5, zorder=0)
    ax_term.set_axisbelow(True)
    ax_term.tick_params(axis="y", colors=MUTED, labelsize=7.2, length=0)
    format_time_axis(ax_term, max_ticks=6 if compact else 9)
    ax_term.set_ylabel("Leader term", color=FAINT, fontsize=7.4, labelpad=6)
    if not valid.any():
        ax_term.text(
            0.5,
            0.55,
            "No leader observed in this window",
            transform=ax_term.transAxes,
            ha="center",
            va="center",
            color=FAINT,
            fontsize=8.0,
            style="italic",
        )
    return fig


def _local_tz_name():
    from ..charts._common import local_tz

    return local_tz()


def term_history_figure(
    samples_df: pd.DataFrame,
    node_ids: list[int],
    *,
    figsize: tuple[float, float] = (7.4, 3.8),
) -> Figure:
    """Step lines of each node's currentTerm with markers on observed term changes."""

    apply_mpl_theme()
    fig = Figure(figsize=figsize, facecolor=SURFACE)
    fig.text(0.03, 0.948, "Term progression", color=TEXT, fontsize=12.5, fontweight="bold")
    if samples_df is None or samples_df.empty:
        fig.text(0.03, 0.888, "currentTerm reported by GET /status per node", color=MUTED, fontsize=8.0)
        empty_chart(fig, "No term history yet", "Term lines appear after /status samples are collected.")
        return fig
    interval = tick_interval_seconds(samples_df)
    fig.text(
        0.03,
        0.888,
        f"currentTerm per node, step-held between samples · {_window_caption(samples_df, interval)}",
        color=MUTED,
        fontsize=7.6,
    )

    node_ids = sorted(node_ids)
    ax = fig.add_axes([0.095, 0.165, 0.765, 0.615])
    style_open_axes(ax, grid_axis="y")
    ticks = _global_ticks(samples_df)
    x_local = list(to_local_naive(pd.Series(ticks)).dt.to_pydatetime())
    x_end = x_local[-1] + pd.Timedelta(seconds=interval)
    terms = _node_matrix(samples_df, node_ids, "term")
    reach = _reachable_matrix(samples_df, node_ids)
    tz = _local_tz_name()

    max_term = 1
    labels: list[tuple[float, int, str, str]] = []
    for idx, node_id in enumerate(node_ids):
        values = terms[node_id].to_numpy(dtype=float)
        valid = reach[node_id].fillna(False).to_numpy(dtype=bool) & np.isfinite(values)
        y = np.where(valid, values, np.nan)
        color = node_color(node_id)
        plot_step_segments(ax, x_local, x_end, y, color=color, linewidth=1.9, zorder=3)
        finite_vals = y[np.isfinite(y)]
        if finite_vals.size:
            max_term = max(max_term, int(np.nanmax(finite_vals)))
        # Change markers where two adjacent valid samples differ.
        for i in range(1, len(y)):
            if np.isfinite(y[i]) and np.isfinite(y[i - 1]) and y[i] != y[i - 1]:
                ax.plot(
                    [x_local[i]],
                    [y[i]],
                    marker=_node_marker(idx),
                    markersize=6.4,
                    color=color,
                    markeredgecolor=SURFACE,
                    markeredgewidth=1.1,
                    zorder=5,
                )
            elif np.isfinite(y[i]) and i == 0:
                ax.plot([x_local[i]], [y[i]], marker=_node_marker(idx), markersize=5.0, color=color, zorder=5)
        # Direct end labels (last valid value per node).
        if finite_vals.size:
            last_value = int(finite_vals[-1])
            labels.append((max(0.0, float(np.nanmax(finite_vals))), node_id, f"N{node_id} · t{last_value}", color))

    # Spread end labels vertically if they collide.
    used_y: list[float] = []
    for raw_y, node_id, text, color in sorted(labels, key=lambda item: item[0]):
        y_pos = raw_y
        for used in used_y:
            if abs(y_pos - used) < 0.28:
                y_pos = used + 0.28
        used_y.append(y_pos)
        ax.text(
            1.018,
            y_pos,
            text,
            transform=ax.get_yaxis_transform(),
            ha="left",
            va="center",
            color=color,
            fontsize=7.6,
            fontweight="bold",
            family="monospace",
            clip_on=False,
        )

    ax.set_xlim(x_local[0], x_end)
    y_top = max(2, max_term)
    ax.set_ylim(-0.35, y_top + 0.75)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_ylabel("Term", color=MUTED, fontsize=8.0)
    format_time_axis(ax, max_ticks=7)
    handles = [
        Line2D([0], [0], color=node_color(nid), linewidth=2.0, marker=_node_marker(idx), markersize=5.2, label=f"Node {nid}")
        for idx, nid in enumerate(node_ids)
    ]
    legend = ax.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.0, 1.02),
        ncol=len(node_ids),
        frameon=False,
        fontsize=7.4,
        handlelength=1.6,
        columnspacing=1.0,
        handletextpad=0.5,
    )
    for text in legend.get_texts():
        text.set_color(MUTED)
    return fig


def replication_history_figure(
    samples_df: pd.DataFrame,
    node_ids: list[int],
    *,
    figsize: tuple[float, float] = (11.6, 4.0),
) -> Figure:
    """Small multiples (one panel per node) of logLength, commitIndex, and lastApplied over time."""

    apply_mpl_theme()
    fig = Figure(figsize=figsize, facecolor=SURFACE)
    fig.text(0.022, 0.95, "Replication history", color=TEXT, fontsize=12.5, fontweight="bold")
    if samples_df is None or samples_df.empty:
        fig.text(0.022, 0.89, "Index fields reported by /status over time", color=MUTED, fontsize=8.0)
        empty_chart(fig, "No index history yet", "Lines appear after /status samples are collected.")
        return fig
    interval = tick_interval_seconds(samples_df)
    fig.text(
        0.022,
        0.888,
        f"logLength · commitIndex · lastApplied per node — state fields over time, not throughput · {_window_caption(samples_df, interval)} · gaps = unreachable",
        color=MUTED,
        fontsize=8.0,
    )

    node_ids = sorted(node_ids)
    ticks = _global_ticks(samples_df)
    x_local = list(to_local_naive(pd.Series(ticks)).dt.to_pydatetime())
    x_end = x_local[-1] + pd.Timedelta(seconds=interval)
    reach = _reachable_matrix(samples_df, node_ids)
    max_y = 1.0
    series_by_node: dict[int, dict[str, np.ndarray]] = {}
    for node_id in node_ids:
        cols: dict[str, np.ndarray] = {}
        for column in ("log_length", "commit_index", "last_applied"):
            matrix = _node_matrix(samples_df, node_ids, column)
            values = matrix[node_id].to_numpy(dtype=float)
            valid = reach[node_id].to_numpy(dtype=bool) & np.isfinite(values)
            cols[column] = np.where(valid, values, np.nan)
            finite = cols[column][np.isfinite(cols[column])]
            if finite.size:
                max_y = max(max_y, float(np.nanmax(finite)))
        series_by_node[node_id] = cols
    y_max = max_y + max(1.0, max_y * 0.08)

    handles = [
        Line2D([0], [0], color=UNCOMMITTED, linewidth=1.7, linestyle=(0, (4, 2.2)), label="logLength (stored)"),
        Line2D([0], [0], color=COMMITTED, linewidth=1.8, label="commitIndex (committed)"),
        Line2D([0], [0], color=APPLIED, linewidth=1.8, label="lastApplied (applied)"),
    ]
    legend = fig.legend(
        handles=handles,
        loc="upper right",
        bbox_to_anchor=(0.982, 0.962),
        ncol=3,
        frameon=False,
        fontsize=7.5,
        handlelength=1.8,
        columnspacing=1.1,
        handletextpad=0.5,
    )
    for text in legend.get_texts():
        text.set_color(MUTED)

    left, right, bottom, top = 0.055, 0.985, 0.13, 0.70
    count = len(node_ids)
    gap = 0.032
    width = (right - left - gap * (count - 1)) / max(1, count)
    axes = []
    for idx, node_id in enumerate(node_ids):
        ax_left = left + idx * (width + gap)
        ax = fig.add_axes([ax_left, bottom, width, top - bottom])
        axes.append(ax)
        style_open_axes(ax, grid_axis="y")
        cols = series_by_node[node_id]
        for column, color, linestyle, linewidth in (
            ("log_length", UNCOMMITTED, (0, (4, 2.2)), 1.6),
            ("commit_index", COMMITTED, "-", 1.7),
            ("last_applied", APPLIED, "-", 1.7),
        ):
            y = cols[column]
            plot_step_segments(
                ax, x_local, x_end, y, color=color, linewidth=linewidth, linestyle=linestyle, zorder=3
            )
        ax.set_xlim(x_local[0], x_end)
        ax.set_ylim(-0.4, y_max)
        ax.yaxis.set_major_locator(MaxNLocator(integer=True, nbins=4))
        format_time_axis(ax, max_ticks=4)
        ax.set_title(f"Node {node_id}", loc="left", color=TEXT, fontsize=9.2, fontweight="bold", pad=9, family="monospace")
        if idx == 0:
            ax.set_ylabel("Log index", color=MUTED, fontsize=7.8)
        finite_all = np.concatenate([c[np.isfinite(c)] for c in cols.values()]) if cols else np.array([])
        if finite_all.size:
            # Direct labels for the final values at the right edge.
            last_log = cols["log_length"][np.isfinite(cols["log_length"])]
            last_commit = cols["commit_index"][np.isfinite(cols["commit_index"])]
            last_applied = cols["last_applied"][np.isfinite(cols["last_applied"])]
            label_bits = []
            if last_log.size:
                label_bits.append(f"L{int(last_log[-1])}")
            if last_commit.size:
                label_bits.append(f"C{int(last_commit[-1])}")
            if last_applied.size:
                label_bits.append(f"A{int(last_applied[-1])}")
            ax.text(
                0.985,
                0.94,
                " · ".join(label_bits),
                transform=ax.transAxes,
                ha="right",
                va="top",
                color=MUTED,
                fontsize=6.9,
                family="monospace",
                bbox={"boxstyle": "round,pad=0.28", "facecolor": rgba(SURFACE, 0.82), "edgecolor": "none"},
            )
        else:
            ax.text(0.5, 0.5, "no data in window", transform=ax.transAxes, ha="center", va="center", color=FAINT, fontsize=8.0, style="italic")
    return fig


__all__ = [
    "leadership_timeline_figure",
    "replication_history_figure",
    "term_history_figure",
]
