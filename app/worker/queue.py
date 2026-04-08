"""
Simple Redis-backed task queue.

Design:
  • LPUSH  → enqueue  (producer side)
  • BRPOP  → dequeue  (worker side, blocking pop with timeout)
  • A Redis Set (DAILY_SEEN_KEY) deduplicates within a calendar day.

Task payload (JSON-serialised ScrapeTask):
  {
    "task_id":   "<uuid>",
    "url":       "https://www.avito.ru/...",
    "title":     "...",
    "attempt":   0,        # incremented on retry
    "enqueued_at": "ISO8601"
  }
"""

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.core.redis import get_redis

log = get_logger(__name__)


@dataclass
class ScrapeTask:
    url: str
    title: str
    task_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    attempt: int = 0
    enqueued_at: str = field(
        default_factory=lambda: datetime.now(tz=timezone.utc).isoformat()
    )

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> "ScrapeTask":
        return cls(**json.loads(raw))


class TaskQueue:
    """Thin façade over Redis operations."""

    def __init__(self) -> None:
        self._key = settings.QUEUE_KEY
        self._seen_key = settings.DAILY_SEEN_KEY

    # ── Producer ─────────────────────────────────────────────────────────────

    async def enqueue(self, task: ScrapeTask) -> bool:
        """
        Push a task onto the queue.
        Returns False (and skips) if the URL was already processed today.
        """
        r = await get_redis()

        already_seen = await r.sismember(self._seen_key, task.url)
        if already_seen:
            log.debug("task_skipped_already_seen_today", url=task.url)
            return False

        await r.lpush(self._key, task.to_json())
        log.debug("task_enqueued", task_id=task.task_id, url=task.url, attempt=task.attempt)
        return True

    async def enqueue_many(self, tasks: list[ScrapeTask]) -> int:
        """Bulk enqueue; returns count of actually enqueued tasks."""
        enqueued = 0
        for task in tasks:
            if await self.enqueue(task):
                enqueued += 1
        return enqueued

    async def requeue_with_delay(self, task: ScrapeTask, delay_seconds: float = 0) -> None:
        """Re-push a task (for retries).  delay_seconds is handled by caller sleep."""
        task.attempt += 1
        await self.enqueue(task)

    # ── Consumer ─────────────────────────────────────────────────────────────

    async def dequeue(self, timeout: int = 5) -> Optional[ScrapeTask]:
        """
        Blocking pop.  Returns None on timeout (allows caller to check shutdown).
        timeout=0 would block forever.
        """
        r = await get_redis()
        result = await r.brpop(self._key, timeout=timeout)
        if result is None:
            return None
        _, raw = result
        try:
            return ScrapeTask.from_json(raw)
        except Exception as exc:
            log.error("task_deserialise_failed", raw=raw, error=str(exc))
            return None

    # ── Book-keeping ─────────────────────────────────────────────────────────

    async def mark_seen_today(self, url: str) -> None:
        """Record that this URL was processed today (expires at midnight UTC)."""
        r = await get_redis()
        await r.sadd(self._seen_key, url)

        # Calculate seconds until next midnight UTC for TTL
        now = datetime.now(tz=timezone.utc)
        tomorrow_midnight = now.replace(
            hour=0, minute=0, second=0, microsecond=0
        ).replace(day=now.day + 1)
        ttl = int((tomorrow_midnight - now).total_seconds())
        await r.expireat(self._seen_key, int(tomorrow_midnight.timestamp()))

    async def queue_length(self) -> int:
        r = await get_redis()
        return await r.llen(self._key)

    async def clear_daily_seen(self) -> None:
        """Called by the scheduler at the start of each day."""
        r = await get_redis()
        await r.delete(self._seen_key)
        log.info("daily_seen_cleared")


# Module-level singleton — import this everywhere
task_queue = TaskQueue()
