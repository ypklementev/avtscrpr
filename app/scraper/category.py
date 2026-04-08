"""
Category page scraper — single-page, human-like interaction model.

Block / captcha policy:
  If Avito returns a captcha or IP-block page, we capture the state, log
  clearly, and raise AvitoBlockedError.  The worker catches this, marks the
  task as permanently failed, and stops — no retries, no continued hammering
  that would deepen an IP ban.
"""

import asyncio
import base64
import io
import random
import re
from dataclasses import dataclass
from typing import Optional

import pytesseract
from PIL import Image
from playwright.async_api import Page, TimeoutError as PWTimeout, async_playwright

from app.core.config import settings
from app.core.logging import get_logger
from app.scraper.browser import browser_context, new_page
from app.scraper.debug import capture

log = get_logger(__name__)

MAX_CLICKS_PER_IP = 2

ITEM_CARD_SELECTOR = '[data-marker="item"]'
PHONE_BTN_SELECTOR = 'button[data-marker^="item-phone-button"]'
PHONE_IMG_SELECTOR = 'img[data-marker="phone-image"]'

CAPTCHA_SELECTORS = [
    "iframe[src*='hcaptcha.com']",
    "iframe[src*='recaptcha']",
    "[class*='captcha']",
    "[id*='captcha']",
]

_PHONE_RE = re.compile(r"[\+7|8][\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}")


class AvitoBlockedError(RuntimeError):
    """Raised when Avito serves a captcha or IP-block page."""


@dataclass
class ScrapedItem:
    url: str
    title: str
    phone: Optional[str]


# ── Main entry point ──────────────────────────────────────────────────────────

async def scrape_category_with_phones(
    category_url: Optional[str] = None,
) -> list[ScrapedItem]:
    url = category_url or settings.CATEGORY_URL
    results: list[ScrapedItem] = []

    async with async_playwright() as pw:
        async with browser_context(pw, warm_up=True) as ctx:
            async with new_page(ctx) as page:
                log.info("category_navigate", url=url)
                await page.goto(url, wait_until="domcontentloaded",
                                timeout=settings.TASK_TIMEOUT_SECONDS * 1000)
                await page.wait_for_selector("body")
                await asyncio.sleep(3)

                await capture(page, "category_loaded")
                await _assert_not_blocked(page)

                items = await wait_for_items(page)
                if not items:
                    log.warning("category_no_items_found")
                    return results

                log.info("category_items_found", count=len(items))
                clicks = 0

                for i, item in enumerate(items):
                    if clicks >= MAX_CLICKS_PER_IP:
                        log.info("category_click_limit_reached", limit=MAX_CLICKS_PER_IP)
                        break

                    # Check for block before each interaction
                    await _assert_not_blocked(page)

                    scraped = await process_item(page, item, index=i)
                    if scraped is not None:
                        results.append(scraped)
                        if scraped.phone:
                            clicks += 1

                    await asyncio.sleep(random.uniform(3.0, 6.0))

    log.info("category_scrape_complete", total=len(results),
             with_phone=sum(1 for r in results if r.phone))
    return results


# ── Block detection ───────────────────────────────────────────────────────────

async def is_blocked(page: Page) -> Optional[str]:
    """Return a reason string if blocked, None if clean."""
    for sel in CAPTCHA_SELECTORS:
        try:
            if await page.query_selector(sel):
                return f"captcha selector matched: {sel}"
        except Exception:
            pass
    try:
        title = await page.title()
        if any(w in title.lower() for w in ("captcha", "робот", "robot", "доступ")):
            return f"block title: {title}"
    except Exception:
        pass
    return None


async def _assert_not_blocked(page: Page) -> None:
    """Raise AvitoBlockedError immediately if the page looks blocked."""
    reason = await is_blocked(page)
    if reason:
        await capture(page, "BLOCKED")
        log.error(
            "captcha_block_detected",
            reason=reason,
            action="stopping — do not retry to avoid deepening IP ban",
        )
        raise AvitoBlockedError(reason)


# ── Per-item processing ───────────────────────────────────────────────────────

async def process_item(page: Page, item, index: int) -> Optional[ScrapedItem]:
    try:
        title = await _get_title(item)
        url   = await _get_url(item)
        log.info("item_process", index=index, title=title, url=url)

        btn = await _wait_for_button(item)
        if btn is None:
            log.warning("item_no_phone_button", index=index)
            return ScrapedItem(url=url, title=title, phone=None)

        await page.mouse.move(random.randint(200, 800), random.randint(200, 800))
        await asyncio.sleep(random.uniform(0.5, 1.2))
        await btn.scroll_into_view_if_needed()
        await btn.hover()
        await asyncio.sleep(random.uniform(0.3, 0.8))

        existing_count = len(await page.query_selector_all(PHONE_IMG_SELECTOR))

        if not await _safe_click(btn):
            log.warning("item_click_failed", index=index)
            return ScrapedItem(url=url, title=title, phone=None)

        log.debug("item_phone_btn_clicked", index=index)
        await asyncio.sleep(2)

        img = await wait_for_new_phone_image(page, existing_count)
        await capture(page, f"item{index}_after_click")

        if img is None:
            log.warning("item_phone_image_not_found", index=index)
            return ScrapedItem(url=url, title=title, phone=None)

        src   = await img.get_attribute("src")
        phone = _ocr_phone_image(src) if src else None

        if phone:
            log.info("item_phone_extracted", index=index, phone=phone)
        else:
            log.warning("item_ocr_failed", index=index)

        return ScrapedItem(url=url, title=title, phone=phone)

    except AvitoBlockedError:
        raise  # propagate — stops the whole session
    except Exception as exc:
        log.error("item_process_error", index=index, error=str(exc))
        return None


# ── Polling helpers ───────────────────────────────────────────────────────────

async def wait_for_items(page: Page, timeout: int = 60) -> list:
    for i in range(timeout):
        items = await page.query_selector_all(ITEM_CARD_SELECTOR)
        if items:
            log.info("items_appeared", after_seconds=i, count=len(items))
            return items
        log.debug("items_waiting", seconds=i)
        await asyncio.sleep(1)
    log.error("items_wait_timeout", timeout=timeout)
    return []


async def wait_for_new_phone_image(page: Page, existing_count: int,
                                   retries: int = 5, delay: float = 2.0):
    for i in range(retries):
        imgs = await page.query_selector_all(PHONE_IMG_SELECTOR)
        if len(imgs) > existing_count:
            log.debug("new_phone_image_found", attempt=i + 1)
            return imgs[-1]
        log.debug("new_phone_image_waiting", attempt=i + 1,
                  current=len(imgs), need=existing_count + 1)
        await asyncio.sleep(delay)
    return None


async def _wait_for_button(item, retries: int = 6, delay: float = 2.0):
    for i in range(retries):
        btn = await item.query_selector(PHONE_BTN_SELECTOR)
        if btn:
            return btn
        await asyncio.sleep(delay)
    return None


async def _safe_click(btn, retries: int = 3) -> bool:
    for i in range(retries):
        try:
            await btn.scroll_into_view_if_needed()
            await asyncio.sleep(0.5)
            await btn.click()
            return True
        except Exception as exc:
            log.debug("click_retry", attempt=i + 1, error=str(exc))
            await asyncio.sleep(2)
    return False


async def _get_title(item) -> str:
    try:
        el = await item.query_selector('[data-marker="item-title"]')
        return (await el.inner_text()).strip() if el else ""
    except Exception:
        return ""


async def _get_url(item) -> str:
    try:
        el = await item.query_selector('[data-marker="item-title"]')
        if el:
            href = await el.get_attribute("href") or ""
            return href if href.startswith("http") else f"https://www.avito.ru{href}"
    except Exception:
        pass
    return ""


# ── OCR pipeline ──────────────────────────────────────────────────────────────

def _ocr_phone_image(src: str) -> Optional[str]:
    try:
        if not src.startswith("data:image"):
            return None
        b64    = src.split(",", 1)[1]
        image  = Image.open(io.BytesIO(base64.b64decode(b64)))
        w, h   = image.size
        image  = image.resize((w * 3, h * 3), Image.LANCZOS)
        config = "--psm 7 -c tessedit_char_whitelist=0123456789+()- "
        raw    = pytesseract.image_to_string(image, config=config).strip()
        log.debug("ocr_raw", raw=raw)
        m = _PHONE_RE.search(raw)
        if m:
            return _clean_phone(m.group())
        digits = re.sub(r"\D", "", raw)
        if len(digits) >= 10:
            return _clean_phone(digits)
        return None
    except Exception as exc:
        log.error("ocr_error", error=str(exc))
        return None


def _clean_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    return f"+{digits}" if len(digits) == 11 else raw.strip()