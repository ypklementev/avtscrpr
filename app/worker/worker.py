"""
Async worker. One task = one category-page session.

Error policy:
  - AvitoBlockedError  → log + stop immediately, no retries
  - anything else      → retry up to MAX_RETRIES with backoff
"""

import asyncio
import signal
from datetime import datetime, timezone

from app.core.config import settings
from app.core.logging import get_logger
from app.db.repository import ListingRepository
from app.db.session import get_session
from app.scraper.category import AvitoBlockedError, scrape_category_with_phones
from app.worker.queue import ScrapeTask, task_queue

log = get_logger(__name__)
_shutdown_event = asyncio.Event()


def _install_signal_handlers() -> None:
    loop = asyncio.get_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _shutdown_event.set)


async def process_task(task: ScrapeTask) -> None:
    log.info("task_start", task_id=task.task_id, url=task.url)

    items = await scrape_category_with_phones(category_url=task.url)

    if not items:
        raise ValueError("no_items_scraped")

    async with get_session() as session:
        repo = ListingRepository(session)
        for item in items:
            await repo.upsert(url=item.url, title=item.title)
            if item.phone:
                await repo.update_phone(
                    url=item.url,
                    phone_number=item.phone,
                    fetched_at=datetime.now(tz=timezone.utc),
                )

    await task_queue.mark_seen_today(task.url)
    log.info("task_success", task_id=task.task_id,
             total=len(items), with_phone=sum(1 for i in items if i.phone))


async def _handle_task_with_retry(task: ScrapeTask) -> None:
    for attempt in range(settings.MAX_RETRIES + 1):
        try:
            await process_task(task)
            return

        except AvitoBlockedError as exc:
            # IP is blocked — retrying will only make the ban worse
            log.error(
                "task_blocked_no_retry",
                task_id=task.task_id,
                reason=str(exc),
                action="task dropped, worker continues with next task",
            )
            return  # do NOT retry

        except Exception as exc:
            error_str = str(exc)
            is_rate_limited = "429" in error_str or "rate" in error_str.lower()

            if attempt < settings.MAX_RETRIES:
                backoff = (
                    60 * (settings.BACKOFF_BASE ** attempt)
                    if is_rate_limited
                    else settings.BACKOFF_BASE ** (attempt + 1)
                )
                log.warning("task_retry", task_id=task.task_id,
                            attempt=attempt + 1, backoff_seconds=backoff,
                            error=error_str)
                await asyncio.sleep(backoff)
            else:
                log.error("task_failed_permanently", task_id=task.task_id,
                          error=error_str)
                try:
                    async with get_session() as session:
                        await ListingRepository(session).increment_fail(task.url)
                except Exception:
                    pass


async def run_worker() -> None:
    _install_signal_handlers()
    log.info("worker_started", rate_limit_seconds=settings.RATE_LIMIT_SECONDS)

    while not _shutdown_event.is_set():
        task = await task_queue.dequeue(timeout=5)
        if task is None:
            continue

        await _handle_task_with_retry(task)

        try:
            await asyncio.wait_for(_shutdown_event.wait(),
                                   timeout=settings.RATE_LIMIT_SECONDS)
            break
        except asyncio.TimeoutError:
            pass

    log.info("worker_stopped")


if __name__ == "__main__":
    from app.core.logging import configure_logging
    configure_logging()
    asyncio.run(run_worker())