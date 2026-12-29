"""Persisted log visualisations: log map (term × op cells) and log composition."""

from __future__ import annotations

from matplotlib.figure import Figure
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import MaxNLocator

from ..persistence import DiskNodeState, format_bytes
from ..theme import (
    BORDER,
    FAINT,
    HEALTHY,
    MUTED,
    OFFLINE,
    OP_COLORS,
    SURFACE,
    TEXT,
    apply_mpl_theme,
    mix_hex,
    rgba,
    term_color,
)
from ._common import empty_chart, plt, style_open_axes

_OP_GLYPHS = {"noop": "N", "set": "S", "delete": "D", "?": "?"}
_OP_LABELS = {"noop": "noop", "set": "set", "delete": "delete"}


def _disk_color(term: int) -> str:
    return mix_hex(term_color(term), "#0E192C", 0.30)


def _disk_edge(term: int) -> str:
    return mix_hex(term_color(term), "#0E192C", 0.82)


def _disk_text(term: int) -> str:
    return mix_hex(term_color(term), "#F4F8FF", 0.30)


def log_map_figure(
    snapshots: dict[int, DiskNodeState],
    node_ids: list[int],
    *,
    window: int = 40,
    figsize: tuple[float, float] = (12.0, 3.9),
) -> Figure:
    """Rows = nodes, columns = log indices (last ``window`` entries), colour = term, glyph = op."""

    apply_mpl_theme()
    fig = Figure(figsize=figsize, facecolor=SURFACE)
    node_ids = sorted(node_ids)
    window = max(1, int(window))
    fig.text(0.022, 0.952, "Persisted log map", color=TEXT, fontsize=12.5, fontweight="bold")

    valid_snaps = {nid: snapshots[nid] for nid in node_ids if nid in snapshots and snapshots[nid].valid}
    if not valid_snaps:
        fig.text(
            0.022,
            0.89,
            "Each cell is one entry from raft-state.json · color = term · glyph = command",
            color=MUTED,
            fontsize=8.0,
        )
        empty_chart(
            fig,
            "No readable snapshots",
            "raft-state.json was not found, could not be read, or failed validation for every node.",
        )
        return fig

    max_len = max(snap.log_length for snap in valid_snaps.values())
    start = max(1, max_len - window + 1)
    end = max_len
    indices = list(range(start, end + 1))
    n_cols = len(indices)
    n_rows = len(node_ids)
    terms_in_window: list[int] = []
    for snap in valid_snaps.values():
        for entry in snap.log[start : end + 1]:
            term = entry.get("term")
            if isinstance(term, int) and term > 0 and term not in terms_in_window:
                terms_in_window.append(term)
    terms_in_window.sort()
    shown_from = start
    fig.text(
        0.022,
        0.892,
        f"Each cell is one persisted entry (color = term, glyph = command) · read-only fixture of raft-state.json · "
        f"showing indices {shown_from}–{end} of {max_len} · sentinel 0 not drawn",
        color=MUTED,
        fontsize=8.0,
    )

    # Leave room at the top for legend and at the left for two-line lane labels.
    ax = fig.add_axes([0.118, 0.20, 0.862, 0.585])
    ax.set_facecolor(SURFACE)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xlim(-0.5, n_cols - 0.5)
    ax.set_ylim(n_rows - 0.5, -0.72)

    cell_h = 0.70

    for row_idx, node_id in enumerate(node_ids):
        snap = snapshots.get(node_id)
        y = float(row_idx)
        if snap is None or not snap.valid:
            rect = Rectangle(
                (-0.46, y - cell_h / 2),
                n_cols - 0.08,
                cell_h,
                facecolor=rgba(OFFLINE, 0.10),
                edgecolor=rgba(OFFLINE, 0.45),
                linewidth=0.9,
                hatch="////",
                zorder=2,
            )
            ax.add_patch(rect)
            if snap is None or not snap.exists:
                message = "no snapshot file"
            elif snap.error:
                short = snap.error.replace("corrupt Raft state: ", "")
                if len(short) > 68:
                    short = short[:67] + "…"
                message = f"invalid persisted state — {short}"
            else:
                message = "snapshot unreadable"
            ax.text(
                (n_cols - 1) / 2,
                y,
                message,
                ha="center",
                va="center",
                color="#D6B7B7" if snap is not None and snap.exists else MUTED,
                fontsize=8.0,
                family="monospace",
                zorder=5,
            )
            continue

        for col_idx, log_index in enumerate(indices):
            if log_index > snap.log_length:
                rect = Rectangle(
                    (col_idx - 0.46, y - cell_h / 2),
                    0.92,
                    cell_h,
                    facecolor=rgba(OFFLINE, 0.10),
                    edgecolor=rgba(OFFLINE, 0.5),
                    linewidth=0.8,
                    hatch="////",
                    zorder=2,
                )
                ax.add_patch(rect)
                continue
            entry = snap.log[log_index]
            term = int(entry.get("term") or 0)
            command = entry.get("command") or {}
            op = command.get("op", "?")
            glyph = _OP_GLYPHS.get(op, "?")
            rect = Rectangle(
                (col_idx - 0.46, y - cell_h / 2),
                0.92,
                cell_h,
                facecolor=_disk_color(term),
                edgecolor=_disk_edge(term),
                linewidth=1.0,
                zorder=3,
            )
            ax.add_patch(rect)
            ax.text(
                col_idx,
                y + 0.02,
                glyph,
                ha="center",
                va="center",
                color=_disk_text(term),
                fontsize=8.0,
                fontweight="bold",
                family="monospace",
                zorder=4,
            )

    # Sentinel boundary marker at the left edge when the window starts at index 1.
    if start == 1:
        ax.plot([-0.5, -0.5], [-0.52, n_rows - 0.40], color=rgba(MUTED, 0.55), linewidth=1.4, zorder=1, clip_on=False)
        ax.text(-0.5, -0.56, "0", ha="center", va="bottom", color=FAINT, fontsize=6.8, family="monospace", clip_on=False)

    ax.set_yticks(range(n_rows))
    y_labels = []
    for node_id in node_ids:
        snap = snapshots.get(node_id)
        if snap is not None and snap.valid:
            y_labels.append(f"NODE {node_id}\n{snap.log_length} entries")
        elif snap is not None and snap.exists:
            y_labels.append(f"NODE {node_id}\ninvalid file")
        else:
            y_labels.append(f"NODE {node_id}\nno file")
    ax.set_yticklabels(y_labels, color=TEXT, fontsize=7.6, fontweight="bold", family="monospace", linespacing=1.35)
    ax.tick_params(axis="y", length=0, pad=8)

    if n_cols <= 44:
        tick_step = 1
    elif n_cols <= 90:
        tick_step = 2
    else:
        tick_step = 5
    shown_positions = [i for i in range(n_cols) if indices[i] == 1 or indices[i] % tick_step == 0]
    if not shown_positions or shown_positions[0] != 0:
        if n_cols <= 44:
            shown_positions = [0] + shown_positions
    ax.set_xticks(shown_positions)
    ax.set_xticklabels([str(indices[i]) for i in shown_positions], color=MUTED, fontsize=6.7, family="monospace")
    ax.tick_params(axis="x", length=0, pad=4)
    ax.set_xlabel("Log index", color=FAINT, fontsize=7.6, labelpad=2)

    # Legend: disk terms in window.
    handles = [
        Patch(facecolor=_disk_color(term), edgecolor=_disk_edge(term), label=f"Term {term}")
        for term in terms_in_window
    ]
    if handles:
        legend = fig.legend(
            handles=handles,
            loc="upper right",
            bbox_to_anchor=(0.975, 0.958),
            ncol=len(handles),
            frameon=False,
            fontsize=7.4,
            handlelength=1.2,
            columnspacing=0.9,
            handletextpad=0.45,
        )
        for text in legend.get_texts():
            text.set_color(MUTED)
    fig.text(
        0.105,
        0.025,
        "Glyphs:  N = noop   S = set   D = delete   ▨ = entry missing on this node   ·   sentinel log[0] = {term: 0, command: null} is not drawn as a cell",
        color=FAINT,
        fontsize=7.0,
        family="monospace",
    )
    return fig


def log_composition_figure(
    snapshots: dict[int, DiskNodeState],
    node_ids: list[int],
    *,
    figsize: tuple[float, float] = (7.4, 3.5),
) -> Figure:
    """Stacked horizontal bars of persisted op counts per node, annotated with file size."""

    apply_mpl_theme()
    fig = Figure(figsize=figsize, facecolor=SURFACE)
    node_ids = sorted(node_ids)
    fig.text(0.03, 0.948, "Log composition & file size", color=TEXT, fontsize=12.5, fontweight="bold")

    valid = [nid for nid in node_ids if nid in snapshots and snapshots[nid].valid]
    if not valid:
        fig.text(
            0.03,
            0.888,
            "Entry counts by command op and raft-state.json size · no compaction or snapshots in the backend",
            color=MUTED,
            fontsize=8.0,
        )
        empty_chart(fig, "No readable snapshots", "Composition appears when at least one raft-state.json is valid.")
        return fig
    fig.text(
        0.03,
        0.888,
        "Entries by op + full raft-state.json size · the log is rewritten in full on every save (no compaction)",
        color=MUTED,
        fontsize=7.8,
    )

    ax = fig.add_axes([0.125, 0.20, 0.655, 0.565])
    style_open_axes(ax, grid_axis="x")
    max_total = 1
    for nid in valid:
        counts = snapshots[nid].op_counts
        max_total = max(max_total, sum(counts.values()))
    x_limit = max_total * 1.85 + 1.0

    n_rows = len(node_ids)
    for row_idx, node_id in enumerate(node_ids):
        y = float(n_rows - 1 - row_idx)
        snap = snapshots.get(node_id)
        if snap is None or not snap.valid:
            ax.text(0.25, y, "no valid snapshot", va="center", ha="left", color=OFFLINE, fontsize=7.8, style="italic")
            continue
        counts = snap.op_counts
        left = 0
        for op in ("noop", "set", "delete"):
            count = int(counts[op])
            if count <= 0:
                continue
            color = OP_COLORS[op]
            ax.barh(
                y,
                count,
                left=left,
                height=0.52,
                color=rgba(color, 0.78),
                edgecolor=color,
                linewidth=0.9,
                zorder=3,
            )
            if count >= max(1, max_total * 0.055):
                ax.text(
                    left + count / 2,
                    y,
                    str(count),
                    ha="center",
                    va="center",
                    color="#081120",
                    fontsize=7.4,
                    fontweight="bold",
                    family="monospace",
                    zorder=5,
                )
            left += count
        size_text = format_bytes(snap.size_bytes)
        ax.text(
            left + max_total * 0.045 + 0.15,
            y,
            f"{left} entries · {size_text}",
            ha="left",
            va="center",
            color=TEXT,
            fontsize=7.6,
            family="monospace",
            zorder=5,
        )

    ax.set_xlim(0, x_limit)
    ax.set_ylim(-0.6, n_rows - 0.4)
    ax.set_yticks(range(n_rows))
    ax.set_yticklabels(
        [f"NODE {nid}" if nid in valid else f"NODE {nid}\n(no data)" for nid in reversed(node_ids)],
        color=TEXT,
        fontsize=8.0,
        fontweight="bold",
        family="monospace",
    )
    ax.tick_params(axis="y", length=0, pad=8)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=6))
    ax.tick_params(axis="x", labelsize=7.4)
    ax.set_xlabel("Persisted entries (sentinel excluded)", color=FAINT, fontsize=7.6, labelpad=3)

    handles = [
        Patch(facecolor=rgba(OP_COLORS["noop"], 0.78), edgecolor=OP_COLORS["noop"], label="noop"),
        Patch(facecolor=rgba(OP_COLORS["set"], 0.78), edgecolor=OP_COLORS["set"], label="set"),
        Patch(facecolor=rgba(OP_COLORS["delete"], 0.78), edgecolor=OP_COLORS["delete"], label="delete"),
    ]
    legend = ax.legend(
        handles=handles,
        loc="center right",
        bbox_to_anchor=(1.0, 0.5),
        ncol=1,
        frameon=False,
        fontsize=7.6,
        handlelength=1.2,
        labelspacing=0.75,
        handletextpad=0.5,
    )
    for text in legend.get_texts():
        text.set_color(MUTED)
    return fig


__all__ = ["log_composition_figure", "log_map_figure"]
