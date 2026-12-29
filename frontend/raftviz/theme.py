"""Visual design tokens, Streamlit CSS, and the Matplotlib theme."""

from __future__ import annotations

import io
from typing import Any

import matplotlib
import streamlit as st

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# ---------- Design tokens ----------

BG = "#0B1220"
BG_DEEP = "#080E19"
SURFACE = "#111A2C"
RAISED = "#17233A"
TRACK = "#1A2940"
BORDER = "#22314C"
BORDER_STRONG = "#33486B"
TEXT = "#E8EEF8"
MUTED = "#93A6C4"
FAINT = "#6B7E9C"

LEADER = "#F6B84B"
FOLLOWER = "#5BC8FF"
CANDIDATE = "#B996FF"
HEALTHY = "#3DDC97"
WARNING = "#F6B84B"
DANGER = "#FF6B6B"
OFFLINE = "#5E6E88"
INFO = "#7CB7FF"
APPLIED = "#2DD4BF"
COMMITTED = "#4C9AFF"
UNCOMMITTED = "#F6B84B"
MISSING = "#1B2942"

ROLE_COLORS = {"leader": LEADER, "follower": FOLLOWER, "candidate": CANDIDATE}
NODE_COLORS = ["#63D2FF", "#F7B955", "#C4A1FF", "#7EE0C3", "#FF9DB1", "#93C5FD"]
OP_COLORS = {"set": HEALTHY, "delete": DANGER, "noop": "#7C8CA6"}
TERM_PALETTE = [
    "#5BC8FF",
    "#F6B84B",
    "#B996FF",
    "#3DDC97",
    "#FF8FA3",
    "#7DD3FC",
    "#FDBA74",
    "#86EFAC",
    "#C4B5FD",
    "#67E8F9",
]
OUTCOME_COLORS = {
    "success": HEALTHY,
    "redirect": LEADER,
    "not_leader": LEADER,
    "unavailable": DANGER,
    "timeout": "#FF9F6B",
    "network_error": OFFLINE,
    "client_error": CANDIDATE,
    "server_error": DANGER,
    "http_error": "#FF9F6B",
    "unknown": OFFLINE,
}
SEVERITY_COLORS = {
    "good": HEALTHY,
    "warn": WARNING,
    "danger": DANGER,
    "info": INFO,
}

FONT_SANS = ["Segoe UI", "Inter", "DejaVu Sans", "sans-serif"]
FONT_MONO = ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "monospace"]


def rgba(hex_color: str, alpha: float) -> tuple[float, float, float, float]:
    color = hex_color.lstrip("#")
    r, g, b = (int(color[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (r, g, b, alpha)


def mix_hex(color_a: str, color_b: str, weight_a: float) -> str:
    """Blend two hex colors; weight_a is the share of color_a."""

    a = color_a.lstrip("#")
    b = color_b.lstrip("#")
    out = []
    for i in (0, 2, 4):
        ca = int(a[i : i + 2], 16)
        cb = int(b[i : i + 2], 16)
        out.append(round(ca * weight_a + cb * (1 - weight_a)))
    return "#" + "".join(f"{value:02X}" for value in out)


def node_color(node_id: int) -> str:
    return NODE_COLORS[(max(1, int(node_id)) - 1) % len(NODE_COLORS)]


def term_color(term: int | None) -> str:
    if term is None:
        return OFFLINE
    return TERM_PALETTE[(max(1, int(term)) - 1) % len(TERM_PALETTE)]


def outcome_color(outcome: str) -> str:
    return OUTCOME_COLORS.get(outcome, OFFLINE)


def severity_color(severity: str) -> str:
    return SEVERITY_COLORS.get(severity, MUTED)


# ---------- Matplotlib theme ----------

_MPL_CONFIGURED = False


def apply_mpl_theme() -> None:
    """Apply the shared dark chart theme. Idempotent."""

    global _MPL_CONFIGURED
    if _MPL_CONFIGURED:
        return
    plt.rcParams.update(
        {
            "figure.facecolor": SURFACE,
            "figure.edgecolor": SURFACE,
            "savefig.facecolor": SURFACE,
            "savefig.edgecolor": SURFACE,
            "axes.facecolor": SURFACE,
            "axes.edgecolor": BORDER,
            "axes.labelcolor": MUTED,
            "axes.titlecolor": TEXT,
            "axes.titlesize": 10,
            "axes.titleweight": "bold",
            "axes.labelsize": 8.5,
            "axes.linewidth": 0.8,
            "text.color": TEXT,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "xtick.labelsize": 8,
            "ytick.labelsize": 8,
            "xtick.major.size": 0,
            "ytick.major.size": 0,
            "grid.color": BORDER,
            "grid.linewidth": 0.7,
            "grid.alpha": 0.65,
            "legend.frameon": False,
            "legend.fontsize": 8,
            "legend.labelcolor": MUTED,
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans"],
            "font.monospace": ["DejaVu Sans Mono"],
            "hatch.linewidth": 0.7,
            "axes.unicode_minus": False,
        }
    )
    _MPL_CONFIGURED = True


def figure_to_png(fig: Any, *, dpi: int = 160) -> bytes:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=dpi, facecolor=fig.get_facecolor())
    return buffer.getvalue()


def figure_title(
    fig: Any,
    title: str,
    subtitle: str = "",
    *,
    kicker: str | None = None,
    x: float = 0.025,
    y: float = 0.955,
) -> None:
    """Consistent chart heading placed just inside the figure."""

    apply_mpl_theme()
    if kicker:
        fig.text(x, y + 0.028, kicker.upper(), color=LEADER, fontsize=6.8, fontweight="bold", family="monospace")
        fig.text(x, y - 0.025, title, color=TEXT, fontsize=12.5, fontweight="bold")
        if subtitle:
            fig.text(x, y - 0.079, subtitle, color=MUTED, fontsize=8.0)
    else:
        fig.text(x, y, title, color=TEXT, fontsize=12.5, fontweight="bold", va="top" if False else "baseline")
        if subtitle:
            fig.text(x, y - 0.052, subtitle, color=MUTED, fontsize=8.0)


# ---------- Streamlit CSS ----------

_CSS = r"""
<style>
:root {
  --bg: #0B1220;
  --bg-deep: #080E19;
  --surface: #111A2C;
  --raised: #17233A;
  --track: #1A2940;
  --border: #22314C;
  --border-strong: #33486B;
  --text: #E8EEF8;
  --muted: #93A6C4;
  --faint: #6B7E9C;
  --leader: #F6B84B;
  --follower: #5BC8FF;
  --candidate: #B996FF;
  --healthy: #3DDC97;
  --warning: #F6B84B;
  --danger: #FF6B6B;
  --offline: #5E6E88;
  --info: #7CB7FF;
  --applied: #2DD4BF;
  --committed: #4C9AFF;
  --mono: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", ui-monospace, monospace;
  --sans: "Segoe UI", Inter, system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
}

html, body, [class*="css"] { font-family: var(--sans); }

.stApp {
  background:
    radial-gradient(1100px 480px at 82% -8%, rgba(246, 184, 75, 0.055), transparent 62%),
    radial-gradient(900px 460px at 4% 0%, rgba(91, 200, 255, 0.055), transparent 58%),
    var(--bg);
  color: var(--text);
}

header[data-testid="stHeader"] { display: none; }
[data-testid="stToolbar"] { right: 0.75rem; top: 0.25rem; }
[data-testid="stDecoration"] { display: none; }
#MainMenu, footer { visibility: hidden; }

.block-container {
  padding: 1.55rem 1.9rem 3.2rem 1.9rem;
  max-width: 1540px;
}

/* ---------- Sidebar ---------- */
[data-testid="stSidebar"] {
  background: linear-gradient(180deg, #0D1628 0%, #0A1120 100%);
  border-right: 1px solid rgba(34, 49, 76, 0.9);
}
[data-testid="stSidebarHeader"] { display: none; }
[data-testid="stSidebarContent"] { padding-top: 1.15rem; }
[data-testid="stSidebar"] hr { border-color: var(--border); margin: 0.8rem 0; }
[data-testid="stSidebar"] .stSelectbox label, [data-testid="stSidebar"] .stSlider label {
  color: var(--muted); font-size: 0.76rem;
}
[data-testid="stSidebar"] .stSelectbox { margin-bottom: 0.1rem; }
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 0.45rem; }

/* Custom sidebar navigation (st.container(key="side_nav") + buttons). */
.st-key-side_nav { gap: 3px !important; margin: 0.85rem 0 0.25rem 0; }
.st-key-side_nav .stButton > button {
  justify-content: flex-start;
  gap: 0.55rem;
  min-height: 2.2rem;
  padding: 0.38rem 0.68rem;
  background: transparent;
  border: 1px solid transparent;
  box-shadow: none;
  color: var(--muted);
  font-weight: 560;
  font-size: 0.88rem;
  transition: background 0.12s ease, color 0.12s ease;
}
.st-key-side_nav .stButton > button:hover {
  background: rgba(23, 35, 58, 0.85);
  border-color: transparent;
  color: var(--text);
  box-shadow: none;
}
.st-key-side_nav .stButton > button[kind="primary"],
.st-key-side_nav .stButton > button[data-testid="stBaseButton-primary"] {
  background: linear-gradient(90deg, rgba(246, 184, 75, 0.16) 0%, rgba(246, 184, 75, 0.06) 100%);
  border-color: rgba(246, 184, 75, 0.22);
  box-shadow: inset 2px 0 0 var(--leader);
  color: #FBE3B4;
  font-weight: 660;
}
.st-key-side_nav .stButton > button[kind="primary"]:hover,
.st-key-side_nav .stButton > button[data-testid="stBaseButton-primary"]:hover {
  background: linear-gradient(90deg, rgba(246, 184, 75, 0.2) 0%, rgba(246, 184, 75, 0.08) 100%);
  color: #FFE9BE;
}
.st-key-side_nav .stButton > button [data-testid="stIconMaterial"] { font-size: 1.05rem; opacity: 0.9; }
.st-key-side_nav .stButton > button p { font-size: inherit !important; font-weight: inherit !important; }

.brand { display: flex; align-items: center; gap: 11px; padding: 0.1rem 0.1rem 0.2rem 0.1rem; }
.brand-mark {
  width: 38px; height: 38px; border-radius: 11px; flex-shrink: 0;
  background: linear-gradient(145deg, #F9C766 0%, #E4972F 100%);
  color: #10151F; display: grid; place-items: center;
  font: 800 0.84rem var(--mono); letter-spacing: -0.04em;
  box-shadow: 0 7px 20px rgba(246, 184, 75, 0.18), inset 0 1px 0 rgba(255,255,255,0.35);
}
.brand-kicker { font: 700 0.58rem var(--mono); letter-spacing: 0.17em; color: var(--leader); text-transform: uppercase; margin-bottom: 2px; }
.brand-title { font-size: 1.04rem; font-weight: 720; letter-spacing: -0.015em; color: var(--text); line-height: 1.15; }
.brand-sub { color: var(--faint); font-size: 0.7rem; margin-top: 2px; }

.side-section { margin: 0.85rem 0 0.2rem 0; }
.side-label {
  font: 700 0.59rem var(--mono); letter-spacing: 0.14em; text-transform: uppercase;
  color: var(--faint); margin: 0.85rem 0 0.45rem 0.05rem;
}
.side-live {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  border: 1px solid var(--border); background: rgba(17, 26, 44, 0.8);
  border-radius: 11px; padding: 9px 11px; margin: 0.15rem 0 0.35rem 0;
}
.side-live-left { display: flex; align-items: center; gap: 8px; font: 700 0.65rem var(--mono); letter-spacing: 0.09em; color: #C9F0E1; }
.side-live.paused .side-live-left { color: #F1D7A5; }
.side-live.preview .side-live-left { color: #DACBFF; }
.side-live-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; background: var(--healthy); box-shadow: 0 0 0 3px rgba(61, 220, 151, 0.14); animation: kv-pulse 1.9s ease-in-out infinite; }
.side-live.paused .side-live-dot { background: var(--leader); box-shadow: 0 0 0 3px rgba(246, 184, 75, 0.12); animation: none; }
.side-live.preview .side-live-dot { background: var(--candidate); box-shadow: 0 0 0 3px rgba(185, 150, 255, 0.14); animation: none; }
.side-live-right { color: var(--faint); font-size: 0.69rem; text-align: right; line-height: 1.3; }
.side-nodes { display: flex; flex-direction: column; gap: 5px; margin-top: 0.3rem; }
.side-node {
  display: flex; align-items: center; gap: 8px; padding: 6px 8px;
  border-radius: 8px; background: rgba(17, 26, 44, 0.55); border: 1px solid rgba(34, 49, 76, 0.6);
  font-size: 0.74rem; color: #C4D1E4;
}
.side-node .url { margin-left: auto; color: var(--faint); font: 0.64rem var(--mono); max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.side-node .ndot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; background: var(--offline); }
.side-node .ndot.good { background: var(--healthy); box-shadow: 0 0 0 3px rgba(61,220,151,0.12); }
.side-node .ndot.leader { background: var(--leader); box-shadow: 0 0 0 3px rgba(246,184,75,0.14); }
.side-node .ndot.bad { background: var(--danger); }
.side-local-note {
  margin-top: 0.85rem; padding: 9px 10px; border-radius: 10px;
  border: 1px dashed rgba(51, 72, 107, 0.75); color: var(--faint);
  font-size: 0.69rem; line-height: 1.45;
}
.side-local-note b { color: var(--muted); font-weight: 600; }
.side-node .ndot.candidate { background: var(--candidate); box-shadow: 0 0 0 3px rgba(185, 150, 255, 0.14); }
.side-node .ntext { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.side-verdict {
  position: relative; overflow: hidden; border: 1px solid var(--border);
  border-radius: 11px; padding: 9px 11px 9px 13px; margin: 0.15rem 0 0.5rem 0;
  background: rgba(17, 26, 44, 0.8);
}
.side-verdict::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 3px; background: var(--sv, var(--offline)); }
.side-verdict.good { --sv: var(--healthy); border-color: rgba(61, 220, 151, 0.28); }
.side-verdict.warn { --sv: var(--leader); border-color: rgba(246, 184, 75, 0.3); }
.side-verdict.danger { --sv: var(--danger); border-color: rgba(255, 107, 107, 0.3); }
.side-verdict.info { --sv: var(--info); border-color: rgba(124, 183, 255, 0.28); }
.side-verdict .sv-title { display: flex; align-items: center; gap: 7px; color: var(--text); font-size: 0.8rem; font-weight: 660; line-height: 1.3; }
.side-verdict .sv-sub { color: var(--faint); font: 0.66rem/1.45 var(--mono); margin-top: 3px; }
.side-verdict .sv-data { display: flex; flex-wrap: wrap; gap: 4px 10px; margin-top: 6px; color: var(--muted); font: 0.66rem var(--mono); }
.side-verdict .sv-data b { color: #D8E3F3; font-weight: 600; }

/* ---------- Streamlit widget polish ---------- */
.stButton > button, .stDownloadButton > button, button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-secondary"] {
  font-family: var(--sans);
  font-weight: 620;
  font-size: 0.84rem;
  border-radius: 9px;
  border: 1px solid var(--border-strong);
  background: var(--raised);
  color: var(--text);
  min-height: 2.25rem;
  transition: border-color 0.12s ease, background 0.12s ease, transform 0.05s ease;
}
.stButton > button:hover, button[data-testid="stBaseButton-secondary"]:hover {
  border-color: #4A638C;
  background: #1B2A45;
  color: var(--text);
}
button[data-testid="stBaseButton-primary"] {
  background: linear-gradient(180deg, #F9C45C 0%, #F0AB38 100%);
  color: #16120A;
  border-color: #F6B84B;
  font-weight: 700;
  box-shadow: 0 5px 16px rgba(246, 184, 75, 0.16);
}
button[data-testid="stBaseButton-primary"]:hover {
  background: linear-gradient(180deg, #FBCB6E 0%, #F4B445 100%);
  color: #100C06;
  border-color: #FBCB6E;
}
button[data-testid="stBaseButton-primary"]:active, .stButton > button:active { transform: translateY(1px); }
.stButton > button:focus-visible, button[data-testid="stBaseButton-primary"]:focus-visible {
  outline: 2px solid var(--follower); outline-offset: 2px;
}
.stButton > button:disabled, button[data-testid="stBaseButton-primary"]:disabled {
  opacity: 0.45; box-shadow: none;
}

div[data-baseweb="input"], div[data-baseweb="base-input"], div[data-baseweb="textarea"] {
  background-color: var(--raised) !important;
  border-color: var(--border-strong) !important;
  border-radius: 9px !important;
}
div[data-baseweb="input"]:focus-within, div[data-baseweb="textarea"]:focus-within {
  border-color: var(--leader) !important;
  box-shadow: 0 0 0 2px rgba(246, 184, 75, 0.14) !important;
}
input, textarea {
  color: var(--text) !important;
  font-family: var(--sans);
  caret-color: var(--leader);
}
textarea { font-family: var(--mono) !important; font-size: 0.82rem !important; line-height: 1.55 !important; }
input::placeholder, textarea::placeholder { color: var(--faint) !important; opacity: 0.85; }
div[data-baseweb="select"] > div {
  background-color: var(--raised) !important;
  border-color: var(--border-strong) !important;
  border-radius: 9px !important;
  color: var(--text) !important;
  min-height: 2.25rem;
}
div[data-baseweb="popover"] ul, div[data-baseweb="menu"] {
  background-color: #132038 !important;
  border: 1px solid var(--border-strong) !important;
}
li[role="option"] { color: var(--text) !important; }
li[role="option"]:hover, li[role="option"][aria-selected="true"] { background-color: rgba(246, 184, 75, 0.12) !important; }
.stTextInput label, .stTextArea label, .stSelectbox label, .stRadio label, .stCheckbox label, .stToggle label, .stFileUploader label {
  color: var(--muted) !important;
  font-size: 0.78rem !important;
  font-weight: 600;
}

div[data-testid="stButtonGroup"] button[kind="segmented_control"],
div[data-testid="stButtonGroup"] button[kind="segmented_controlActive"],
div[data-testid="stSegmentedControl"] button {
  background: var(--raised) !important;
  border-color: var(--border-strong) !important;
  color: var(--muted) !important;
  border-radius: 8px !important;
  font-size: 0.8rem !important;
  font-weight: 600;
  padding: 0.35rem 0.8rem;
  box-shadow: none !important;
  min-height: 2.1rem;
}
div[data-testid="stButtonGroup"] button[kind="segmented_control"]:hover,
div[data-testid="stSegmentedControl"] button:hover {
  background: #1B2A45 !important;
  color: var(--text) !important;
  border-color: #4A638C !important;
}
div[data-testid="stButtonGroup"] button[kind="segmented_controlActive"],
div[data-testid="stButtonGroup"] button[data-testid="stBaseButton-segmented_controlActive"],
div[data-testid="stSegmentedControl"] button[aria-checked="true"],
div[data-testid="stSegmentedControl"] button[kind="segmented_controlActive"] {
  background: rgba(246, 184, 75, 0.15) !important;
  border-color: rgba(246, 184, 75, 0.6) !important;
  color: #FBE3B4 !important;
}
div[data-testid="stButtonGroup"] button p { font-size: inherit !important; font-weight: inherit !important; color: inherit !important; }

div[data-testid="stExpander"] details {
  border: 1px solid var(--border) !important;
  border-radius: 12px !important;
  background: rgba(17, 26, 44, 0.72) !important;
  overflow: hidden;
}
div[data-testid="stExpander"] details summary {
  color: var(--muted) !important;
  font-size: 0.82rem !important;
  font-weight: 600;
  padding: 0.65rem 0.85rem;
}
div[data-testid="stExpander"] details summary:hover { color: var(--text) !important; }
div[data-testid="stExpander"] details[open] summary { border-bottom: 1px solid var(--border); }
div[data-testid="stExpander"] p, div[data-testid="stExpander"] li { color: #BAC9DE; font-size: 0.82rem; line-height: 1.55; }
div[data-testid="stExpander"] code { color: #F6D58F; background: rgba(246, 184, 75, 0.08); border-radius: 4px; padding: 0.05rem 0.28rem; font-family: var(--mono); font-size: 0.78rem; }

.stAlert { border-radius: 11px; border: 1px solid var(--border-strong); background: var(--raised); }
[data-testid="stSpinner"] i { border-top-color: var(--leader) !important; }
[data-testid="stSpinner"] p { color: var(--muted); font-size: 0.82rem; }

div[data-testid="stVerticalBlockBorderWrapper"] {
  background: linear-gradient(180deg, rgba(19, 30, 51, 0.86) 0%, rgba(17, 26, 44, 0.92) 100%);
  border-color: var(--border) !important;
  border-radius: 15px !important;
  padding: 1.0rem 1.05rem 0.85rem 1.05rem !important;
}
div[data-testid="stPyplot"], div[data-testid="stImage"] { margin-bottom: 0.15rem; }
div[data-testid="stPyplot"] img {
  border-radius: 14px;
  border: 1px solid var(--border);
  display: block;
}
[data-testid="stDataFrame"] { border: 1px solid var(--border); border-radius: 12px; overflow: hidden; }
[data-testid="stCaptionContainer"] { color: var(--faint); font-size: 0.73rem; }
[data-testid="stMarkdownContainer"] p { line-height: 1.55; }
a { color: var(--follower); }

/* ---------- Page header ---------- */
.page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin: 0.15rem 0 1.05rem 0; }
.page-eyebrow { font: 700 0.64rem var(--mono); letter-spacing: 0.17em; color: var(--leader); text-transform: uppercase; margin-bottom: 8px; }
.page-title { margin: 0; color: var(--text); font-size: clamp(1.85rem, 2.5vw, 2.28rem); font-weight: 730; letter-spacing: -0.03em; line-height: 1.08; }
.page-desc { color: var(--muted); font-size: 0.92rem; line-height: 1.55; max-width: 850px; margin-top: 8px; }
.page-head-right { flex-shrink: 0; padding-top: 2px; }

/* ---------- Live pill ---------- */
.live-pill {
  display: inline-flex; align-items: center; gap: 8px; padding: 7px 11px; border-radius: 999px;
  border: 1px solid var(--border); background: rgba(17, 26, 44, 0.85);
  font: 700 0.63rem var(--mono); letter-spacing: 0.09em; text-transform: uppercase; color: var(--muted);
  white-space: nowrap;
}
.live-pill .live-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--healthy); box-shadow: 0 0 0 3px rgba(61,220,151,0.14); }
.live-pill.live { color: #C6EEDF; border-color: rgba(61, 220, 151, 0.3); }
.live-pill.live .live-dot { animation: kv-pulse 1.9s ease-in-out infinite; }
.live-pill.paused { color: #EAD4A8; border-color: rgba(246, 184, 75, 0.32); background: rgba(246, 184, 75, 0.07); }
.live-pill.paused .live-dot { background: var(--leader); box-shadow: 0 0 0 3px rgba(246,184,75,0.12); }
.live-pill.preview { color: #D9C9FF; border-color: rgba(185, 150, 255, 0.34); background: rgba(185, 150, 255, 0.08); }
.live-pill.preview .live-dot { background: var(--candidate); box-shadow: 0 0 0 3px rgba(185,150,255,0.14); }
@keyframes kv-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.35; } }

/* ---------- Verdict banner ---------- */
.verdict {
  position: relative; display: flex; gap: 15px; align-items: flex-start;
  border: 1px solid var(--border); border-radius: 16px; padding: 18px 20px 17px 22px;
  margin: 0 0 12px 0; overflow: hidden; background: var(--surface);
}
.verdict::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 4px; background: var(--vcolor); }
.verdict.good { --vcolor: var(--healthy); background: linear-gradient(92deg, rgba(61, 220, 151, 0.11) 0%, rgba(17, 26, 44, 0.96) 48%); border-color: rgba(61, 220, 151, 0.30); }
.verdict.warn { --vcolor: var(--leader); background: linear-gradient(92deg, rgba(246, 184, 75, 0.11) 0%, rgba(17, 26, 44, 0.96) 48%); border-color: rgba(246, 184, 75, 0.34); }
.verdict.danger { --vcolor: var(--danger); background: linear-gradient(92deg, rgba(255, 107, 107, 0.11) 0%, rgba(17, 26, 44, 0.96) 48%); border-color: rgba(255, 107, 107, 0.34); }
.verdict.info { --vcolor: var(--info); background: linear-gradient(92deg, rgba(124, 183, 255, 0.10) 0%, rgba(17, 26, 44, 0.96) 48%); border-color: rgba(124, 183, 255, 0.32); }
.verdict-icon {
  width: 38px; height: 38px; border-radius: 11px; flex-shrink: 0; display: grid; place-items: center;
  color: var(--vcolor); background: rgba(10, 17, 31, 0.55); border: 1px solid rgba(255,255,255,0.06);
  font: 800 1.05rem var(--mono);
}
.verdict-body { flex: 1; min-width: 0; }
.verdict-top { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 11px; margin-bottom: 4px; }
.verdict-title { color: var(--text); font-size: 1.12rem; font-weight: 720; letter-spacing: -0.015em; line-height: 1.25; }
.verdict-detail { color: #C7D4E7; font-size: 0.875rem; line-height: 1.52; margin: 0; max-width: 1120px; }
.verdict-meta { display: flex; flex-wrap: wrap; gap: 5px 16px; margin-top: 9px; color: var(--muted); font: 0.69rem var(--mono); line-height: 1.4; }
.verdict-meta .sep { color: var(--border-strong); }
.verdict-time { color: var(--faint); font: 0.67rem var(--mono); white-space: nowrap; padding-top: 3px; }

/* ---------- Chips & dots ---------- */
.chip {
  display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 999px;
  border: 1px solid transparent; font: 700 0.6rem var(--mono); letter-spacing: 0.075em;
  text-transform: uppercase; white-space: nowrap; line-height: 1.35;
}
.chip.leader { color: #17110A; background: var(--leader); border-color: var(--leader); }
.chip.follower { color: #AEE5FF; background: rgba(91, 200, 255, 0.11); border-color: rgba(91, 200, 255, 0.30); }
.chip.candidate { color: #DACBFF; background: rgba(185, 150, 255, 0.12); border-color: rgba(185, 150, 255, 0.32); }
.chip.offline { color: #B6C2D5; background: rgba(94, 110, 136, 0.15); border-color: rgba(94, 110, 136, 0.36); }
.chip.good { color: #9FF0D0; background: rgba(61, 220, 151, 0.11); border-color: rgba(61, 220, 151, 0.28); }
.chip.warn { color: #F6D38C; background: rgba(246, 184, 75, 0.11); border-color: rgba(246, 184, 75, 0.28); }
.chip.danger { color: #FFB3B3; background: rgba(255, 107, 107, 0.11); border-color: rgba(255, 107, 107, 0.28); }
.chip.info { color: #B8D8FF; background: rgba(124, 183, 255, 0.11); border-color: rgba(124, 183, 255, 0.28); }
.chip.neutral { color: #B7C6DB; background: rgba(147, 166, 196, 0.08); border-color: rgba(147, 166, 196, 0.18); }
.dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: currentColor; flex-shrink: 0; }
.dot.good { color: var(--healthy); box-shadow: 0 0 0 3px rgba(61,220,151,0.12); }
.dot.warn { color: var(--leader); box-shadow: 0 0 0 3px rgba(246,184,75,0.12); }
.dot.danger { color: var(--danger); box-shadow: 0 0 0 3px rgba(255,107,107,0.12); }
.dot.info { color: var(--info); box-shadow: 0 0 0 3px rgba(124,183,255,0.12); }
.dot.offline { color: var(--offline); }
.tone-good { color: var(--healthy) !important; }
.tone-warn { color: var(--leader) !important; }
.tone-danger { color: var(--danger) !important; }
.tone-info { color: var(--info) !important; }
.tone-muted { color: var(--muted) !important; }
.mono { font-family: var(--mono) !important; }

/* ---------- KPI tiles ---------- */
.kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 0 0 12px 0; }
.kpi {
  background: rgba(17, 26, 44, 0.78); border: 1px solid var(--border); border-radius: 13px;
  padding: 12px 14px 11px 14px; min-width: 0; position: relative; overflow: hidden;
}
.kpi-label { font: 700 0.59rem var(--mono); letter-spacing: 0.13em; text-transform: uppercase; color: var(--faint); margin-bottom: 6px; }
.kpi-value { color: var(--text); font-size: 1.23rem; font-weight: 720; letter-spacing: -0.02em; line-height: 1.16; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.kpi-value.good { color: var(--healthy); } .kpi-value.warn { color: var(--leader); } .kpi-value.danger { color: var(--danger); } .kpi-value.info { color: var(--info); } .kpi-value.violet { color: var(--candidate); }
.kpi-sub { color: var(--muted); font-size: 0.72rem; line-height: 1.35; margin-top: 4px; }

/* ---------- Node cards ---------- */
.node-card {
  position: relative; overflow: hidden; height: 100%;
  background: linear-gradient(180deg, #131F35 0%, #111A2C 100%);
  border: 1px solid var(--border); border-radius: 15px; padding: 15px 15px 12px 15px;
}
.node-card::before { content: ""; position: absolute; left: 0; top: 0; right: 0; height: 3px; background: var(--role-color, var(--offline)); }
.node-card.role-leader { border-color: rgba(246, 184, 75, 0.36); box-shadow: 0 8px 24px rgba(3, 8, 18, 0.25); }
.node-card.role-follower { --role-color: var(--follower); }
.node-card.role-candidate { --role-color: var(--candidate); }
.node-card.role-leader { --role-color: var(--leader); }
.node-card.role-offline {
  --role-color: var(--offline);
  background: repeating-linear-gradient(135deg, rgba(94, 110, 136, 0.065) 0 7px, transparent 7px 14px), #0F1728;
  border-style: dashed;
}
.node-card.stale-leader { border-style: dashed; }
.node-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
.node-id { display: inline-flex; align-items: center; gap: 8px; color: var(--muted); font: 700 0.75rem var(--mono); letter-spacing: 0.10em; }
.node-glyph { width: 9px; height: 9px; flex-shrink: 0; }
.node-glyph.leader { border-radius: 50%; background: var(--leader); box-shadow: 0 0 0 2px #10192B, 0 0 0 3.5px var(--leader); }
.node-glyph.follower { border-radius: 50%; background: var(--follower); }
.node-glyph.candidate { background: var(--candidate); transform: rotate(45deg); }
.node-glyph.offline { border-radius: 50%; border: 1.5px solid var(--offline); background: transparent; }
.node-meta { color: var(--muted); font-size: 0.75rem; line-height: 1.45; margin-bottom: 11px; }
.node-meta b { color: #D3DFEF; font-family: var(--mono); font-weight: 600; }
.node-indices { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; margin-bottom: 11px; }
.node-index { background: rgba(8, 14, 25, 0.52); border: 1px solid rgba(34, 49, 76, 0.78); border-radius: 9px; padding: 7px 9px 6px 9px; min-width: 0; }
.node-index span { display: block; color: var(--faint); font: 700 0.56rem var(--mono); letter-spacing: 0.11em; margin-bottom: 3px; }
.node-index b { color: var(--text); font: 700 1rem var(--mono); }
.node-index.commit b { color: #9CC6FF; }
.node-index.applied b { color: #8CE9DC; }
.node-index.log b { color: #F6D38C; }
.node-foot { display: flex; justify-content: space-between; align-items: center; gap: 8px; border-top: 1px solid rgba(34, 49, 76, 0.75); padding-top: 8px; color: var(--muted); font-size: 0.71rem; line-height: 1.35; }
.node-foot .state { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; }
.node-foot .lat { color: var(--faint); font-family: var(--mono); font-size: 0.67rem; white-space: nowrap; }
.node-lastknown { margin-top: 8px; color: var(--faint); font-size: 0.69rem; line-height: 1.4; }
.node-offline-msg { color: #C5D1E3; font-size: 0.79rem; line-height: 1.45; margin: 6px 0 10px 0; }
.node-offline-msg b { color: var(--text); font-family: var(--mono); font-weight: 600; }

/* ---------- Event feed / panels ---------- */
.feed { background: linear-gradient(180deg, rgba(19, 30, 51, 0.86) 0%, rgba(17, 26, 44, 0.92) 100%); border: 1px solid var(--border); border-radius: 14px; padding: 13px 6px 4px 6px; height: 100%; }
.panel-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; padding: 0 8px 9px 8px; }
.panel-title { color: var(--text); font-size: 0.9rem; font-weight: 680; letter-spacing: -0.01em; }
.panel-sub { color: var(--faint); font: 0.62rem var(--mono); letter-spacing: 0.04em; text-align: right; line-height: 1.4; }
.events { max-height: 435px; overflow-y: auto; padding-right: 3px; }
.event { display: grid; grid-template-columns: 56px 9px 1fr; gap: 9px; padding: 9px 8px; border-top: 1px solid rgba(34, 49, 76, 0.62); align-items: start; }
.event:first-child { border-top: none; }
.event-time { color: var(--faint); font: 0.65rem/1.55 var(--mono); padding-top: 1px; white-space: nowrap; }
.event .dot { margin-top: 5px; }
.event-title { color: #E1EAF6; font-size: 0.79rem; font-weight: 600; line-height: 1.35; }
.event-detail { color: var(--muted); font-size: 0.7rem; line-height: 1.4; margin-top: 2px; }
.feed-footer { color: var(--faint); font-size: 0.67rem; padding: 8px 9px 5px 9px; border-top: 1px solid rgba(34, 49, 76, 0.62); line-height: 1.4; }

/* ---------- Notices & empty states ---------- */
.notice { border: 1px solid rgba(91, 200, 255, 0.22); background: rgba(91, 200, 255, 0.055); border-radius: 12px; padding: 10px 13px; color: #C4D7EF; font-size: 0.79rem; line-height: 1.5; margin: 2px 0 11px 0; }
.notice b, .notice strong { color: var(--text); font-weight: 650; }
.notice.warn { border-color: rgba(246, 184, 75, 0.28); background: rgba(246, 184, 75, 0.06); color: #E8D5B2; }
.notice.good { border-color: rgba(61, 220, 151, 0.26); background: rgba(61, 220, 151, 0.055); color: #C5EBDD; }
.notice.danger { border-color: rgba(255, 107, 107, 0.3); background: rgba(255, 107, 107, 0.065); color: #F1C9C9; }
.notice .mono { color: #DCE7F5; }
.empty-state { border: 1px dashed var(--border-strong); border-radius: 14px; padding: 22px 20px; text-align: center; background: rgba(17, 26, 44, 0.55); margin: 6px 0 10px 0; }
.empty-title { color: var(--text); font-size: 0.95rem; font-weight: 680; margin-bottom: 5px; }
.empty-body { color: var(--muted); font-size: 0.8rem; line-height: 1.55; max-width: 600px; margin: 0 auto; }
.empty-state.small { padding: 14px 14px; }

/* ---------- Result card ---------- */
.result-card { border: 1px solid var(--border); border-radius: 15px; padding: 15px 16px 14px 16px; background: linear-gradient(180deg, #131F35 0%, #111A2C 100%); margin-bottom: 9px; }
.result-card.ok { border-color: rgba(61, 220, 151, 0.34); }
.result-card.warn { border-color: rgba(246, 184, 75, 0.38); }
.result-card.err { border-color: rgba(255, 107, 107, 0.4); }
.result-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.result-head > div:first-child { min-width: 0; flex: 1 1 auto; white-space: nowrap; }
.result-head > div:last-child { flex: 0 0 auto; max-width: 46%; text-align: right; padding-left: 8px; }
.result-op { color: var(--faint); font: 700 0.62rem var(--mono); letter-spacing: 0.13em; text-transform: uppercase; margin-bottom: 4px; }
.result-status { color: var(--text); font-size: 1.06rem; font-weight: 700; letter-spacing: -0.01em; line-height: 1.25; }
.result-sub { color: var(--muted); font-size: 0.78rem; line-height: 1.45; margin-top: 4px; overflow-wrap: anywhere; }
.result-value { background: #0B1322; border: 1px solid rgba(34, 49, 76, 0.85); border-radius: 10px; padding: 11px 12px; color: #D8E6FA; font: 0.77rem/1.55 var(--mono); white-space: pre-wrap; word-break: break-word; max-height: 230px; overflow: auto; margin: 10px 0 11px 0; }
.result-big { display: flex; align-items: baseline; gap: 9px; margin: 10px 0 11px 0; flex-wrap: wrap; }
.result-big b { color: var(--text); font: 700 1.95rem/1 var(--mono); letter-spacing: -0.03em; }
.result-big span { color: var(--muted); font-size: 0.78rem; }
.result-meta { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 14px; border-top: 1px solid rgba(34, 49, 76, 0.72); padding-top: 10px; margin-top: 4px; }
.result-meta .k { display: block; color: var(--faint); font: 700 0.56rem var(--mono); letter-spacing: 0.1em; text-transform: uppercase; margin-bottom: 2px; }
.result-meta .v { color: #D3DFEF; font-size: 0.76rem; line-height: 1.38; word-break: break-word; }
.result-meta .v.mono { font-family: var(--mono); font-size: 0.71rem; }
.result-note { margin-top: 10px; padding: 8px 10px; border-radius: 9px; border: 1px solid rgba(246, 184, 75, 0.24); background: rgba(246, 184, 75, 0.07); color: #E9D3A5; font-size: 0.74rem; line-height: 1.45; }
.result-note b { color: #FBE6BA; }
.result-raw { margin-top: 8px; color: var(--faint); font: 0.66rem var(--mono); }

/* ---------- Keys ---------- */
.key-chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 7px 0 7px 0; }
.key-chip { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--border); background: rgba(11, 19, 34, 0.65); border-radius: 999px; padding: 4px 9px 4px 8px; color: #D2DFF0; font-size: 0.72rem; line-height: 1.35; }
.key-chip .kk { font-family: var(--mono); font-weight: 600; color: #E8EEF8; }
.key-chip .km { color: var(--faint); font-size: 0.66rem; }
.key-chip .dot { width: 6px; height: 6px; }

/* ---------- Custom tables ---------- */
.table-wrap { border: 1px solid var(--border); border-radius: 13px; overflow: auto; background: rgba(17, 26, 44, 0.82); }
.table-wrap.scroll { max-height: 360px; }
.table-wrap.tall { max-height: 460px; }
table.kv-table { width: 100%; border-collapse: collapse; font-size: 0.77rem; }
table.kv-table th { position: sticky; top: 0; z-index: 1; text-align: left; padding: 9px 11px; background: #16233A; border-bottom: 1px solid var(--border); color: var(--faint); font: 700 0.58rem var(--mono); letter-spacing: 0.1em; text-transform: uppercase; white-space: nowrap; }
table.kv-table td { padding: 9px 11px; border-top: 1px solid rgba(34, 49, 76, 0.6); color: #CBD7E8; vertical-align: top; line-height: 1.42; }
table.kv-table tr:first-child td { border-top: none; }
table.kv-table td.num, table.kv-table th.num { text-align: right; font-family: var(--mono); white-space: nowrap; }
table.kv-table td.mono { font-family: var(--mono); font-size: 0.71rem; }
table.kv-table td.strong { color: var(--text); font-weight: 600; }
table.kv-table td.nowrap { white-space: nowrap; }
table.kv-table td.muted, table.kv-table .faint { color: var(--faint); }
table.kv-table .sub { display: block; color: var(--faint); font-size: 0.68rem; margin-top: 2px; line-height: 1.35; }
.table-caption { color: var(--faint); font-size: 0.7rem; line-height: 1.4; margin-top: 6px; }
.table-caption b { color: var(--muted); font-weight: 600; }

/* ---------- Recovery checklist ---------- */
.check-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 8px; margin-top: 8px; }
.check-card { border: 1px solid var(--border); background: rgba(11, 19, 34, 0.48); border-radius: 11px; padding: 10px 11px; }
.check-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 7px; }
.check-node { font: 700 0.7rem var(--mono); letter-spacing: 0.08em; color: var(--text); }
.check-step { display: flex; align-items: flex-start; gap: 6px; color: var(--muted); font-size: 0.72rem; line-height: 1.45; margin-top: 4px; }
.check-step .cs-ico { width: 13px; flex-shrink: 0; font-family: var(--mono); font-weight: 700; }
.check-step.pass .cs-ico { color: var(--healthy); }
.check-step.warn .cs-ico { color: var(--leader); }
.check-step.fail .cs-ico { color: var(--danger); }
.check-step.pending .cs-ico { color: var(--faint); }

/* ---------- Scope / reference ---------- */
.ref-card { background: rgba(17, 26, 44, 0.78); border: 1px solid var(--border); border-radius: 14px; padding: 14px 16px; height: 100%; }
.ref-card h4 { margin: 0 0 7px 0; color: var(--text); font-size: 0.9rem; font-weight: 680; letter-spacing: -0.01em; }
.ref-card p, .ref-card li { color: var(--muted); font-size: 0.8rem; line-height: 1.55; }
.ref-card ul { margin: 4px 0 0 0; padding-left: 1.05rem; }
.ref-card li { margin-bottom: 4px; }
.ref-card code { color: #F5D48C; background: rgba(246, 184, 75, 0.08); border-radius: 4px; padding: 0.04rem 0.28rem; font-family: var(--mono); font-size: 0.75rem; }
.muted-copy { color: var(--muted); font-size: 0.8rem; line-height: 1.55; }
.muted-copy code { color: #F5D48C; background: rgba(246, 184, 75, 0.08); border-radius: 4px; padding: 0.04rem 0.28rem; font-family: var(--mono); font-size: 0.76rem; }

/* ---------- Forms, context strips, section heads ---------- */
.form-panel-title { color: var(--text); font-size: 0.98rem; font-weight: 690; letter-spacing: -0.01em; margin: 0 0 3px 0; }
.form-panel-sub { color: var(--faint); font-size: 0.73rem; line-height: 1.45; margin-bottom: 9px; }
.field-msg { font-size: 0.72rem; line-height: 1.45; margin: -6px 0 9px 2px; color: var(--muted); }
.field-msg.err { color: #FF9F9F; }
.field-msg.ok { color: var(--muted); }
.field-msg .mono { color: #D8E4F4; }
.form-caption { color: var(--faint); font-size: 0.72rem; line-height: 1.5; margin: 1px 0 9px 1px; }
.form-caption b { color: var(--muted); font-weight: 600; }
.context-strip {
  display: flex; flex-wrap: wrap; gap: 5px 12px; align-items: center;
  border: 1px solid var(--border); background: rgba(17, 26, 44, 0.7);
  border-radius: 11px; padding: 8px 12px; margin: 0 0 12px 0;
  color: var(--muted); font-size: 0.76rem; line-height: 1.45;
}
.context-strip b { color: var(--text); font-weight: 650; }
.context-strip .mono { color: #D6E2F2; font-size: 0.71rem; }
.context-strip .sep { color: var(--border-strong); }
.section-head { margin: 1.2rem 0 0.55rem 0; }
.section-title { color: var(--text); font-size: 1.02rem; font-weight: 700; letter-spacing: -0.012em; }
.section-sub { color: var(--faint); font-size: 0.74rem; margin-top: 3px; line-height: 1.45; }
.section-sub b { color: var(--muted); font-weight: 600; }
input[aria-label="Key"], input[aria-label="requestId"] { font-family: var(--mono) !important; font-size: 0.82rem !important; }
.inline-pair { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; }
.divider-soft { height: 1px; background: rgba(34, 49, 76, 0.75); margin: 1.05rem 0 0.85rem 0; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }

/* ---------- Scrollbars ---------- */
* { scrollbar-width: thin; scrollbar-color: #2A3D5C transparent; }
::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-thumb { background: #2A3D5C; border-radius: 999px; }
::-webkit-scrollbar-track { background: transparent; }

@media (max-width: 900px) {
  .block-container { padding: 1rem 1rem 2.5rem 1rem; }
  .page-head { flex-direction: column; gap: 10px; }
  .verdict { padding: 15px 15px 14px 18px; }
  .kpi-grid { grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); }
}
@media (prefers-reduced-motion: reduce) {
  .live-pill.live .live-dot { animation: none; }
  * { transition: none !important; }
}
</style>
"""


def inject_css() -> None:
    """Inject the dashboard stylesheet once per Streamlit render."""

    apply_mpl_theme()
    st.markdown(_CSS, unsafe_allow_html=True)
