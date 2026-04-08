"""
Playwright browser factory.

Based on the working prototype — key additions vs previous version:
  - playwright-stealth applied to every context (the main anti-bot weapon)
  - Geolocation set to Moscow (matches locale/timezone, looks consistent)
  - Geolocation permission granted so the browser doesn't prompt
  - Cookie persistence across runs (returning-visitor signal)
  - Homepage warm-up before any target page
  - Response status logged on every document navigation
"""

import json
import random
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, Optional
from urllib.parse import urlparse

from fake_useragent import UserAgent
from playwright.async_api import Browser, BrowserContext, Page, Playwright, Response
from playwright_stealth import Stealth

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

_ua = UserAgent(browsers=["chrome"], os=["windows", "macos", "linux"], min_version=110)

COOKIE_PATH = Path("/app/cookie_store/avito_cookies.json")

_VIEWPORTS = (
    [{"width": 1920, "height": 1080}] * 30
    + [{"width": 1366, "height": 768}]  * 20
    + [{"width": 1536, "height": 864}]  * 15
    + [{"width": 1440, "height": 900}]  * 15
    + [{"width": 1280, "height": 800}]  * 10
    + [{"width": 2560, "height": 1440}] * 10
)

_AVITO_HOME = "https://www.avito.ru"

# Moscow city centre
_GEOLOCATION = {"latitude": 55.75, "longitude": 37.61}


def _pick_ua() -> str:
    try:
        return _ua.random
    except Exception as exc:
        log.warning("fake_useragent_fallback", error=str(exc))
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )


async def _load_cookies(context: BrowserContext) -> None:
    if COOKIE_PATH.exists():
        try:
            cookies = json.loads(COOKIE_PATH.read_text())
            await context.add_cookies(cookies)
            log.info("cookies_loaded", count=len(cookies))
        except Exception as exc:
            log.warning("cookies_load_failed", error=str(exc))


async def _save_cookies(context: BrowserContext) -> None:
    try:
        COOKIE_PATH.parent.mkdir(parents=True, exist_ok=True)
        cookies = await context.cookies()
        COOKIE_PATH.write_text(json.dumps(cookies))
        log.info("cookies_saved", count=len(cookies))
    except Exception as exc:
        log.warning("cookies_save_failed", error=str(exc))


async def _warm_up(context: BrowserContext) -> None:
    """
    Visit avito.ru root before navigating to a deep URL.
    Establishes real session cookies and looks like organic navigation.
    """
    import asyncio
    page = await context.new_page()

    try:
        log.info("warmup_start", url=_AVITO_HOME)
        await page.goto(_AVITO_HOME, wait_until="domcontentloaded", timeout=30_000)
        await page.wait_for_selector("body")
        await asyncio.sleep(3)

        for _ in range(random.randint(2, 4)):
            await page.evaluate(f"window.scrollBy(0, {random.randint(200, 500)})")
            await asyncio.sleep(random.uniform(0.6, 1.4))

        await asyncio.sleep(random.uniform(2.0, 4.0))
        log.info("warmup_done", title=await page.title())
    except Exception as exc:
        log.warning("warmup_failed", error=str(exc))
    finally:
        await page.close()


@asynccontextmanager
async def browser_context(
    playwright: Playwright,
    proxy: Optional[str] = None,
    warm_up: bool = True,
) -> AsyncGenerator[BrowserContext, None]:
    proxy_settings = None
    effective_proxy = proxy or settings.PROXY_URL
    if effective_proxy:
        if "@" in effective_proxy:
            parsed = urlparse(effective_proxy)

            proxy_settings = {
                "server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port}",
                "username": parsed.username,
                "password": parsed.password,
            }
        else:
            proxy_settings = {
                "server": effective_proxy
            }

        log.debug("browser_using_proxy", proxy=proxy_settings["server"])

    browser: Browser = await playwright.chromium.launch(
        headless=settings.HEADLESS,
        proxy=proxy_settings,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-infobars",
        ],
    )

    user_agent = _pick_ua()
    viewport   = random.choice(_VIEWPORTS)

    context: BrowserContext = await browser.new_context(
        user_agent=user_agent,
        viewport=viewport,
        locale="ru-RU",
        timezone_id="Europe/Moscow",
        geolocation=_GEOLOCATION,
        permissions=["geolocation"],
        java_script_enabled=True,
        extra_http_headers={
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    stealth = Stealth()
    await stealth.apply_stealth_async(context)

    log.info(
        "browser_context_created",
        user_agent=user_agent,
        viewport=f"{viewport['width']}x{viewport['height']}",
    )

    await _load_cookies(context)

    if warm_up:
        await _warm_up(context)

    try:
        yield context
    finally:
        await _save_cookies(context)
        await context.close()
        await browser.close()


@asynccontextmanager
async def new_page(context: BrowserContext) -> AsyncGenerator[Page, None]:
    """Open a page with stealth + response-status logging."""
    page = await context.new_page()

    async def _on_response(response: Response) -> None:
        if response.request.resource_type == "document":
            level = "warning" if response.status in (429, 403, 503) else "info"
            getattr(log, level)(
                "page_response",
                status=response.status,
                url=response.url,
            )

    page.on("response", _on_response)

    try:
        yield page
    finally:
        await page.close()