from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def candle(index, close):
    return {
        "instrument_id": "NSE:NIFTY:INDEX",
        "interval": "5m",
        "timestamp": datetime(2026, 12, 23, 9, 15 + index * 5, tzinfo=timezone.utc).isoformat(),
        "open": close, "high": close + 2, "low": close - 2, "close": close,
        "volume": 100, "source": "SIMULATED",
    }


def test_indicator_endpoint_calculates_requested_periods():
    response = client.post("/api/v1/indicators/calculate", json={
        "instrument_id": "NSE:NIFTY:INDEX", "interval": "5m",
        "candles": [candle(0, 100), candle(1, 101), candle(2, 102)],
        "ema_periods": [2], "rsi_period": 2, "atr_period": 2,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert body["candles"][1]["ema"]["2"] == "100.5"
    assert body["candles"][2]["rsi"] == "100"


def test_indicator_endpoint_rejects_mixed_instrument_candles():
    data = candle(0, 100)
    data["instrument_id"] = "NSE:BANKNIFTY:INDEX"
    response = client.post("/api/v1/indicators/calculate", json={
        "instrument_id": "NSE:NIFTY:INDEX", "interval": "5m", "candles": [data],
    })
    assert response.status_code == 422



def test_indicator_endpoint_rejects_duplicate_timestamps():
    first = candle(0, 100)
    duplicate = candle(0, 101)
    response = client.post("/api/v1/indicators/calculate", json={
        "instrument_id": "NSE:NIFTY:INDEX", "interval": "5m",
        "candles": [first, duplicate],
    })
    assert response.status_code == 422


def test_indicator_endpoint_rejects_mixed_intervals():
    first = candle(0, 100)
    second = candle(1, 101)
    second["interval"] = "15m"
    response = client.post("/api/v1/indicators/calculate", json={
        "instrument_id": "NSE:NIFTY:INDEX", "interval": "5m",
        "candles": [first, second],
    })
    assert response.status_code == 422


def test_indicator_endpoint_rejects_duplicate_ema_periods():
    response = client.post("/api/v1/indicators/calculate", json={
        "instrument_id": "NSE:NIFTY:INDEX", "interval": "5m",
        "candles": [candle(0, 100), candle(1, 101)],
        "ema_periods": [9, 9],
    })
    assert response.status_code == 422
