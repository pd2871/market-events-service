import hashlib
import json
import logging
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import cache_get, cache_set
from app.config import settings
from app.database import get_db
from app.schemas import EventsListResponse, MarketEventResponse, SyncRequest, SyncResponse
from app.services import events as events_service
from app.services import sync as sync_service

logger = logging.getLogger(__name__)

router = APIRouter()


def _make_cache_key(
    symbols: list[str] | None,
    event_type: str | None,
    from_date: date | None,
    to_date: date | None,
    limit: int,
    offset: int,
) -> str:
    parts = {
        "symbols": sorted(symbols) if symbols else None,
        "event_type": event_type,
        "from_date": str(from_date) if from_date else None,
        "to_date": str(to_date) if to_date else None,
        "limit": limit,
        "offset": offset,
    }
    key_str = json.dumps(parts, sort_keys=True)
    digest = hashlib.md5(key_str.encode()).hexdigest()
    return f"events:{digest}"


@router.get("/events", response_model=EventsListResponse)
async def list_events(
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    symbols: Annotated[str | None, Query(description="Comma-separated symbols, e.g. AAPL,MSFT")] = None,
    event_type: Annotated[
        str | None,
        Query(description="Filter by type: earnings, dividend, economic, split"),
    ] = None,
    from_date: Annotated[date | None, Query(description="YYYY-MM-DD")] = None,
    to_date: Annotated[date | None, Query(description="YYYY-MM-DD")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EventsListResponse:
    """List market events with optional filtering and pagination."""
    symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] if symbols else None

    cache_key = _make_cache_key(symbol_list, event_type, from_date, to_date, limit, offset)
    cached = await cache_get(cache_key)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return EventsListResponse(**cached)

    result = await events_service.list_events(
        db=db,
        symbols=symbol_list,
        event_type=event_type,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )

    payload = EventsListResponse(
        data=[MarketEventResponse.model_validate(e) for e in result["data"]],
        total=result["total"],
        limit=result["limit"],
        offset=result["offset"],
        has_more=result["has_more"],
    )

    await cache_set(cache_key, payload.model_dump(), ttl=settings.CACHE_TTL)
    response.headers["X-Cache"] = "MISS"
    return payload


@router.get("/events/{event_id}", response_model=MarketEventResponse)
async def get_event(
    event_id: uuid.UUID,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> MarketEventResponse:
    """Get a single market event by its UUID."""
    cache_key = f"events:single:{event_id}"
    cached = await cache_get(cache_key)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return MarketEventResponse(**cached)

    event = await events_service.get_event_by_id(db, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")

    payload = MarketEventResponse.model_validate(event)
    await cache_set(cache_key, payload.model_dump(), ttl=settings.CACHE_TTL)
    response.headers["X-Cache"] = "MISS"
    return payload


@router.post("/events/sync", response_model=SyncResponse)
async def sync_events(
    body: SyncRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SyncResponse:
    """
    Sync market events from all providers for the given symbols.

    - force=false skips symbols synced within the last hour
    - force=true always fetches fresh data
    """
    result = await sync_service.sync_symbols(
        db=db,
        symbols=body.symbols,
        force=body.force,
    )
    return SyncResponse(**result)
