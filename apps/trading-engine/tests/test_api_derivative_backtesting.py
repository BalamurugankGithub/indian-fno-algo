from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app
from app.contracts.market_data import Candle, Instrument

client = TestClient(app)


def contract():
    return Instrument(
        instrument_id="NSE:NIFTY:2026-01-29:25000:CE",
        exchange="NSE",
        segment="DERIVATIVES",
        instrument_type="OPTION",
        trading_symbol="NIFTY26JAN25000CE",
        underlying_symbol="NIFTY",
        expiry_date=date(2026, 1, 29),
        strike_price=Decimal("25000"),
        option_type="CE",
        lot_size=75,
        tick_size=Decimal("0.05"),
        is_active=True,
    )


def candles():
    start = datetime(2026, 1, 1, 3, 45, tzinfo=timezone.utc)
    result = []
    for i, value in enumerate([10, 9, 8, 9, 11, 12, 11, 8, 7]):
        price = Decimal(value)
        result.append(Candle(
            instrument_id=contract().instrument_id,
            interval="5m",
            timestamp=start + timedelta(minutes=i * 5),
            open=price,
            high=price + 1,
            low=price - 1,
            close=price,
            volume=1000,
            source="SIMULATED",
        ))
    return result


def payload():
    return {
        "contract_id": contract().instrument_id,
        "interval": "5m",
        "start": "2026-01-01T00:00:00Z",
        "end": "2026-01-02T00:00:00Z",
        "starting_capital": "500000",
        "lots": 2,
        "fast_period": 2,
        "slow_period": 3,
    }


def test_derivative_backtest_endpoint_uses_registered_contract(monkeypatch):
    monkeypatch.setattr("app.main.PostgresCandleRepository.get_contract", lambda *args, **kwargs: contract())
    monkeypatch.setattr("app.main.PostgresCandleRepository.get_candles", lambda *args, **kwargs: candles())
    response = client.post("/api/v1/backtests/derivatives/run", json=payload())
    assert response.status_code == 200
    body = response.json()
    assert body["contract"]["lot_size"] == 75
    assert body["strategy"]["quantity"] == 150


def test_derivative_backtest_endpoint_rejects_range_after_expiry(monkeypatch):
    monkeypatch.setattr("app.main.PostgresCandleRepository.get_contract", lambda *args, **kwargs: contract())
    body = payload()
    body["end"] = "2026-02-01T00:00:00Z"
    response = client.post("/api/v1/backtests/derivatives/run", json=body)
    assert response.status_code == 422
    assert "expiry day" in response.json()["detail"]


def test_derivative_backtest_endpoint_rejects_unknown_contract(monkeypatch):
    monkeypatch.setattr("app.main.PostgresCandleRepository.get_contract", lambda *args, **kwargs: None)
    response = client.post("/api/v1/backtests/derivatives/run", json=payload())
    assert response.status_code == 404



def test_derivative_backtest_endpoint_allows_registered_inactive_contract(monkeypatch):
    inactive = contract().model_copy(update={"is_active": False})
    monkeypatch.setattr("app.main.PostgresCandleRepository.get_contract", lambda *args, **kwargs: inactive)
    monkeypatch.setattr("app.main.PostgresCandleRepository.get_candles", lambda *args, **kwargs: candles())
    response = client.post("/api/v1/backtests/derivatives/run", json=payload())
    assert response.status_code == 200
    assert response.json()["contract"]["instrument_id"] == inactive.instrument_id
