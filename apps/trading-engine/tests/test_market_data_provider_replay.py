from datetime import datetime, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.contracts.market_data import Candle, CandleInterval, DataSource
from app.main import app

client = TestClient(app)


def sample_candle(timestamp: str) -> Candle:
    return Candle(
        instrument_id="NSE:NIFTY:INDEX",
        interval=CandleInterval.FIVE_MINUTES,
        timestamp=datetime.fromisoformat(timestamp),
        open=Decimal("100"), high=Decimal("102"),
        low=Decimal("99"), close=Decimal("101"), volume=1000,
        source=DataSource.SIMULATED,
    )


def test_provider_interface_replay_feeds_candles_to_paper_account(monkeypatch):
    candles = [sample_candle("2026-01-05T09:15:00+05:30"), sample_candle("2026-01-05T09:20:00+05:30")]

    class FakeProvider:
        provider_id = "TEST_REPLAY"

        def iter_candles(self, instrument_id, interval, start, end, limit=50000):
            assert instrument_id == "NSE:NIFTY:INDEX"
            assert interval == CandleInterval.FIVE_MINUTES
            yield from candles

    class FakePaperRepository:
        def __init__(self):
            self.seen = []

        def process_candle(self, account_id, candle, enabled_underlyings):
            self.seen.append((account_id, candle.timestamp))
            return {"filled_order_ids": [], "rejected_orders": [], "automatic_exit_order_ids": []}

    fake_repository = FakePaperRepository()
    monkeypatch.setattr("app.main.PostgresCandleReplayProvider", FakeProvider)
    monkeypatch.setattr("app.main.PaperTradingRepository", lambda: fake_repository)
    monkeypatch.setattr("app.main._allowed_instrument_ids", lambda: {"NSE:NIFTY:INDEX"})
    monkeypatch.setattr("app.main.get_enabled_underlyings", lambda: [])

    response = client.post("/api/v1/market-data/replay/paper", json={
        "account_id": "replay-test",
        "instrument_id": "NSE:NIFTY:INDEX",
        "interval": "5m",
        "start": "2026-01-05T09:15:00+05:30",
        "end": "2026-01-05T09:30:00+05:30",
    })

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "REPLAYED"
    assert body["provider"] == "TEST_REPLAY"
    assert body["processed_candles"] == 2
    assert body["execution_mode"] == "PAPER_ONLY"
    assert len(fake_repository.seen) == 2
    assert fake_repository.seen[0][1] < fake_repository.seen[1][1]


def test_replay_rejects_unknown_or_disabled_instrument(monkeypatch):
    monkeypatch.setattr("app.main._allowed_instrument_ids", lambda: set())
    response = client.post("/api/v1/market-data/replay/paper", json={
        "account_id": "replay-test",
        "instrument_id": "NSE:UNKNOWN:INDEX",
        "interval": "5m",
        "start": "2026-01-05T09:15:00+05:30",
        "end": "2026-01-05T09:30:00+05:30",
    })
    assert response.status_code == 404


def test_replay_requires_timezone_aware_range():
    response = client.post("/api/v1/market-data/replay/paper", json={
        "account_id": "replay-test",
        "instrument_id": "NSE:NIFTY:INDEX",
        "interval": "5m",
        "start": "2026-01-05T09:15:00",
        "end": "2026-01-05T09:30:00+05:30",
    })
    assert response.status_code == 422
