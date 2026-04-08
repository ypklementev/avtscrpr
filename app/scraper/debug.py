"""
Debug capture helpers.

Saves a screenshot (PNG) and full HTML source for any Playwright page.
Files land in /app/debug_captures/ inside the container and are served
via GET /debug/captures through the API.

Call `await capture(page, "label")` anywhere in the scraper to snapshot
the current browser state.
"""

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import Page

from app.core.logging import get_logger

log = get_logger(__name__)

CAPTURE_DIR = Path("/app/debug_captures")


def _ensure_dir() -> Path:
    CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
    return CAPTURE_DIR


def _slug(url: str) -> str:
    """Short deterministic filename fragment from a URL."""
    return hashlib.md5(url.encode()).hexdigest()[:8]


async def capture(page: Page, label: str) -> dict[str, str]:
    """
    Save a screenshot + HTML dump of the current page state.

    Returns a dict with the saved file paths (useful for logging).
    """
    d = _ensure_dir()
    ts = datetime.now(tz=timezone.utc).strftime("%H%M%S")
    url = page.url
    slug = _slug(url)
    stem = f"{ts}_{label}_{slug}"

    png_path = d / f"{stem}.png"
    html_path = d / f"{stem}.html"

    try:
        await page.screenshot(path=str(png_path), full_page=True)
    except Exception as exc:
        log.warning("debug_screenshot_failed", error=str(exc))

    try:
        html = await page.content()
        html_path.write_text(html, encoding="utf-8")
    except Exception as exc:
        log.warning("debug_html_dump_failed", error=str(exc))

    log.info(
        "debug_capture_saved",
        label=label,
        url=url,
        screenshot=str(png_path),
        html=str(html_path),
    )
    return {"screenshot": str(png_path), "html": str(html_path)}


def list_captures() -> list[dict]:
    """Return metadata for all saved captures, newest first."""
    d = _ensure_dir()
    files: dict[str, dict] = {}

    for f in sorted(d.iterdir(), reverse=True):
        stem = f.stem
        entry = files.setdefault(stem, {"stem": stem, "png": None, "html": None})
        if f.suffix == ".png":
            entry["png"] = str(f)
        elif f.suffix == ".html":
            entry["html"] = str(f)

    return list(files.values())