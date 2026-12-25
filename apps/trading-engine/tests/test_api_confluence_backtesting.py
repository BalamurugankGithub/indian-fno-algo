from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_confluence_backtest_api_returns_trade_metrics():
    start = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    values = [
        "100", "101", "100.5", "102", "101.5", "103",
        "102.5", "104", "103.5", "105", "90", "89",
    ]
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

    response = client.post("/api/v1/backtests/confluence/run", json={
        "strategy": {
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
            "target_atr_multiple": "20",
        },
        "starting_capital": "100000",
        "quantity": 10,
        "costs": {"brokerage_per_order": "1", "slippage_bps": "10"},
    })

    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["trade_count"] == 1
    assert body["trades"][0]["entry_timestamp"] > body["trades"][0]["entry_signal_timestamp"]
    assert body["execution_assumptions"]["execution_mode"] == "BACKTEST_ONLY"
