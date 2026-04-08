"""
/tasks — control-plane endpoints.

A "task" is now a category URL (one browser session scrapes all cards on that
page).  Individual listing URLs are no longer enqueued.
"""

from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel

from app.api.deps import get_repo
from app.core.config import settings
from app.core.logging import get_logger
from app.db.repository import ListingRepository
from app.worker.queue import ScrapeTask, task_queue

log = get_logger(__name__)
router = APIRouter(prefix="/tasks", tags=["tasks"])


class EnqueueRequest(BaseModel):
    category_url: Optional[str] = None   # defaults to settings.CATEGORY_URL
    title: str = "category scrape"


class EnqueueResponse(BaseModel):
    enqueued: bool
    task_id: Optional[str]
    message: str


class QueueStatusResponse(BaseModel):
    queue_length: int


@router.post("/enqueue", response_model=EnqueueResponse)
async def enqueue_category(body: EnqueueRequest) -> EnqueueResponse:
    """Enqueue a category-page scrape session."""
    url  = body.category_url or settings.CATEGORY_URL
    task = ScrapeTask(url=url, title=body.title)
    ok   = await task_queue.enqueue(task)
    return EnqueueResponse(
        enqueued=ok,
        task_id=task.task_id if ok else None,
        message="Enqueued" if ok else "Already processed today",
    )


@router.post("/refresh-category", response_model=EnqueueResponse)
async def refresh_category(
    category_url: Optional[str] = Query(default=None),
) -> EnqueueResponse:
    """Convenience alias — enqueues a fresh category scrape."""
    url  = category_url or settings.CATEGORY_URL
    task = ScrapeTask(url=url, title="category refresh")
    ok   = await task_queue.enqueue(task)
    return EnqueueResponse(
        enqueued=ok,
        task_id=task.task_id if ok else None,
        message="Enqueued" if ok else "Already processed today",
    )


@router.post("/refresh-all")
async def refresh_all(
    repo: ListingRepository = Depends(get_repo),
) -> dict:
    """Re-enqueue a fresh category scrape, clearing the daily-seen set first."""
    await task_queue.clear_daily_seen()
    url  = settings.CATEGORY_URL
    task = ScrapeTask(url=url, title="full refresh")
    await task_queue.enqueue(task)
    return {"message": "Daily-seen cleared, category scrape enqueued", "url": url}


@router.get("/status", response_model=QueueStatusResponse)
async def queue_status() -> QueueStatusResponse:
    return QueueStatusResponse(queue_length=await task_queue.queue_length())