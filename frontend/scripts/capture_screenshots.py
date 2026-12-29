"""Capture the Control Room pages with Playwright for visual review.

Usage (from ``frontend/``, with the Streamlit server already running):

    python -X utf8 scripts/capture_screenshots.py --url http://localhost:8501 --out docs/screenshots

By default the script uses a locally installed Chromium-based browser (Edge or
Chrome). Screenshots are full-page captures at 1440x900 unless ``--viewport``
is given. Run it against preview mode (``RAFTVIZ_PREVIEW=1``) to avoid touching
a live cluster.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

PAGES = [
    ("command-center", "/", 1650),
    ("kv-workbench", "/kv-workbench", 1500),
    ("timeline-elections", "/timeline", 1400),
    ("persistence-recovery", "/persistence", 1600),
    ("scope-notes", "/scope", 1250),
]


def _wait_ready(page: Page, timeout_ms: int = 60000) -> None:
    """Wait until Streamlit has streamed the full page and stops changing.

    Streamlit renders deltas progressively, and each Matplotlib chart can take
    several seconds, so text length/scroll height can sit still for long pauses
    mid-render. The app emits a hidden ``#raftviz-page-end`` sentinel as its very
    last element; waiting for it guarantees the script run finished. After that
    we still require the main area's text, scroll height, and loaded images to
    stay stable for a moment.
    """
    page.wait_for_selector('[data-testid="stAppViewContainer"]', timeout=timeout_ms)
    try:
        page.wait_for_selector("#raftviz-page-end", state="attached", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        print("  !! page-end sentinel not found before timeout; continuing with best effort")
    deadline = time.time() + 20
    last_sig = None
    stable_since = None
    while time.time() < deadline:
        sig = page.evaluate(
            """() => {
                const main = document.querySelector('[data-testid="stMain"]');
                const text = main ? main.innerText : '';
                const imgs = Array.from(document.querySelectorAll('[data-testid="stMain"] img'));
                return {
                    len: text.length,
                    h: main ? main.scrollHeight : 0,
                    imgs: imgs.length,
                    unloaded: imgs.filter((img) => !img.complete || img.naturalWidth === 0).length,
                    running: !!document.querySelector('[data-testid="stStatusWidget"]'),
                };
            }"""
        )
        key = (sig["len"], sig["h"], sig["imgs"], sig["unloaded"], sig["running"])
        now = time.time()
        if key == last_sig and not sig["running"] and sig["unloaded"] == 0 and sig["len"] > 200:
            if stable_since is None:
                stable_since = now
            elif now - stable_since >= 0.8:
                break
        else:
            stable_since = None
        last_sig = key
        page.wait_for_timeout(250)
    page.wait_for_timeout(400)


def _hide_chrome(page: Page) -> None:
    """Hide the Streamlit toolbar/status widget so screenshots show only the app."""
    page.add_style_tag(
        content="""
        [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"],
        header[data-testid="stHeader"] { display: none !important; }
        [data-testid="stAppViewContainer"] > .main .block-container { padding-top: 1.4rem !important; }
        """
    )


def _fit_height(page: Page, width: int, min_height: int) -> int:
    """Grow the viewport until Streamlit's inner scroll area shows the whole page."""
    height = min_height
    for _ in range(4):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(450)
        measured = page.evaluate(
            """() => {
                const main = document.querySelector('[data-testid="stMain"]');
                const sb = document.querySelector('[data-testid="stSidebarContent"]');
                const mainH = main ? main.scrollHeight : 0;
                const sideH = sb ? sb.scrollHeight + 40 : 0;
                return Math.max(mainH, sideH, 600);
            }"""
        )
        target = int(max(min_height, measured + 8))
        if abs(target - height) <= 12:
            height = target
            break
        height = target
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(350)
    return height


def capture(url: str, out_dir: Path, width: int, height: int, channel: str | None, only: str | None) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    base = url.rstrip("/")
    failures = 0
    with sync_playwright() as p:
        browser = None
        for candidate in ([channel] if channel else ["msedge", "chrome", None]):
            try:
                browser = p.chromium.launch(channel=candidate, headless=True) if candidate else p.chromium.launch(headless=True)
                print(f"browser: {candidate or 'bundled chromium'} {browser.version}")
                break
            except Exception as exc:  # noqa: BLE001
                print(f"  could not launch {candidate}: {str(exc)[:120]}")
        if browser is None:
            print("No Chromium-based browser available.")
            return 2
        context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
        page = context.new_page()
        console_errors: list[str] = []
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: console_errors.append(f"pageerror: {err}"))

        for name, path, wait_ms in PAGES:
            if only and only != name:
                continue
            console_errors.clear()
            print(f"→ {name} ({path})")
            page.set_viewport_size({"width": width, "height": height})
            page.goto(base + path, wait_until="domcontentloaded", timeout=45000)
            _wait_ready(page)
            _hide_chrome(page)
            # Small settle pause in case a live fragment updates the sidebar.
            page.wait_for_timeout(min(wait_ms, 900))
            _hide_chrome(page)
            page.wait_for_timeout(250)
            body_text = page.inner_text("body")
            for bad in ("Traceback", "StreamlitAPIException", "ModuleNotFoundError", "AttributeError", "KeyError", "TypeError"):
                if bad in body_text:
                    failures += 1
                    print(f"  !! page text contains {bad!r}")
            exc = page.query_selector('[data-testid="stException"]')
            if exc:
                failures += 1
                print(f"  !! stException: {exc.inner_text()[:400]}")
            if console_errors:
                print(f"  console errors: {console_errors[:4]}")
            final_height = _fit_height(page, width, height)
            _hide_chrome(page)
            shot = out_dir / f"{name}@{width}x{height}.png"
            page.screenshot(path=str(shot), full_page=False)
            print(f"  saved {shot} (viewport {width}x{final_height})")

        browser.close()
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8501")
    parser.add_argument("--out", default="docs/screenshots")
    parser.add_argument("--viewport", default="1440x900")
    parser.add_argument("--channel", default=None)
    parser.add_argument("--only", default=None)
    args = parser.parse_args()
    width, height = (int(x) for x in args.viewport.lower().split("x"))
    out = Path(args.out)
    if not out.is_absolute():
        out = (Path(__file__).resolve().parents[1] / out).resolve()
    sys.exit(capture(args.url, out, width, height, args.channel, args.only))


if __name__ == "__main__":
    main()
