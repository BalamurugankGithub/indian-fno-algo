from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_confluence_walk_forward_api_returns_out_of_sample_folds():
    start = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    candles = []
    for index in range(90):
        price = Decimal("100") + Decimal(index) * Decimal("0.2") + Decimal((index % 5) - 2) * Decimal("0.15")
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
    parameters = [
        {
            "fast_period": fast, "slow_period": slow,
            "entry_rsi_min": "45", "entry_rsi_max": "100",
            "exit_rsi_below": "40", "stop_atr_multiple": "1.5",
            "target_atr_multiple": "3",
        }
        for fast, slow in [(2, 4), (3, 5)]
    ]
    response = client.post("/api/v1/backtests/confluence/walk-forward", json={
        "strategy": {
            "instrument_id": "NSE:NIFTY:INDEX",
            "interval": "5m",
            "candles": candles,
            "fast_period": 2, "slow_period": 4,
            "rsi_period": 3, "atr_period": 3,
            "entry_rsi_min": "45", "entry_rsi_max": "100",
            "exit_rsi_below": "40",
        },
        "training_bars": 50,
        "testing_bars": 20,
        "step_bars": 20,
        "parameter_sets": parameters,
        "starting_capital": "1000000",
        "quantity": 1,
    })

    assert response.status_code == 200
    body = response.json()
    assert body["fold_count"] == 2
    assert body["out_of_sample_summary"]["capital_resets_each_fold"] is True
