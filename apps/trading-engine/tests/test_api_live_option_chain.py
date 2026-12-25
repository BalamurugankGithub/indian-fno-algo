from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def _contracts():
    rows = []
    for strike in (90, 95, 100, 105, 110):
        for side in ("CE", "PE"):
            rows.append({
                "instrument_id": f"NSE:NIFTY:{strike}:{side}",
                "trading_symbol": f"NIFTY-{strike}-{side}",
                "underlying_symbol": "NIFTY",
                "expiry_date": "2027-01-01",
                "strike_price": Decimal(str(strike)),
                "option_type": side,
                "lot_size": 65,
            })
    return rows


class FakeRepository:
    def list_contracts(self, **kwargs):
        assert kwargs["underlying"] == "NIFTY"
        assert kwargs["expiry"] == "2027-01-01"
        assert kwargs["instrument_type"] == "OPTION"
        return _contracts()


class FakeRunner:
    def __init__(self):
        self.ids = set()
        self.tick_time = datetime.now(timezone.utc).isoformat()

    def status(self):
        return {"status": "CONNECTED"}

    def latest_ticks(self):
        return [
            {
                "instrument_id": "NSE:NIFTY:INDEX",
                "last_price": "100.00",
                "received_at": self.tick_time,
                "timestamp": self.tick_time,
            },
            {
                "instrument_id": "NSE:NIFTY:100:CE",
                "last_price": "12.50",
                "bid_price": "12.40",
                "ask_price": "12.60",
                "cumulative_volume": 1000,
                "open_interest": 5000,
                "received_at": self.tick_time,
            },
        ]

    def set_option_chain_instruments(self, instrument_ids):
        self.ids = set(instrument_ids)
        return sorted(self.ids)

    @property
    def option_chain_instrument_ids(self):
        return set(self.ids)


def _configure(monkeypatch):
    runner = FakeRunner()
    monkeypatch.setattr(
        "app.main.get_enabled_underlyings",
        lambda: [SimpleNamespace(symbol="NIFTY", exchange="NSE")],
    )
    monkeypatch.setattr("app.main.PostgresCandleRepository", lambda: FakeRepository())
    monkeypatch.setattr(app.state, "dhan_feed_runner", runner, raising=False)
    return runner


def test_live_option_chain_subscribes_only_nearest_strikes_from_live_index(monkeypatch):
    runner = _configure(monkeypatch)
    response = client.post(
        "/api/v1/market-data/option-chain/subscribe",
        json={"underlying": "NIFTY", "expiry_date": "2027-01-01", "strikes_each_side": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "SUBSCRIBED"
    assert body["spot_price"] == "100.00"
    assert body["strike_count"] == 3
    assert body["subscribed_contracts"] == 6
    assert len(runner.ids) == 6
    assert "NSE:NIFTY:90:CE" not in runner.ids
    assert "NSE:NIFTY:110:PE" not in runner.ids
    assert body["live_order_execution"] == "DISABLED"


def test_live_option_chain_refuses_stale_index_quote(monkeypatch):
    runner = _configure(monkeypatch)
    runner.tick_time = "2020-01-01T00:00:00+00:00"
    response = client.post(
        "/api/v1/market-data/option-chain/subscribe",
        json={"underlying": "NIFTY", "expiry_date": "2027-01-01", "strikes_each_side": 1},
    )

    assert response.status_code == 409
    assert "stale" in response.json()["detail"].lower()
    assert runner.ids == set()


def test_live_option_chain_snapshot_contains_only_subscribed_contracts(monkeypatch):
    runner = _configure(monkeypatch)
    runner.ids = {"NSE:NIFTY:100:CE", "NSE:NIFTY:100:PE"}
    response = client.get(
        "/api/v1/market-data/option-chain",
        params={"underlying": "NIFTY", "expiry_date": "2027-01-01"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["subscribed_contracts"] == 2
    assert len(body["strikes"]) == 1
    assert body["strikes"][0]["strike_price"] == "100"
    assert body["strikes"][0]["CE"]["ltp"] == "12.50"
    assert body["strikes"][0]["PE"] is not None
