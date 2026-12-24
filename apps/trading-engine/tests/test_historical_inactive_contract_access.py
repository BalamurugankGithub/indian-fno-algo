from datetime import datetime, timezone

from app import main
from app.contracts.market_data import CandleInterval


def test_registered_instrument_ids_include_inactive_historical_contracts(monkeypatch):
    class FakeRepository:
        def get_registered_instrument_ids(self, underlyings):
            assert {item.symbol for item in underlyings} >= {"NIFTY", "BANKNIFTY"}
            return {"NSE:NIFTY:INDEX", "inactive-nifty-option"}

    monkeypatch.setattr(main, "PostgresCandleRepository", FakeRepository)
    ids = main._registered_instrument_ids()
    assert "inactive-nifty-option" in ids


def test_historical_candle_read_accepts_registered_inactive_contract(monkeypatch):
    class FakeRepository:
        def get_candles(self, **kwargs):
            assert kwargs["instrument_id"] == "inactive-nifty-option"
            return []

    monkeypatch.setattr(main, "_registered_instrument_ids", lambda: {"inactive-nifty-option"})
    monkeypatch.setattr(main, "PostgresCandleRepository", FakeRepository)
    result = main.get_market_data_candles(
        instrument_id="inactive-nifty-option",
        interval=CandleInterval.FIVE_MINUTES,
        start=datetime(2025, 1, 1, tzinfo=timezone.utc),
        end=datetime(2025, 1, 2, tzinfo=timezone.utc),
    )
    assert result["count"] == 0
    assert result["instrument_id"] == "inactive-nifty-option"


def test_historical_candle_read_still_rejects_unknown_contract(monkeypatch):
    monkeypatch.setattr(main, "_registered_instrument_ids", lambda: set())
    try:
        main.get_market_data_candles(
            instrument_id="unknown-contract",
            interval=CandleInterval.FIVE_MINUTES,
            start=datetime(2025, 1, 1, tzinfo=timezone.utc),
            end=datetime(2025, 1, 2, tzinfo=timezone.utc),
        )
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("Unknown contract must be rejected")
