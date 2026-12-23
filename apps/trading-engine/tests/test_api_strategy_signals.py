from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_signal_endpoint_returns_close_confirmed_signals():
    start = datetime(2026, 1, 1, 3, 45, tzinfo=timezone.utc)
    values = ["10", "9", "8", "9", "11", "12", "11", "8", "7"]
    candles = []
    for i, value in enumerate(values):
        price = Decimal(value)
        candles.append({
            "instrument_id": "NSE:NIFTY:INDEX",
            "interval": "5m",
            "timestamp": (start + timedelta(minutes=5 * i)).isoformat(),
            "open": str(price),
            "high": str(price + 1),
            "low": str(price - 1),
            "close": str(price),
            "volume": 1000,
            "source": "SIMULATED",
        })
    response = client.post("/api/v1/strategies/ema-crossover/signals", json={
        "instrument_id": "NSE:NIFTY:INDEX",
        "interval": "5m",
        "candles": candles,
        "fast_period": 2,
        "slow_period": 3,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["strategy"]["name"] == "EMA_CROSSOVER"
    assert any(item["action"] == "ENTER_LONG" for item in body["signals"])
    assert any(item["action"] == "EXIT_LONG" for item in body["signals"])


def test_signal_endpoint_rejects_mixed_instrument_series():
    response = client.post("/api/v1/strategies/ema-crossover/signals", json={
        "instrument_id": "NSE:NIFTY:INDEX",
        "interval": "5m",
        "candles": [{
            "instrument_id": "NSE:BANKNIFTY:INDEX",
            "interval": "5m",
            "timestamp": "2026-01-01T03:45:00Z",
            "open": "10", "high": "11", "low": "9", "close": "10",
            "volume": 100, "source": "SIMULATED",
        }] * 3,
        "fast_period": 2,
        "slow_period": 3,
    })
    assert response.status_code == 422
