"""Sync service: fetches events from providers and upserts into the database."""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import cache_delete_pattern
from app.config import settings
from app.models import MarketEvent, SyncLog
from app.services.normalizer import normalize_provider_a, normalize_provider_b

logger = logging.getLogger(__name__)


async def _get_last_sync(db: AsyncSession, symbol: str) -> datetime | None:
    """Return the most recent sync time for a symbol."""
    result = await db.execute(
        select(SyncLog.synced_at)
        .where(SyncLog.symbol == symbol)
        .order_by(SyncLog.synced_at.desc())
        .limit(1)
    )
    row = result.scalar_one_or_none()
    return row


async def _is_cooldown_active(db: AsyncSession, symbol: str) -> bool:
    """True if this symbol was synced within the cooldown window."""
    last_sync = await _get_last_sync(db, symbol)
    if last_sync is None:
        return False
    # Ensure both datetimes are timezone-aware for comparison
    now = datetime.now(tz=timezone.utc)
    if last_sync.tzinfo is None:
        last_sync = last_sync.replace(tzinfo=timezone.utc)
    return (now - last_sync).total_seconds() < settings.SYNC_COOLDOWN


async def _fetch_provider_a(symbols: list[str]) -> tuple[list[dict[str, Any]], str | None]:
    """Fetch events from Provider A with retry on transient errors."""
    from providers.provider_a import ProviderA, ProviderUnavailableError, RateLimitError

    for attempt in range(3):
        try:
            async with ProviderA(api_key=settings.PROVIDER_A_API_KEY) as provider:
                raw = await provider.fetch_events(symbols, days_ahead=90)
                return raw, None
        except RateLimitError as exc:
            logger.warning("Provider A rate limit hit: %s", exc)
            return [], str(exc)
        except ProviderUnavailableError as exc:
            logger.warning("Provider A unavailable (attempt %d): %s", attempt + 1, exc)
            if attempt < 2:
                await asyncio.sleep(1.0 * (attempt + 1))
            else:
                return [], str(exc)
        except Exception as exc:
            logger.error("Provider A unexpected error: %s", exc)
            return [], str(exc)
    return [], "Max retries exceeded"


async def _fetch_provider_b(symbols: list[str]) -> tuple[list[dict[str, Any]], str | None]:
    """Fetch all paginated events from Provider B with retry on transient errors."""
    from providers.provider_b import ProviderB, ProviderTimeoutError, RateLimitError

    all_events: list[dict[str, Any]] = []

    for attempt in range(3):
        try:
            async with ProviderB(api_key=settings.PROVIDER_B_API_KEY) as provider:
                result = await provider.fetch_events(symbols, days_ahead=90)
                all_events.extend(result["events"])

                # Handle pagination
                max_pages = 20
                page = 1
                while result["pagination"]["has_next"] and page < max_pages:
                    cursor = result["pagination"]["next_cursor"]
                    result = await provider.fetch_events(
                        symbols, days_ahead=90, cursor=cursor
                    )
                    all_events.extend(result["events"])
                    page += 1

            return all_events, None

        except RateLimitError as exc:
            logger.warning("Provider B rate limit hit: %s", exc)
            return [], str(exc)
        except ProviderTimeoutError as exc:
            logger.warning("Provider B timeout (attempt %d): %s", attempt + 1, exc)
            if attempt < 2:
                await asyncio.sleep(2.0 * (attempt + 1))
            else:
                return [], str(exc)
        except Exception as exc:
            logger.error("Provider B unexpected error: %s", exc)
            return [], str(exc)
    return [], "Max retries exceeded"


def _deduplicate_normalized(
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Deduplicate normalized events by (symbol, event_type, event_date).

    When duplicates exist, merge their provider_event_ids and keep the
    richest details (most keys).
    """
    seen: dict[tuple[str, str, Any], dict[str, Any]] = {}

    for event in events:
        key = (event["symbol"], event["event_type"], event["event_date"])
        if key not in seen:
            seen[key] = dict(event)
            seen[key]["provider_event_ids"] = [event["provider_event_id"]]
        else:
            existing = seen[key]
            pid = event["provider_event_id"]
            if pid and pid not in existing["provider_event_ids"]:
                existing["provider_event_ids"].append(pid)
            # Keep details with more keys
            if len(event.get("details", {})) > len(existing.get("details", {})):
                existing["details"] = event["details"]

    return list(seen.values())


async def _upsert_events(
    db: AsyncSession, events: list[dict[str, Any]]
) -> tuple[int, int]:
    """
    Upsert normalized events into the database.

    Returns (created_count, updated_count).
    """
    if not events:
        return 0, 0

    created = 0
    updated = 0

    for event in events:
        # Check if event already exists
        result = await db.execute(
            select(MarketEvent).where(
                MarketEvent.symbol == event["symbol"],
                MarketEvent.event_type == event["event_type"],
                MarketEvent.event_date == event["event_date"],
            )
        )
        existing = result.scalar_one_or_none()

        if existing is None:
            new_event = MarketEvent(
                id=uuid.uuid4(),
                symbol=event["symbol"],
                event_type=event["event_type"],
                event_date=event["event_date"],
                title=event["title"],
                details=event.get("details", {}),
                provider_event_ids=event.get("provider_event_ids", []),
            )
            db.add(new_event)
            created += 1
        else:
            # Merge provider_event_ids
            existing_ids: list[str] = existing.provider_event_ids or []
            new_ids = event.get("provider_event_ids", [])
            merged_ids = list({*existing_ids, *new_ids})
            existing.provider_event_ids = merged_ids

            # Update details if new ones are richer
            existing_details = existing.details or {}
            new_details = event.get("details", {})
            if len(new_details) > len(existing_details):
                existing.details = new_details

            # Update title if current is generic
            if event["title"] and len(event["title"]) > len(existing.title or ""):
                existing.title = event["title"]

            existing.updated_at = datetime.now(tz=timezone.utc)
            updated += 1

    await db.flush()
    return created, updated


async def sync_symbols(
    db: AsyncSession,
    symbols: list[str],
    force: bool = False,
) -> dict[str, Any]:
    """
    Sync events for the given symbols from all providers.

    Args:
        db: Database session
        symbols: List of ticker symbols to sync
        force: If True, bypass the cooldown check

    Returns:
        Dict with sync results
    """
    symbols_synced: list[str] = []
    symbols_skipped: list[str] = []
    errors: list[str] = []
    total_created = 0
    total_updated = 0

    # Partition symbols into synced/skipped based on cooldown
    active_symbols: list[str] = []
    for symbol in symbols:
        upper = symbol.upper().strip()
        if not force and await _is_cooldown_active(db, upper):
            symbols_skipped.append(upper)
        else:
            active_symbols.append(upper)

    if not active_symbols:
        return {
            "status": "completed",
            "symbols_synced": symbols_synced,
            "symbols_skipped": symbols_skipped,
            "events_created": total_created,
            "events_updated": total_updated,
            "errors": errors,
        }

    # Fetch from both providers concurrently
    provider_a_task = asyncio.create_task(_fetch_provider_a(active_symbols))
    provider_b_task = asyncio.create_task(_fetch_provider_b(active_symbols))
    (raw_a, err_a), (raw_b, err_b) = await asyncio.gather(
        provider_a_task, provider_b_task
    )

    if err_a:
        errors.append(f"Provider A: {err_a}")
    if err_b:
        errors.append(f"Provider B: {err_b}")

    # Normalize
    normalized: list[dict[str, Any]] = []
    for event in raw_a:
        n = normalize_provider_a(event)
        if n:
            normalized.append(n)

    for event in raw_b:
        n = normalize_provider_b(event)
        if n:
            normalized.append(n)

    # Deduplicate before upsert
    unique_events = _deduplicate_normalized(normalized)

    # Upsert
    try:
        created, updated = await _upsert_events(db, unique_events)
        total_created += created
        total_updated += updated
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.error("DB upsert failed: %s", exc)
        errors.append(f"Database error: {exc}")

    # Record sync log entries and mark symbols as synced
    for symbol in active_symbols:
        try:
            log = SyncLog(
                symbol=symbol,
                events_created=total_created,
                events_updated=total_updated,
            )
            db.add(log)
        except Exception as exc:
            logger.warning("Could not write sync log for %s: %s", symbol, exc)
        symbols_synced.append(symbol)

    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.error("Sync log commit failed: %s", exc)

    # Invalidate cached event queries since new data was written
    await cache_delete_pattern("events:*")

    return {
        "status": "completed",
        "symbols_synced": symbols_synced,
        "symbols_skipped": symbols_skipped,
        "events_created": total_created,
        "events_updated": total_updated,
        "errors": errors,
    }
