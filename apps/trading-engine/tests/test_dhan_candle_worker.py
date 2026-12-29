from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.contracts.market_tick import MarketTick
from app.ingestion.dhan_candle_worker import DhanCandleIngestionWorker


INDIA = ZoneInfo("Asia/Kolkata")


def tick(minute, price, volume):
    return MarketTick(
        instrument_id="NSE:NIFTY:INDEX",
        timestamp=datetime(2026, 12, 24, 9, minute, tzinfo=INDIA),
        last_price=Decimal(str(price)),
        last_quantity=1,
        cumulative_volume=volume,
    )


class FakeFeedRunner:
    def get_tick(self, timeout=None):
        return None


class FakeCandleRepository:
    def __init__(self, fail_first=False):
        self.batches = []
        self.fail_first = fail_first

    def save_candles(self, candles, enabled_underlyings):
        if self.fail_first:
            self.fail_first = False
            raise RuntimeError("database unavailable")
        self.batches.append((list(candles), enabled_underlyings))
        return {"inserted_rows": len(candles), "skipped_existing_rows": 0}


def test_worker_persists_closed_bars_for_multiple_intervals():
    repository = FakeCandleRepository()
    worker = DhanCandleIngestionWorker(
        FakeFeedRunner(),
        candle_repository=repository,
        enabled_underlyings=["NIFTY"],
    )
    worker._aggregate(tick(15, "100", 100))
    worker._aggregate(tick(20, "101", 105))
    worker._persist_pending()

    assert len(repository.batches) == 1
    candles, enabled = repository.batches[0]
    assert {candle.interval for candle in candles} >= {"1m", "3m", "5m"}
    assert enabled == ["NIFTY"]
    assert worker.status()["persisted_candles"] == len(candles)
    assert worker.status()["pending_candles"] == 0


def test_worker_retries_database_failures_without_losing_pending_bars():
    repository = FakeCandleRepository(fail_first=True)
    worker = DhanCandleIngestionWorker(
        FakeFeedRunner(),
        candle_repository=repository,
        enabled_underlyings=["NIFTY"],
        intervals=["1m"],
    )
    worker._aggregate(tick(15, "100", 100))
    worker._aggregate(tick(16, "101", 105))

    worker._persist_pending()
    assert worker.status()["pending_candles"] == 1
    assert worker.status()["failed_batches"] == 1

    worker._next_retry_at = 0
    worker._persist_pending()
    assert worker.status()["pending_candles"] == 0
    assert worker.status()["persisted_candles"] == 1



def test_worker_uses_bounded_batches_and_keeps_remaining_pending():
    repository = FakeCandleRepository()
    worker = DhanCandleIngestionWorker(
        FakeFeedRunner(),
        candle_repository=repository,
        enabled_underlyings=["NIFTY"],
        intervals=["1m"],
        batch_size=1,
    )
    worker._aggregate(tick(15, "100", 100))
    worker._aggregate(tick(16, "101", 105))
    worker._aggregate(tick(17, "102", 110))

    worker._persist_pending()
    assert len(repository.batches) == 1
    assert worker.status()["persisted_candles"] == 1
    assert worker.status()["pending_candles"] == 1

    worker._persist_pending()
    assert len(repository.batches) == 2
    assert worker.status()["pending_candles"] == 0


def test_worker_applies_exponential_retry_backoff_without_dropping_batch():
    repository = FakeCandleRepository(fail_first=True)
    worker = DhanCandleIngestionWorker(
        FakeFeedRunner(),
        candle_repository=repository,
        enabled_underlyings=["NIFTY"],
        intervals=["1m"],
    )
    worker._aggregate(tick(15, "100", 100))
    worker._aggregate(tick(16, "101", 105))

    worker._persist_pending()
    assert worker.status()["pending_candles"] == 1
    assert worker.status()["retry_delay_seconds"] == 2.0

    worker._next_retry_at = 0
    worker._persist_pending()
    assert worker.status()["pending_candles"] == 0
    assert worker.status()["retry_delay_seconds"] == 0


def test_worker_rejects_unbounded_pending_configuration():
    import pytest

    with pytest.raises(ValueError, match="must be positive"):
        DhanCandleIngestionWorker(
            FakeFeedRunner(),
            candle_repository=FakeCandleRepository(),
            enabled_underlyings=["NIFTY"],
            max_pending_candles=0,
        )


def test_worker_does_not_aggregate_old_ltt_from_a_fresh_quote_packet():
    worker = DhanCandleIngestionWorker(
        FakeFeedRunner(),
        candle_repository=FakeCandleRepository(),
        enabled_underlyings=["NIFTY"],
        intervals=["1m"],
    )
    received_at = datetime.now(timezone.utc)
    stale_trade = MarketTick(
        instrument_id="NSE:NIFTY:INDEX",
        timestamp=received_at - timedelta(minutes=1),
        received_at=received_at,
        last_price=Decimal("100"),
        bid_price=Decimal("99.5"),
        ask_price=Decimal("100"),
        bid_quantity=10,
        ask_quantity=12,
    )

    worker._aggregate(stale_trade)

    assert worker.status()["stale_trade_ticks"] == 1
    assert worker.status()["pending_candles"] == 0



def test_worker_exposes_pending_and_forming_live_candles_by_instrument_and_interval():
    worker = DhanCandleIngestionWorker(
        FakeFeedRunner(), candle_repository=FakeCandleRepository(),
        enabled_underlyings=["NIFTY"], intervals=["1m"],
    )
    worker._aggregate(tick(15, "100", 100))
    worker._aggregate(tick(16, "101", 105))

    # The second tick closes the first bar and starts the next one.
    live = worker.live_candles(interval="1m", instrument_id="NSE:NIFTY:INDEX")
    assert len(live) == 2
    assert [candle.close for candle in live] == [Decimal("100"), Decimal("101")]
    assert worker.live_candles(interval="5m", instrument_id="NSE:NIFTY:INDEX") == []
    assert worker.live_candles(interval="1m", instrument_id="NSE:BANKNIFTY:INDEX") == []
