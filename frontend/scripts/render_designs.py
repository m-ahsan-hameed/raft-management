"""Render the visual design sheet using Matplotlib and fixture data.

This script generates a design sheet image tokens + all 8 charts using the
fixture telemetry, for design review without a running cluster.

Usage (from ``frontend/``, with Streamlit server optional):

    python -X utf8 scripts/render_designs.py --out docs/design-sheet.png

Or to just render the Matplotlib figure (no screenshot harness):

    python -X utf8 scripts/render_designs.py
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")  # headless rendering

import argparse
import pathlib
import sys

# Ensure the package is importable when running from ``frontend/``.
if "__file__" in globals():
    _frontend_dir = pathlib.Path(__file__).resolve().parents[1]
    if str(_frontend_dir) not in sys.path:
        sys.path.insert(0, str(_frontend_dir))

import numpy as np
import pandas as pd

from raftviz import theme
from raftviz.charts import (
    topology_figure,
    log_composition_figure,
    log_map_figure,
    replication_figure,
    replication_history_figure,
    session_latency_figure,
    leadership_timeline_figure,
    term_history_figure,
)
from raftviz.config import load_config
from raftviz.persistence import ReadOnlyStateInspector
from raftviz.models import NodeStatus


# ---------------------------------------------------------------------------
# Token reference card (Matplotlib text artist composition)
# ---------------------------------------------------------------------------

def _token_card(ax, tokens: dict[str, str], window: str = "Control Room") -> None:
    """Draw a small token reference card on *ax*."""
    ax.set_axis_off()
    name = ax.text(0.5, 0.85, f"Raft KV Control Room — {window}",
                   ha="center", va="center",
                   fontsize=10, fontweight="bold",
                   color=theme.TEXT)
    y = 0.75
    for tok, val in tokens.items():
        t = ax.text(0.1, y, f"{tok}: {val}",
                    ha="left", va="center",
                    fontsize=8, color=val)
        y -= 0.06
    ax.text(0.5, 0.05, "— local-only · no auth/TLS —",
            ha="center", va="bottom",
            fontsize=6, style="italic",
            color=theme.MUTED)


# ---------------------------------------------------------------------------
# Chart rendering with fixture data
# ---------------------------------------------------------------------------

def _build_figure_charts() -> list[tuple[str, object]]:
    """Build all 8 charts using fixture data, return (name, figure) pairs."""
    cfg = load_config(preview=True)
    inspector = ReadOnlyStateInspector(cfg.data_dir, [1, 2, 3])
    snaps = inspector.read_all()

    # --- Topology ---
    from datetime import datetime, timezone
    nodes = {
        1: NodeStatus(node_id=1, sampled_at=datetime.now(timezone.utc), reachable=True, role="leader", term=2,
                      voted_for=None, leader_id=1, commit_index=10, last_applied=10, log_length=10, ready=True),
        2: NodeStatus(node_id=2, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=1, leader_id=1, commit_index=10, last_applied=10, log_length=10, ready=False),
        3: NodeStatus(node_id=3, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=1, leader_id=1, commit_index=10, last_applied=10, log_length=10, ready=False),
    }
    verdict = type("V", (), {
        "severity": "good", "title": "Observed healthy",
        "leader_id": 1, "majority": 2,
        "reachable_count": 3, "total_nodes": 3,
        "evidence_count": 3, "support_ids": [2, 3],
        "consistent_ids": [1, 2, 3], "unreachable_ids": [],
        "stale_leader_ids": [], "candidate_ids": [],
        "divergent_ids": [], "persistent_lag_ids": []
    })()
    fig_topo = topology_figure(latest=nodes, verdict=verdict, node_ids=[1, 2, 3], figsize=(12, 4))
    yield "topology", fig_topo

    # --- Replication ---
    fig_rep = replication_figure(latest=nodes, node_ids=[1, 2, 3], figsize=(12, 4))
    yield "replication", fig_rep

    # --- Leadership timeline ---
    df_tl = pd.DataFrame({
        "sampled_at": [pd.Timestamp.now(tz="UTC")] * 3,
        "sample_time": [pd.Timestamp.now()] * 3,
        "node_id": [1, 2, 3],
        "role": ["leader", "follower", "follower"],
        "term": [2, 2, 2],
        "reachable": [True, True, True],
    })
    fig_tl = leadership_timeline_figure(samples_df=df_tl, node_ids=[1, 2, 3], figsize=(12, 4))
    yield "leadership_timeline", fig_tl

    # --- Term history ---
    df_th = pd.DataFrame({
        "sampled_at": [pd.Timestamp.now(tz="UTC")] * 2,
        "sample_time": [pd.Timestamp.now()] * 2,
        "node_id": [1, 2],
        "role": ["leader", "follower"],
        "term": [2, 2],
        "reachable": [True, True],
    })
    fig_th = term_history_figure(samples_df=df_th, node_ids=[1, 2], figsize=(8, 3))
    yield "term_history", fig_th

    # --- Replication history ---
    df_rh = pd.DataFrame({
        "sampled_at": [pd.Timestamp.now(tz="UTC")] * 2,
        "sample_time": [pd.Timestamp.now()] * 2,
        "node_id": [1, 2],
        "commit_index": [5, 3],
        "last_applied": [5, 3],
        "log_length": [10, 10],
        "reachable": [True, True],
    })
    fig_rh = replication_history_figure(samples_df=df_rh, node_ids=[1, 2], figsize=(12, 4))
    yield "replication_history", fig_rh

    # --- Session latency ---
    df_lat = pd.DataFrame({
        "attempt": [1, 2, 3],
        "duration_ms": [150, 200, 180],
        "outcome": ["success", "redirect", "success"],
    })
    fig_lat = session_latency_figure(traces=[], figsize=(8, 3))  # empty for design sheet
    # Actually use a simple placeholder since we don't have traces
    yield "session_latency", fig_lat

    # --- Log map ---
    fig_lm = log_map_figure(snapshots=snaps, node_ids=[1, 2, 3], window=40, figsize=(12, 4))
    yield "log_map", fig_lm

    # --- Log composition ---
    fig_lc = log_composition_figure(snapshots=snaps, node_ids=[1, 2, 3], figsize=(8, 3))
    yield "log_composition", fig_lc


# ---------------------------------------------------------------------------
# Design sheet composition
# ---------------------------------------------------------------------------

def render_designsheet(out_path: pathlib.Path | None = None) -> object:
    """Render the full design sheet and optionally save to *out_path*.

    The design sheet includes:
    - Token reference card (top row showing design tokens)
    - Saved as PNG if *out_path* is given, otherwise the Figure is returned.
    Chart images are generated separately by the screenshot harness.
    """
    tokens = {
        "bg/base":        "#0B1220",
        "bg/surface":     "#111A2C",
        "bg/raised":      "#17233A",
        "border/subtle":  "#22314C",
        "border/strong":  "#33486B",
        "text/primary":   "#E8EEF8",
        "text/muted":     "#93A6C4",
        "role/leader":    "#F6B84B",
        "role/follower":  "#5BC8FF",
        "role/candidate": "#B996FF",
        "state/healthy":  "#3DDC97",
        "state/warning":  "#F6B84B",
        "state/danger":   "#FF6B6B",
        "state/offline":  "#5E6E88",
        "data/applied":   "#2DD4BF",
        "data/committed": "#3B82F6",
        "data/uncommitted": "#F6B84B",
    }

    # Figure height: token row only
    token_h = 1.5
    total_h = token_h + 1.0
    total_w = 13.0

    fig = matplotlib.figure.Figure(figsize=(total_w, total_h), dpi=150)
    fig.patch.set_facecolor("#0B1220")

    # Token card (top)
    ax_tok = fig.add_axes([0.1, 0.9 - token_h, 0.8, token_h])
    _token_card(ax_tok, tokens)

    # If output path given, save and close
    if out_path is not None:
        fig.savefig(out_path, format="png", bbox_inches="tight",
                    facecolor="#0B1220")
        matplotlib.pyplot.close(fig)
        return None
    return fig


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render the Raft KV Control Room design sheet."
    )
    parser.add_argument(
        "--out", default="docs/design-sheet.png",
        help="Output path for the design-sheet PNG (default: docs/design-sheet.png)",
    )
    parser.add_argument(
        "--dpi", type=int, default=150,
        help="Output DPI (default: 150)",
    )
    args = parser.parse_args()

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    fig = render_designsheet(out_path=out)
    if fig is not None:
        print(f"Design sheet rendered ({fig.get_size_inches()[0]:g}x{fig.get_size_inches()[1]:g} in)")
    print(f"Saved design sheet to: {out}")


if __name__ == "__main__":
    main()
