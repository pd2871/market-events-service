"""Unit tests for provider data normalization."""

from datetime import date

import pytest

from app.services.normalizer import normalize_provider_a, normalize_provider_b


class TestNormalizeProviderA:
    def test_earnings_event(self):
        raw = {
            "event_id": "pa-AAPL-earnings-202603",
            "ticker": "AAPL",
            "type": "earnings",
            "date": "2026-03-15",
            "title": "AAPL Earnings - Mar 2026",
            "details": {"eps_estimate": 2.5, "fiscal_quarter": "Q1"},
        }
        result = normalize_provider_a(raw)
        assert result is not None
        assert result["symbol"] == "AAPL"
        assert result["event_type"] == "earnings"
        assert result["event_date"] == date(2026, 3, 15)
        assert result["title"] == "AAPL Earnings - Mar 2026"
        assert result["details"]["eps_estimate"] == 2.5
        assert result["provider_event_id"] == "pa-AAPL-earnings-202603"

    def test_dividend_event(self):
        raw = {
            "event_id": "pa-MSFT-dividend-202604",
            "ticker": "MSFT",
            "type": "dividend",
            "date": "2026-04-10",
            "title": "MSFT Dividend - Apr 2026",
            "details": {"amount": 0.75},
        }
        result = normalize_provider_a(raw)
        assert result is not None
        assert result["event_type"] == "dividend"
        assert result["symbol"] == "MSFT"

    def test_split_event(self):
        raw = {
            "event_id": "pa-TSLA-split-202605",
            "ticker": "tsla",
            "type": "split",
            "date": "2026-05-01",
            "title": "TSLA Split",
            "details": {"ratio_from": 3, "ratio_to": 1},
        }
        result = normalize_provider_a(raw)
        assert result is not None
        assert result["event_type"] == "split"
        # Symbols should be uppercased
        assert result["symbol"] == "TSLA"

    def test_unknown_event_type_returns_none(self):
        raw = {"ticker": "AAPL", "type": "unknown_type", "date": "2026-03-15"}
        assert normalize_provider_a(raw) is None

    def test_invalid_date_returns_none(self):
        raw = {"ticker": "AAPL", "type": "earnings", "date": "not-a-date"}
        assert normalize_provider_a(raw) is None

    def test_missing_date_returns_none(self):
        raw = {"ticker": "AAPL", "type": "earnings"}
        assert normalize_provider_a(raw) is None

    def test_missing_symbol_returns_none(self):
        raw = {"ticker": "", "type": "earnings", "date": "2026-03-15"}
        assert normalize_provider_a(raw) is None

    def test_no_details_defaults_to_empty_dict(self):
        raw = {"ticker": "AAPL", "type": "earnings", "date": "2026-03-15", "title": "Test"}
        result = normalize_provider_a(raw)
        assert result is not None
        assert result["details"] == {}


class TestNormalizeProviderB:
    def test_earnings_release(self):
        raw = {
            "id": "pb_AAPL_earnings_release_20260315_1234",
            "instrument": {"symbol": "AAPL", "exchange": "NASDAQ"},
            "event": {
                "category": "earnings_release",
                "scheduled_at": "2026-03-15T09:00:00Z",
                "title": "AAPL - Earnings Release",
                "earnings_data": {"eps_consensus": 2.5, "period": "FY2026Q1"},
            },
            "provider_metadata": {"source": "provider_b"},
        }
        result = normalize_provider_b(raw)
        assert result is not None
        assert result["symbol"] == "AAPL"
        assert result["event_type"] == "earnings"
        assert result["event_date"] == date(2026, 3, 15)
        assert result["details"]["eps_consensus"] == 2.5
        assert result["provider_event_id"] == "pb_AAPL_earnings_release_20260315_1234"

    def test_dividend_payment(self):
        raw = {
            "id": "pb_MSFT_div_20260410",
            "instrument": {"symbol": "msft"},
            "event": {
                "category": "dividend_payment",
                "scheduled_at": "2026-04-10T00:00:00Z",
                "title": "MSFT Dividend Payment",
                "dividend_data": {"amount_per_share": 0.68, "currency": "USD"},
            },
            "provider_metadata": {},
        }
        result = normalize_provider_b(raw)
        assert result is not None
        assert result["event_type"] == "dividend"
        assert result["symbol"] == "MSFT"
        assert result["details"]["currency"] == "USD"

    def test_stock_split(self):
        raw = {
            "id": "pb_TSLA_split_20260501",
            "instrument": {"symbol": "TSLA"},
            "event": {
                "category": "stock_split",
                "scheduled_at": "2026-05-01T00:00:00Z",
                "title": "TSLA Stock Split",
            },
            "provider_metadata": {},
        }
        result = normalize_provider_b(raw)
        assert result is not None
        assert result["event_type"] == "split"

    def test_economic_indicator(self):
        raw = {
            "id": "pb_CPI_20260315",
            "instrument": {"symbol": "CPI"},
            "event": {
                "category": "economic_indicator",
                "scheduled_at": "2026-03-15T13:30:00Z",
                "title": "CPI Release",
                "economic_data": {"indicator_name": "CPI", "forecast_value": 3.1},
            },
            "provider_metadata": {},
        }
        result = normalize_provider_b(raw)
        assert result is not None
        assert result["event_type"] == "economic"
        assert result["details"]["indicator_name"] == "CPI"

    def test_unknown_category_returns_none(self):
        raw = {
            "id": "pb_X",
            "instrument": {"symbol": "AAPL"},
            "event": {"category": "unknown", "scheduled_at": "2026-03-15T00:00:00Z", "title": "X"},
            "provider_metadata": {},
        }
        assert normalize_provider_b(raw) is None

    def test_invalid_date_returns_none(self):
        raw = {
            "id": "pb_X",
            "instrument": {"symbol": "AAPL"},
            "event": {"category": "earnings_release", "scheduled_at": "bad-date", "title": "X"},
            "provider_metadata": {},
        }
        assert normalize_provider_b(raw) is None

    def test_missing_symbol_returns_none(self):
        raw = {
            "id": "pb_X",
            "instrument": {"symbol": ""},
            "event": {"category": "earnings_release", "scheduled_at": "2026-03-15T00:00:00Z", "title": "X"},
            "provider_metadata": {},
        }
        assert normalize_provider_b(raw) is None


class TestNormalizerDeduplication:
    """Test that normalizer output fields enable correct deduplication."""

    def test_same_symbol_type_date_deduplicates(self):
        """Provider A and B events for same real-world event should share key fields."""
        pa_raw = {
            "event_id": "pa-AAPL-earnings-202603",
            "ticker": "AAPL",
            "type": "earnings",
            "date": "2026-03-15",
            "title": "AAPL Earnings - Mar 2026",
            "details": {},
        }
        pb_raw = {
            "id": "pb_AAPL_earnings_20260315_9999",
            "instrument": {"symbol": "AAPL"},
            "event": {
                "category": "earnings_release",
                "scheduled_at": "2026-03-15T09:00:00Z",
                "title": "AAPL - Earnings Release",
            },
            "provider_metadata": {},
        }
        a = normalize_provider_a(pa_raw)
        b = normalize_provider_b(pb_raw)
        assert a is not None and b is not None
        # Both should produce the same dedup key
        assert a["symbol"] == b["symbol"]
        assert a["event_type"] == b["event_type"]
        assert a["event_date"] == b["event_date"]
