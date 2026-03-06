"""Events query service: reads market events from the database."""

import uuid
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MarketEvent


async def list_events(
    db: AsyncSession,
    symbols: list[str] | None = None,
    event_type: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """
    Query market events with optional filters.

    Returns a dict with 'data' (list of MarketEvent ORM objects), 'total',
    'limit', 'offset', and 'has_more'.
    """
    query = select(MarketEvent)
    count_query = select(func.count()).select_from(MarketEvent)

    if symbols:
        upper_symbols = [s.upper() for s in symbols]
        query = query.where(MarketEvent.symbol.in_(upper_symbols))
        count_query = count_query.where(MarketEvent.symbol.in_(upper_symbols))

    if event_type:
        query = query.where(MarketEvent.event_type == event_type)
        count_query = count_query.where(MarketEvent.event_type == event_type)

    if from_date:
        query = query.where(MarketEvent.event_date >= from_date)
        count_query = count_query.where(MarketEvent.event_date >= from_date)

    if to_date:
        query = query.where(MarketEvent.event_date <= to_date)
        count_query = count_query.where(MarketEvent.event_date <= to_date)

    total_result = await db.execute(count_query)
    total = total_result.scalar_one()

    query = query.order_by(MarketEvent.event_date.asc(), MarketEvent.symbol.asc())
    query = query.limit(limit).offset(offset)

    result = await db.execute(query)
    events = list(result.scalars().all())

    return {
        "data": events,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(events) < total,
    }


async def get_event_by_id(db: AsyncSession, event_id: uuid.UUID) -> MarketEvent | None:
    """Fetch a single event by its UUID."""
    result = await db.execute(select(MarketEvent).where(MarketEvent.id == event_id))
    return result.scalar_one_or_none()
