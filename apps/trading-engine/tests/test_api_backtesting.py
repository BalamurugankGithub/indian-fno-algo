from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app
from app.contracts.market_data import Candle

client = TestClient(app)


def test_backtest_endpoint_validates_and_runs_with_supplied_candles(monkeypatch):
    start = datetime(2026, 1, 1, 3, 45, tzinfo=timezone.utc)
    candles = []
    for index, value in enumerate([10, 9, 8, 9, 11, 12, 11, 8, 7]):
        price = Decimal(value)
        candles.append(Candle(
            instrument_id="NSE:NIFTY:INDEX", interval="5m",
            timestamp=start + timedelta(minutes=5 * index),
            open=price, high=price + 1, low=price - 1, close=price,
            volume=100, source="SIMULATED",
        ))
    monkeypatch.setattr("app.main.PostgresCandleRepository.get_candles", lambda *args, **kwargs: candles)
    response = client.post("/api/v1/backtests/run", json={
        "instrument_id": "NSE:NIFTY:INDEX",
        "interval": "5m",
        "start": "2026-01-01T00:00:00Z",
        "end": "2026-01-02T00:00:00Z",
        "starting_capital": "100000",
        "strategy": {"fast_period": 2, "slow_period": 3},
    })
    assert response.status_code == 200
    assert response.json()["summary"]["trade_count"] >= 1


def test_backtest_endpoint_rejects_disabled_underlying():
    response = client.post("/api/v1/backtests/run", json={
        "instrument_id": "BSE:SENSEX:INDEX",
        "interval": "5m",
        "start": "2026-01-01T00:00:00Z",
        "end": "2026-01-02T00:00:00Z",
        "starting_capital": "100000",
    })
    assert response.status_code == 404
