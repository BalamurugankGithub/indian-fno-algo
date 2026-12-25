from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app import main
from app.contracts.market_data import Instrument


client = TestClient(main.app)
CONTRACT_ID = "NSE:NIFTY:2027-01-28:25000:CE"


def test_confluence_derivative_backtest_api_uses_canonical_lot_size(monkeypatch):
    class FakeRepository:
        def get_contract(self, contract_id):
            assert contract_id == CONTRACT_ID
            return Instrument(
                instrument_id=CONTRACT_ID,
                exchange="NSE",
                segment="DERIVATIVES",
                instrument_type="OPTION",
                trading_symbol="NIFTY27JAN25000CE",
                underlying_symbol="NIFTY",
                expiry_date=date(2027, 1, 28),
                strike_price=Decimal("25000"),
                option_type="CE",
                lot_size=25,
                tick_size=Decimal("0.05"),
                is_active=True,
            )

    monkeypatch.setattr(main, "PostgresCandleRepository", FakeRepository)
    start = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    values = [
        "100", "101", "100.5", "102", "101.5", "103",
        "102.5", "104", "103.5", "105", "90", "89",
    ]
    candles = []
    for index, value in enumerate(values):
        price = Decimal(value)
        candles.append({
            "instrument_id": CONTRACT_ID,
            "interval": "5m",
            "timestamp": (start + timedelta(minutes=5 * index)).isoformat(),
            "open": str(price),
            "high": str(price + 1),
            "low": str(price - 1),
            "close": str(price),
            "volume": 1000,
            "source": "SIMULATED",
        })

    response = client.post("/api/v1/backtests/derivatives/confluence/run", json={
        "contract_id": CONTRACT_ID,
        "strategy": {
            "instrument_id": CONTRACT_ID,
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
        "lots": 2,
    })

    assert response.status_code == 200
    body = response.json()
    assert body["contract"]["lot_size"] == 25
    assert body["strategy"]["quantity"] == 50
    assert body["trades"][0]["quantity"] == 50
