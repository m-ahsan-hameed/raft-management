"""Shared helpers for Matplotlib chart modules."""

from __future__ import annotations

from datetime import datetime, tzinfo

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

from ..theme import (
    BORDER,
    FAINT,
    MUTED,
    SURFACE,
    apply_mpl_theme,
    rgba,
)


def local_tz() -> tzinfo:
    return datetime.now().astimezone().tzinfo or datetime.now().astimezone().tzinfo  # type: ignore[return-value]


def to_local_naive(series: pd.Series) -> pd.Series:
    values = pd.to_datetime(series, utc=True)
    return values.dt.tz_convert(local_tz()).dt.tz_localize(None)


def tick_interval_seconds(samples_df: pd.DataFrame, default: float = 1.0) -> float:
    """Median spacing between distinct polling ticks (seconds)."""

    if samples_df is None or samples_df.empty:
        return default
    ticks = pd.Series(pd.to_datetime(samples_df["sampled_at"], utc=True).unique()).sort_values()
    if len(ticks) < 2:
        return default
    diffs = ticks.diff().dropna().dt.total_seconds()
    if diffs.empty:
        return default
    median = float(diffs.median())
    if median <= 0:
        return default
    return max(0.25, min(30.0, median))


def format_time_axis(ax, *, max_ticks: int = 7) -> None:
    """HH:MM(:SS) tick labels in local time; no ConciseDate offset text."""

    locator = mdates.AutoDateLocator(minticks=3, maxticks=max_ticks)
    ax.xaxis.set_major_locator(locator)
    left, right = ax.get_xlim()
    span_seconds = abs(right - left) * 86400.0
    fmt = "%H:%M:%S" if span_seconds < 150 else "%H:%M"
    ax.xaxis.set_major_formatter(mdates.DateFormatter(fmt))
    try:
        ax.xaxis.get_offset_text().set_visible(False)
    except Exception:  # noqa: BLE001 - offset text may not exist yet
        pass
    ax.tick_params(axis="x", colors=MUTED, labelsize=7.8, pad=6)


def plot_step_segments(
    ax,
    x_values,
    x_end,
    y_values,
    *,
    color: str,
    linewidth: float = 1.8,
    linestyle: object = "-",
    zorder: int = 3,
    alpha: float = 1.0,
) -> None:
    """Step-plot ``y_values`` over ``x_values``, breaking the line at non-finite gaps.

    Values are step-held ("post") until the next sample. Non-finite samples are
    never bridged or coerced to zero.
    """

    import numpy as np

    x = list(x_values)
    y = np.asarray(y_values, dtype=float)
    n = len(y)
    if n == 0:
        return
    index = 0
    while index < n:
        if not np.isfinite(y[index]):
            index += 1
            continue
        start = index
        while index + 1 < n and np.isfinite(y[index + 1]):
            index += 1
        end = index
        seg_x = x[start : end + 1]
        seg_y = y[start : end + 1]
        if end + 1 < n:
            seg_x = seg_x + [x[end + 1]]
        else:
            seg_x = seg_x + [x_end]
        seg_y = list(seg_y) + [seg_y[-1]]
        ax.step(
            seg_x,
            seg_y,
            where="post",
            color=color,
            linewidth=linewidth,
            linestyle=linestyle,
            zorder=zorder,
            alpha=alpha,
            solid_capstyle="round",
        )
        index += 1


def empty_chart(fig, message: str, sub: str | None = None) -> None:
    fig.text(0.5, 0.47, message, ha="center", va="center", color=MUTED, fontsize=10.5, fontweight="bold")
    if sub:
        fig.text(0.5, 0.37, sub, ha="center", va="center", color=FAINT, fontsize=8.4)


def style_open_axes(ax, *, grid_axis: str = "y") -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BORDER)
    ax.spines["bottom"].set_linewidth(0.8)
    if grid_axis:
        ax.grid(axis=grid_axis, color=BORDER, linewidth=0.7, alpha=0.6, zorder=0)
    ax.set_axisbelow(True)


def blend(hex_color: str, base: str, share: float) -> tuple[float, float, float, float]:
    return rgba(hex_color, share)


__all__ = [
    "apply_mpl_theme",
    "blend",
    "empty_chart",
    "format_time_axis",
    "local_tz",
    "plot_step_segments",
    "plt",
    "style_open_axes",
    "tick_interval_seconds",
    "to_local_naive",
]
