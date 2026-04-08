"""
/listings  —  CRUD-style read endpoints for the listings table.
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from datetime import datetime

from app.api.deps import get_repo
from app.db.repository import ListingRepository

router = APIRouter(prefix="/listings", tags=["listings"])


# ── Pydantic schemas ─────────────────────────────────────────────────────────

class ListingOut(BaseModel):
    id: int
    url: str
    title: Optional[str]
    phone_number: Optional[str]
    last_fetched_at: Optional[datetime]
    created_at: datetime
    fail_count: int

    model_config = {"from_attributes": True}


class ListingListResponse(BaseModel):
    total: int
    items: list[ListingOut]


# ── Routes ───────────────────────────────────────────────────────────────────

@router.get("/", response_model=ListingListResponse)
async def list_listings(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: ListingRepository = Depends(get_repo),
) -> ListingListResponse:
    """Return paginated listing records."""
    items = await repo.list_all(limit=limit, offset=offset)
    total = await repo.count()
    return ListingListResponse(
        total=total,
        items=[ListingOut.model_validate(i) for i in items],
    )


@router.get("/phones", response_model=list[ListingOut])
async def list_phones(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: ListingRepository = Depends(get_repo),
) -> list[ListingOut]:
    """Return only listings that have a phone number extracted."""
    items = await repo.list_all(limit=limit, offset=offset)
    with_phone = [i for i in items if i.phone_number]
    return [ListingOut.model_validate(i) for i in with_phone]


@router.get("/{listing_id}", response_model=ListingOut)
async def get_listing(
    listing_id: int,
    repo: ListingRepository = Depends(get_repo),
) -> ListingOut:
    items = await repo.list_all(limit=1000)
    for item in items:
        if item.id == listing_id:
            return ListingOut.model_validate(item)
    raise HTTPException(status_code=404, detail="Listing not found")
