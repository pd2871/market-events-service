"""Normalizes provider-specific event formats into a unified schema."""

from datetime import date
from typing import Any

# Canonical event types
EVENT_TYPE_MAP_A: dict[str, str] = {
    "earnings": "earnings",
    "dividend": "dividend",
    "split": "split",
}

EVENT_TYPE_MAP_B: dict[str, str] = {
    "earnings_release": "earnings",
    "dividend_payment": "dividend",
    "stock_split": "split",
    "economic_indicator": "economic",
}


def normalize_provider_a(event: dict[str, Any]) -> dict[str, Any] | None:
    """
    Normalize a Provider A event into the unified format.

    Returns None if the event cannot be mapped (unknown type or invalid date).
    """
    raw_type = event.get("type", "")
    event_type = EVENT_TYPE_MAP_A.get(raw_type)
    if not event_type:
        return None

    date_str = event.get("date", "")
    try:
        event_date = date.fromisoformat(date_str)
    except (ValueError, TypeError):
        return None

    symbol = event.get("ticker", "").upper().strip()
    if not symbol:
        return None

    details: dict[str, Any] = event.get("details") or {}

    return {
        "symbol": symbol,
        "event_type": event_type,
        "event_date": event_date,
        "title": event.get("title", f"{symbol} {event_type.title()}"),
        "details": details,
        "provider_event_id": event.get("event_id", ""),
    }


def normalize_provider_b(event: dict[str, Any]) -> dict[str, Any] | None:
    """
    Normalize a Provider B event into the unified format.

    Returns None if the event cannot be mapped (unknown type or invalid date).
    """
    event_data: dict[str, Any] = event.get("event") or {}
    instrument: dict[str, Any] = event.get("instrument") or {}

    raw_type = event_data.get("category", "")
    event_type = EVENT_TYPE_MAP_B.get(raw_type)
    if not event_type:
        return None

    scheduled_at = event_data.get("scheduled_at", "")
    try:
        event_date = date.fromisoformat(scheduled_at[:10])
    except (ValueError, TypeError, IndexError):
        return None

    symbol = instrument.get("symbol", "").upper().strip()
    if not symbol:
        return None

    # Extract type-specific details from nested structure
    details: dict[str, Any] = {}
    if "earnings_data" in event_data:
        details = dict(event_data["earnings_data"])
    elif "dividend_data" in event_data:
        details = dict(event_data["dividend_data"])
    elif "economic_data" in event_data:
        details = dict(event_data["economic_data"])

    return {
        "symbol": symbol,
        "event_type": event_type,
        "event_date": event_date,
        "title": event_data.get("title", f"{symbol} {event_type.title()}"),
        "details": details,
        "provider_event_id": event.get("id", ""),
    }
