"""
Daily scheduler.

Jobs:
  1. 00:05 UTC — clear the "daily seen" Redis set so all URLs become eligible.
  2. 00:10 UTC — re-enqueue every listing whose phone hasn't been fetched today.

Uses APScheduler in async mode (AsyncIOScheduler).
"""

from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.logging import get_logger
from app.db.repository import ListingRepository
from app.db.session import get_session
from app.worker.queue import ScrapeTask, task_queue

log = get_logger(__name__)


async def _clear_daily_seen() -> None:
    """Reset the deduplication set so all URLs can be re-processed today."""
    await task_queue.clear_daily_seen()
    log.info("scheduler_daily_seen_cleared")


async def _reenqueue_stale_listings() -> None:
    """
    Find all listings not yet fetched today and push them onto the queue.
    'Not fetched today' means last_fetched_at < midnight UTC today.
    """
    today_start = datetime.now(tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    async with get_session() as session:
        repo = ListingRepository(session)
        stale = await repo.list_stale(before=today_start)

    log.info("scheduler_reenqueue_start", stale_count=len(stale))

    tasks = [ScrapeTask(url=listing.url, title=listing.title or "") for listing in stale]
    enqueued = await task_queue.enqueue_many(tasks)

    log.info("scheduler_reenqueue_done", enqueued=enqueued)


def create_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")

    # Clear the seen-today set just after midnight
    scheduler.add_job(
        _clear_daily_seen,
        trigger=CronTrigger(hour=0, minute=5),
        id="clear_daily_seen",
        replace_existing=True,
    )

    # Re-enqueue stale listings 5 minutes later
    scheduler.add_job(
        _reenqueue_stale_listings,
        trigger=CronTrigger(hour=0, minute=10),
        id="reenqueue_stale",
        replace_existing=True,
    )

    return scheduler
