"""Topology & consistency diagram drawn with Matplotlib patches."""

from __future__ import annotations

import math

from matplotlib.figure import Figure
from matplotlib.patches import Circle

from ..models import NodeStatus, Verdict
from ..theme import (
    BG,
    BORDER,
    CANDIDATE,
    FAINT,
    FOLLOWER,
    HEALTHY,
    LEADER,
    MUTED,
    OFFLINE,
    RAISED,
    ROLE_COLORS,
    SURFACE,
    TEXT,
    WARNING,
    apply_mpl_theme,
    mix_hex,
    rgba,
)
from ._common import plt


def _layout(node_ids: list[int]) -> dict[int, tuple[float, float]]:
    if len(node_ids) == 3:
        return {
            node_ids[0]: (2.05, 1.84),
            node_ids[1]: (7.95, 1.84),
            node_ids[2]: (5.0, 3.24),
        }
    count = max(1, len(node_ids))
    if count == 1:
        return {node_ids[0]: (5.0, 2.55)}
    positions: dict[int, tuple[float, float]] = {}
    radius = 1.55
    for index, node_id in enumerate(node_ids):
        angle = math.radians(90 + 360 * index / count)
        positions[node_id] = (5.0 + radius * math.cos(angle), 2.55 + radius * math.sin(angle))
    return positions


def _label_y(node_position: tuple[float, float]) -> tuple[float, bool]:
    x, y = node_position
    if y > 2.55:
        return y + 0.86, True
    return y - 0.84, False


def topology_figure(
    latest: dict[int, NodeStatus],
    verdict: Verdict,
    node_ids: list[int],
    *,
    figsize: tuple[float, float] = (7.6, 4.7),
) -> Figure:
    """Fixed three-node layout with inferred consistency links from the latest /status sample."""

    apply_mpl_theme()
    fig = Figure(figsize=figsize, facecolor=SURFACE)
    ax = fig.add_axes([0.015, 0.025, 0.97, 0.79])
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 5.15)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")

    fig.text(0.035, 0.945, "Cluster topology", color=TEXT, fontsize=12.5, fontweight="bold")
    fig.text(
        0.035,
        0.893,
        "Inferred from /status · links show same-term leader agreement, not observed RPC traffic",
        color=MUTED,
        fontsize=8.0,
    )
    fig.text(
        0.965,
        0.943,
        f"{verdict.reachable_count} / {verdict.total_nodes} reachable  ·  majority {verdict.majority}",
        color=FAINT,
        fontsize=7.4,
        family="monospace",
        ha="right",
    )

    positions = _layout(node_ids)
    leader_id = verdict.leader_id
    leader_status = latest.get(leader_id) if leader_id is not None else None
    if leader_status is not None and not leader_status.reachable:
        leader_status = None
    stale_ids = set(verdict.stale_leader_ids)

    # ---- Links from the active leader to every other node ----
    if leader_status is not None and leader_id in positions:
        lx, ly = positions[leader_id]
        for node_id in node_ids:
            if node_id == leader_id or node_id not in positions:
                continue
            tx, ty = positions[node_id]
            target = latest.get(node_id)
            if target is None or not target.reachable:
                color, style, linewidth = rgba(OFFLINE, 0.7), (0, (1.5, 3.2)), 1.3
                label = "no response"
                text_color = FAINT
            elif target.term == leader_status.term and target.leader_id == leader_id:
                color, style, linewidth = rgba(HEALTHY, 0.88), "-", 2.2
                label = f"term {leader_status.term} · confirms leader"
                text_color = HEALTHY
            else:
                color, style, linewidth = rgba(WARNING, 0.85), (0, (5, 3)), 1.6
                if node_id in stale_ids:
                    label = f"stale leader view · term {target.term}"
                elif target.role == "candidate":
                    label = f"campaigning · term {target.term}"
                elif target.term != leader_status.term:
                    label = f"term {target.term} · view differs"
                elif target.leader_id is None:
                    label = "no leader hint"
                else:
                    label = "view differs"
                text_color = WARNING
            ax.plot([lx, tx], [ly, ty], color=color, linestyle=style, linewidth=linewidth, zorder=1, solid_capstyle="round")
            if target is not None and target.reachable:
                # Nudge labels toward the leader on diagonal links so they clear the outer node.
                if abs(ty - ly) > 0.2:
                    share = 0.42
                else:
                    share = 0.5
                mx = lx + (tx - lx) * share
                my = ly + (ty - ly) * share
                ax.text(
                    mx,
                    my + 0.16,
                    label,
                    ha="center",
                    va="bottom",
                    color=text_color,
                    fontsize=7.0,
                    zorder=6,
                    bbox={"boxstyle": "round,pad=0.26", "facecolor": SURFACE, "edgecolor": "none", "alpha": 0.9},
                )
    else:
        ax.text(
            5.0,
            2.42,
            "No leader to compare views",
            ha="center",
            va="center",
            color=FAINT,
            fontsize=8.0,
            style="italic",
            zorder=2,
        )

    # ---- Nodes ----
    for node_id in node_ids:
        x, y = positions.get(node_id, (5.0, 2.55))
        status = latest.get(node_id)
        reachable = status is not None and status.reachable and status.role in ROLE_COLORS
        if reachable:
            assert status is not None
            role = status.role or "follower"
            role_color = ROLE_COLORS[role]
            is_active_leader = node_id == leader_id and role == "leader"
            is_stale_leader = node_id in stale_ids
            face = mix_hex(role_color, SURFACE, 0.20)
            edge = role_color
            base = Circle((x, y), 0.52, facecolor=face, edgecolor=edge, linewidth=2.0, zorder=4)
            if is_stale_leader:
                base.set_linestyle((0, (4, 2)))
            ax.add_patch(base)
            if is_active_leader:
                ax.add_patch(Circle((x, y), 0.70, facecolor="none", edgecolor=rgba(LEADER, 0.95), linewidth=1.7, zorder=5))
                ax.add_patch(Circle((x, y), 0.86, facecolor="none", edgecolor=rgba(LEADER, 0.28), linewidth=1.1, zorder=3))
            elif role == "candidate":
                ax.add_patch(Circle((x, y), 0.66, facecolor="none", edgecolor=rgba(CANDIDATE, 0.32), linewidth=1.0, linestyle=(0, (2, 2)), zorder=5))
            ax.text(
                x,
                y,
                str(node_id),
                ha="center",
                va="center",
                color=TEXT,
                fontsize=15.5,
                fontweight="bold",
                family="monospace",
                zorder=6,
            )
            if is_active_leader:
                role_label, role_color_text = "LEADER", LEADER
            elif is_stale_leader:
                role_label, role_color_text = "LEADER · STALE VIEW", LEADER
            elif role == "candidate":
                role_label, role_color_text = "CANDIDATE", CANDIDATE
            else:
                role_label, role_color_text = "FOLLOWER", FOLLOWER
            detail = f"term {status.term} · log {status.log_length} · commit {status.commit_index}"
            if is_active_leader:
                detail += " · ready" if status.ready else " · not ready"
        else:
            ax.add_patch(Circle((x, y), 0.52, facecolor="#0F1728", edgecolor=rgba(OFFLINE, 0.85), linewidth=1.5, linestyle=(0, (4, 3)), zorder=4))
            ax.add_patch(Circle((x, y), 0.52, facecolor="none", edgecolor=rgba(OFFLINE, 0.35), linewidth=0.0, hatch="////", zorder=4))
            ax.text(x, y, str(node_id), ha="center", va="center", color=MUTED, fontsize=15.5, fontweight="bold", family="monospace", zorder=6)
            role_label, role_color_text = "UNREACHABLE", OFFLINE
            detail = "no /status response"

        label_y, above = _label_y((x, y))
        if above:
            ax.text(x, label_y, role_label, ha="center", va="bottom", color=role_color_text, fontsize=7.6, fontweight="bold", family="monospace", zorder=7)
            ax.text(x, label_y - 0.23, detail, ha="center", va="bottom", color=MUTED, fontsize=7.2, zorder=7)
        else:
            ax.text(x, label_y, role_label, ha="center", va="top", color=role_color_text, fontsize=7.6, fontweight="bold", family="monospace", zorder=7)
            ax.text(x, label_y - 0.23, detail, ha="center", va="top", color=MUTED, fontsize=7.2, zorder=7)

    return fig
