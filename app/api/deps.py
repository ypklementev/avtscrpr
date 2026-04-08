"""
FastAPI dependency providers.

Usage:
    from app.api.deps import get_repo

    @router.get("/listings")
    async def list_listings(repo: ListingRepository = Depends(get_repo)):
        ...
"""

from typing import AsyncGenerator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import ListingRepository
from app.db.session import AsyncSessionLocal


async def _get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_repo(
    session: AsyncSession = Depends(_get_db_session),
) -> ListingRepository:
    return ListingRepository(session)
