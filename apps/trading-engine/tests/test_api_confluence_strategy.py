from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_confluence_strategy_api_returns_close_confirmed_reference_levels():
    start = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    values = ["100", "101", "100.5", "102", "101.5", "103", "102.5"]
    candles = []
    for index, value in enumerate(values):
        price = Decimal(value)
        candles.append({
            "instrument_id": "NSE:NIFTY:INDEX",
            "interval": "5m",
            "timestamp": (start + timedelta(minutes=5 * index)).isoformat(),
            "open": str(price),
            "high": str(price + 1),
            "low": str(price - 1),
            "close": str(price),
            "volume": 1000,
            "source": "SIMULATED",
        })

    response = client.post("/api/v1/strategies/confluence/signals", json={
        "instrument_id": "NSE:NIFTY:INDEX",
        "interval": "5m",
        "candles": candles,
        "fast_period": 2,
        "slow_period": 4,
        "rsi_period": 3,
        "atr_period": 3,
        "entry_rsi_min": "50",
        "entry_rsi_max": "90",
        "exit_rsi_below": "45",
        "require_vwap_confirmation": True,
    })

    assert response.status_code == 200
    body = response.json()
    assert body["strategy"]["name"] == "EMA_RSI_VWAP_ATR_CONFLUENCE"
    assert any(signal["action"] == "ENTER_LONG" for signal in body["signals"])
    assert "next candle open" in body["execution_policy"]
