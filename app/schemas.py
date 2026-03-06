import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class MarketEventResponse(BaseModel):
    id: uuid.UUID
    symbol: str
    event_type: str
    event_date: date
    title: str
    details: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class EventsListResponse(BaseModel):
    data: list[MarketEventResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class SyncRequest(BaseModel):
    symbols: list[str] = Field(..., min_length=1)
    force: bool = False


class SyncResponse(BaseModel):
    status: str
    symbols_synced: list[str]
    symbols_skipped: list[str]
    events_created: int
    events_updated: int
    errors: list[str]


class HealthResponse(BaseModel):
    status: str
    database: str
    redis: str
