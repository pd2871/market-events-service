"""Integration tests for the REST API endpoints."""

import uuid
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.models import MarketEvent


class TestHealthEndpoint:
    @pytest.mark.asyncio
    async def test_health_ok(self, client):
        response = await client.get("/api/v1/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] in ("ok", "degraded")
        assert "database" in data
        assert "redis" in data


class TestListEventsEndpoint:
    @pytest.mark.asyncio
    async def test_empty_database_returns_empty_list(self, client):
        response = await client.get("/api/v1/events")
        assert response.status_code == 200
        data = response.json()
        assert data["data"] == []
        assert data["total"] == 0
        assert data["limit"] == 50
        assert data["offset"] == 0
        assert data["has_more"] is False

    @pytest.mark.asyncio
    async def test_x_cache_miss_header(self, client):
        response = await client.get("/api/v1/events")
        assert response.status_code == 200
        assert response.headers.get("x-cache") == "MISS"

    @pytest.mark.asyncio
    async def test_returns_events(self, client, db_session):
        event = MarketEvent(
            id=uuid.uuid4(),
            symbol="AAPL",
            event_type="earnings",
            event_date=date(2026, 3, 15),
            title="AAPL Q1 2026 Earnings",
            details={"eps_estimate": 2.5},
            provider_event_ids=["pa-001"],
        )
        db_session.add(event)
        await db_session.commit()

        response = await client.get("/api/v1/events")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert len(data["data"]) == 1
        assert data["data"][0]["symbol"] == "AAPL"
        assert data["data"][0]["event_type"] == "earnings"

    @pytest.mark.asyncio
    async def test_filter_by_symbol(self, client, db_session):
        for symbol in ["AAPL", "MSFT"]:
            db_session.add(
                MarketEvent(
                    id=uuid.uuid4(),
                    symbol=symbol,
                    event_type="earnings",
                    event_date=date(2026, 3, 15),
                    title=f"{symbol} Earnings",
                    details={},
                    provider_event_ids=[],
                )
            )
        await db_session.commit()

        response = await client.get("/api/v1/events?symbols=AAPL")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["data"][0]["symbol"] == "AAPL"

    @pytest.mark.asyncio
    async def test_filter_by_event_type(self, client, db_session):
        for etype in ["earnings", "dividend"]:
            db_session.add(
                MarketEvent(
                    id=uuid.uuid4(),
                    symbol="AAPL",
                    event_type=etype,
                    event_date=date(2026, 3, 15 + (1 if etype == "dividend" else 0)),
                    title=f"AAPL {etype}",
                    details={},
                    provider_event_ids=[],
                )
            )
        await db_session.commit()

        response = await client.get("/api/v1/events?event_type=dividend")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["data"][0]["event_type"] == "dividend"

    @pytest.mark.asyncio
    async def test_pagination(self, client, db_session):
        for i in range(5):
            db_session.add(
                MarketEvent(
                    id=uuid.uuid4(),
                    symbol="AAPL",
                    event_type="earnings",
                    event_date=date(2026, 3, i + 1),
                    title=f"Event {i}",
                    details={},
                    provider_event_ids=[],
                )
            )
        await db_session.commit()

        response = await client.get("/api/v1/events?limit=2&offset=0")
        data = response.json()
        assert len(data["data"]) == 2
        assert data["total"] == 5
        assert data["has_more"] is True

        response2 = await client.get("/api/v1/events?limit=2&offset=4")
        data2 = response2.json()
        assert len(data2["data"]) == 1
        assert data2["has_more"] is False

    @pytest.mark.asyncio
    async def test_filter_by_date_range(self, client, db_session):
        dates = [date(2026, 3, 1), date(2026, 3, 15), date(2026, 4, 1)]
        for i, d in enumerate(dates):
            db_session.add(
                MarketEvent(
                    id=uuid.uuid4(),
                    symbol="AAPL",
                    event_type="earnings",
                    event_date=d,
                    title=f"Event {i}",
                    details={},
                    provider_event_ids=[],
                )
            )
        await db_session.commit()

        response = await client.get("/api/v1/events?from_date=2026-03-10&to_date=2026-03-20")
        data = response.json()
        assert data["total"] == 1
        assert data["data"][0]["event_date"] == "2026-03-15"


class TestGetEventEndpoint:
    @pytest.mark.asyncio
    async def test_get_existing_event(self, client, db_session):
        event_id = uuid.uuid4()
        event = MarketEvent(
            id=event_id,
            symbol="AAPL",
            event_type="earnings",
            event_date=date(2026, 3, 15),
            title="AAPL Q1 2026 Earnings",
            details={"eps_estimate": 2.5},
            provider_event_ids=["pa-001"],
        )
        db_session.add(event)
        await db_session.commit()

        response = await client.get(f"/api/v1/events/{event_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == str(event_id)
        assert data["symbol"] == "AAPL"

    @pytest.mark.asyncio
    async def test_get_nonexistent_event_returns_404(self, client):
        fake_id = uuid.uuid4()
        response = await client.get(f"/api/v1/events/{fake_id}")
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_get_event_x_cache_header(self, client, db_session):
        event_id = uuid.uuid4()
        db_session.add(
            MarketEvent(
                id=event_id,
                symbol="MSFT",
                event_type="dividend",
                event_date=date(2026, 4, 1),
                title="MSFT Dividend",
                details={},
                provider_event_ids=[],
            )
        )
        await db_session.commit()

        response = await client.get(f"/api/v1/events/{event_id}")
        assert response.headers.get("x-cache") == "MISS"


class TestSyncEndpoint:
    @pytest.mark.asyncio
    async def test_sync_returns_correct_shape(self, client):
        with (
            patch("app.services.sync._fetch_provider_a", new_callable=AsyncMock) as mock_a,
            patch("app.services.sync._fetch_provider_b", new_callable=AsyncMock) as mock_b,
        ):
            mock_a.return_value = ([], None)
            mock_b.return_value = ([], None)

            response = await client.post(
                "/api/v1/events/sync",
                json={"symbols": ["AAPL", "MSFT"], "force": True},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert "symbols_synced" in data
        assert "symbols_skipped" in data
        assert "events_created" in data
        assert "events_updated" in data
        assert "errors" in data

    @pytest.mark.asyncio
    async def test_sync_creates_events_from_provider_a(self, client, db_session):
        raw_events = [
            {
                "event_id": "pa-AAPL-earnings-202603",
                "ticker": "AAPL",
                "type": "earnings",
                "date": "2026-03-15",
                "title": "AAPL Earnings - Mar 2026",
                "details": {"eps_estimate": 2.5},
                "metadata": {"source": "provider_a"},
            }
        ]

        with (
            patch("app.services.sync._fetch_provider_a", new_callable=AsyncMock) as mock_a,
            patch("app.services.sync._fetch_provider_b", new_callable=AsyncMock) as mock_b,
        ):
            mock_a.return_value = (raw_events, None)
            mock_b.return_value = ([], None)

            response = await client.post(
                "/api/v1/events/sync",
                json={"symbols": ["AAPL"], "force": True},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["events_created"] == 1
        assert data["events_updated"] == 0

    @pytest.mark.asyncio
    async def test_sync_skips_cooldown_symbol(self, client, db_session):
        from datetime import timezone
        from app.models import SyncLog

        log = SyncLog(
            symbol="AAPL",
            synced_at=__import__("datetime").datetime.now(tz=timezone.utc),
        )
        db_session.add(log)
        await db_session.commit()

        with (
            patch("app.services.sync._fetch_provider_a", new_callable=AsyncMock) as mock_a,
            patch("app.services.sync._fetch_provider_b", new_callable=AsyncMock) as mock_b,
        ):
            mock_a.return_value = ([], None)
            mock_b.return_value = ([], None)

            response = await client.post(
                "/api/v1/events/sync",
                json={"symbols": ["AAPL"], "force": False},
            )

        assert response.status_code == 200
        data = response.json()
        assert "AAPL" in data["symbols_skipped"]
        mock_a.assert_not_called()

    @pytest.mark.asyncio
    async def test_sync_missing_symbols_field(self, client):
        response = await client.post("/api/v1/events/sync", json={"force": False})
        assert response.status_code == 422
