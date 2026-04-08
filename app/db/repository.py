"""
Repository layer: all database reads and writes live here.
Services and workers import this module — never raw SQLAlchemy outside db/.
"""

from datetime import datetime, timezone
from typing import Optional, Sequence

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Listing


class ListingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    # ── Write ────────────────────────────────────────────────────────────────

    async def upsert(self, url: str, title: Optional[str]) -> Listing:
        """
        Insert a new listing or ignore if the URL already exists.
        Returns the listing (existing or newly created).
        """
        stmt = (
            pg_insert(Listing)
            .values(url=url, title=title)
            .on_conflict_do_nothing(index_elements=["url"])
            .returning(Listing)
        )
        result = await self._s.execute(stmt)
        row = result.fetchone()
        if row:
            return row[0]
        # Already existed — fetch it
        return await self.get_by_url(url)  # type: ignore[return-value]

    async def update_phone(
        self,
        url: str,
        phone_number: str,
        fetched_at: Optional[datetime] = None,
    ) -> None:
        ts = fetched_at or datetime.now(tz=timezone.utc)
        stmt = (
            update(Listing)
            .where(Listing.url == url)
            .values(phone_number=phone_number, last_fetched_at=ts, fail_count=0)
        )
        await self._s.execute(stmt)

    async def increment_fail(self, url: str) -> None:
        stmt = (
            update(Listing)
            .where(Listing.url == url)
            .values(fail_count=Listing.fail_count + 1)
        )
        await self._s.execute(stmt)

    # ── Read ─────────────────────────────────────────────────────────────────

    async def get_by_url(self, url: str) -> Optional[Listing]:
        result = await self._s.execute(select(Listing).where(Listing.url == url))
        return result.scalar_one_or_none()

    async def list_all(
        self,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[Listing]:
        result = await self._s.execute(
            select(Listing).order_by(Listing.created_at.desc()).limit(limit).offset(offset)
        )
        return result.scalars().all()

    async def list_stale(self, before: datetime) -> Sequence[Listing]:
        """
        Return listings whose phone was never fetched, or last fetched before *before*.
        Used by the daily scheduler.
        """
        result = await self._s.execute(
            select(Listing).where(
                (Listing.last_fetched_at == None)  # noqa: E711
                | (Listing.last_fetched_at < before)
            )
        )
        return result.scalars().all()

    async def count(self) -> int:
        from sqlalchemy import func
        result = await self._s.execute(select(func.count()).select_from(Listing))
        return result.scalar_one()
