"""Tests for the sync service: deduplication and upsert logic."""

import uuid
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.models import MarketEvent, SyncLog
from app.services.sync import _deduplicate_normalized, _upsert_events, sync_symbols


class TestDeduplicate:
    def test_identical_events_merged(self):
        events = [
            {
                "symbol": "AAPL",
                "event_type": "earnings",
                "event_date": date(2026, 3, 15),
                "title": "AAPL Earnings",
                "details": {"eps": 2.5},
                "provider_event_id": "pa-001",
            },
            {
                "symbol": "AAPL",
                "event_type": "earnings",
                "event_date": date(2026, 3, 15),
                "title": "AAPL - Earnings Release",
                "details": {"eps_consensus": 2.5, "period": "Q1"},
                "provider_event_id": "pb-001",
            },
        ]
        result = _deduplicate_normalized(events)
        assert len(result) == 1
        # Both provider IDs preserved
        assert "pa-001" in result[0]["provider_event_ids"]
        assert "pb-001" in result[0]["provider_event_ids"]
        # Richer details kept (2 keys > 1 key)
        assert len(result[0]["details"]) == 2

    def test_different_symbols_not_merged(self):
        events = [
            {
                "symbol": "AAPL",
                "event_type": "earnings",
                "event_date": date(2026, 3, 15),
                "title": "AAPL Earnings",
                "details": {},
                "provider_event_id": "pa-001",
            },
            {
                "symbol": "MSFT",
                "event_type": "earnings",
                "event_date": date(2026, 3, 15),
                "title": "MSFT Earnings",
                "details": {},
                "provider_event_id": "pa-002",
            },
        ]
        result = _deduplicate_normalized(events)
        assert len(result) == 2

    def test_different_dates_not_merged(self):
        events = [
            {
                "symbol": "AAPL",
                "event_type": "earnings",
                "event_date": date(2026, 3, 15),
                "title": "A",
                "details": {},
                "provider_event_id": "pa-001",
            },
            {
                "symbol": "AAPL",
                "event_type": "earnings",
                "event_date": date(2026, 4, 15),
                "title": "B",
                "details": {},
                "provider_event_id": "pa-002",
            },
        ]
        result = _deduplicate_normalized(events)
        assert len(result) == 2

    def test_same_provider_duplicate_deduplicated(self):
        """Intra-provider duplicates (e.g. Provider A returning same event twice) are deduped."""
        event = {
            "symbol": "AAPL",
            "event_type": "dividend",
            "event_date": date(2026, 4, 1),
            "title": "AAPL Dividend",
            "details": {"amount": 0.5},
            "provider_event_id": "pa-dupe",
        }
        result = _deduplicate_normalized([event, event.copy()])
        assert len(result) == 1


class TestUpsertEvents:
    @pytest.mark.asyncio
    async def test_creates_new_event(self, db_session):
        events = [
            {
                "symbol": "AAPL",
                "event_type": "earnings",
                "event_date": date(2026, 3, 15),
                "title": "AAPL Earnings",
                "details": {"eps": 2.5},
                "provider_event_ids": ["pa-001"],
            }
        ]
        created, updated = await _upsert_events(db_session, events)
        assert created == 1
        assert updated == 0

    @pytest.mark.asyncio
    async def test_updates_existing_event(self, db_session):
        existing = MarketEvent(
            id=uuid.uuid4(),
            symbol="AAPL",
            event_type="earnings",
            event_date=date(2026, 3, 15),
            title="Old Title",
            details={"eps": 2.0},
            provider_event_ids=["pa-001"],
        )
        db_session.add(existing)
        await db_session.commit()

        events = [
            {
                "symbol": "AAPL",
                "event_type": "earnings",
                "event_date": date(2026, 3, 15),
                "title": "Updated AAPL Earnings Title",
                "details": {"eps": 2.5, "revenue": 1e10},
                "provider_event_ids": ["pb-001"],
            }
        ]
        created, updated = await _upsert_events(db_session, events)
        assert created == 0
        assert updated == 1
        await db_session.refresh(existing)
        # Both IDs should be present
        assert "pa-001" in existing.provider_event_ids
        assert "pb-001" in existing.provider_event_ids
        # Richer details adopted
        assert "revenue" in existing.details

    @pytest.mark.asyncio
    async def test_empty_events_list(self, db_session):
        created, updated = await _upsert_events(db_session, [])
        assert created == 0
        assert updated == 0


class TestSyncCooldown:
    @pytest.mark.asyncio
    async def test_skips_recently_synced_symbol(self, db_session):
        # Insert a recent sync log
        log = SyncLog(symbol="AAPL", synced_at=datetime.now(tz=timezone.utc))
        db_session.add(log)
        await db_session.commit()

        with (
            patch("app.services.sync._fetch_provider_a", new_callable=AsyncMock) as mock_a,
            patch("app.services.sync._fetch_provider_b", new_callable=AsyncMock) as mock_b,
        ):
            mock_a.return_value = ([], None)
            mock_b.return_value = ([], None)

            result = await sync_symbols(db_session, symbols=["AAPL"], force=False)

        assert "AAPL" in result["symbols_skipped"]
        assert "AAPL" not in result["symbols_synced"]
        mock_a.assert_not_called()
        mock_b.assert_not_called()

    @pytest.mark.asyncio
    async def test_force_bypasses_cooldown(self, db_session):
        log = SyncLog(symbol="AAPL", synced_at=datetime.now(tz=timezone.utc))
        db_session.add(log)
        await db_session.commit()

        with (
            patch("app.services.sync._fetch_provider_a", new_callable=AsyncMock) as mock_a,
            patch("app.services.sync._fetch_provider_b", new_callable=AsyncMock) as mock_b,
        ):
            mock_a.return_value = ([], None)
            mock_b.return_value = ([], None)

            result = await sync_symbols(db_session, symbols=["AAPL"], force=True)

        assert "AAPL" in result["symbols_synced"]
        assert "AAPL" not in result["symbols_skipped"]

    @pytest.mark.asyncio
    async def test_never_synced_symbol_proceeds(self, db_session):
        with (
            patch("app.services.sync._fetch_provider_a", new_callable=AsyncMock) as mock_a,
            patch("app.services.sync._fetch_provider_b", new_callable=AsyncMock) as mock_b,
        ):
            mock_a.return_value = ([], None)
            mock_b.return_value = ([], None)

            result = await sync_symbols(db_session, symbols=["NVDA"], force=False)

        assert "NVDA" in result["symbols_synced"]
        mock_a.assert_called_once()
        mock_b.assert_called_once()
