"""Consume normalized Dhan ticks, aggregate candles and persist them safely."""
from collections import deque
from datetime import datetime, timedelta, timezone
from threading import Event, RLock, Thread
from time import monotonic, sleep

from app.contracts.market_data import Candle, CandleInterval
from app.ingestion.tick_candles import TickCandleAggregator
from app.storage.postgres_candles import PostgresCandleRepository
from app.universe import get_enabled_underlyings


class DhanCandleIngestionWorker:
    DEFAULT_INTERVALS = (
        CandleInterval.ONE_MINUTE,
        CandleInterval.THREE_MINUTES,
        CandleInterval.FIVE_MINUTES,
        CandleInterval.FIFTEEN_MINUTES,
        CandleInterval.THIRTY_MINUTES,
        CandleInterval.ONE_HOUR,
        CandleInterval.ONE_DAY,
    )
    DEFAULT_MAX_PENDING_CANDLES = 20000
    DEFAULT_BATCH_SIZE = 500
    INITIAL_RETRY_SECONDS = 1.0
    MAX_RETRY_SECONDS = 30.0
    MAX_LAST_TRADE_AGE = timedelta(seconds=10)

    def __init__(
        self,
        feed_runner,
        *,
        candle_repository: PostgresCandleRepository | None = None,
        enabled_underlyings=None,
        intervals=None,
        max_pending_candles: int = DEFAULT_MAX_PENDING_CANDLES,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> None:
        if max_pending_candles < 1 or batch_size < 1:
            raise ValueError("pending capacity and batch size must be positive")
        self.feed_runner = feed_runner
        self.candle_repository = candle_repository or PostgresCandleRepository()
        self.enabled_underlyings = list(
            enabled_underlyings if enabled_underlyings is not None else get_enabled_underlyings()
        )
        normalized_intervals = self.DEFAULT_INTERVALS if intervals is None else intervals
        self.aggregators = {
            CandleInterval(interval): TickCandleAggregator(interval)
            for interval in normalized_intervals
        }
        self._pending: deque[Candle] = deque()
        self.max_pending_candles = max_pending_candles
        self.batch_size = batch_size
        self._stop = Event()
        self._thread: Thread | None = None
        self._lock = RLock()
        self._status = "NOT_STARTED"
        self._persisted_candles = 0
        self._failed_batches = 0
        self._rejected_candles = 0
        self._stale_trade_ticks = 0
        self._last_error: str | None = None
        self._next_retry_at = 0.0
        self._retry_delay = self.INITIAL_RETRY_SECONDS
        self._shutdown_deadline: float | None = None

    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop.clear()
            self._shutdown_deadline = None
            self._status = "RUNNING"
            self._thread = Thread(target=self._run, name="dhan-candle-ingestion", daemon=True)
            self._thread.start()
        return True

    def _aggregate(self, tick) -> None:
        # Dhan Full packets can carry a recently updated order book while LTT
        # still refers to an old trade. Do not turn that stale trade price into
        # a new historical candle; quote consumers receive it on a separate queue.
        if tick.received_at is not None:
            received_at = tick.received_at.astimezone(timezone.utc)
            if tick.timestamp < received_at - self.MAX_LAST_TRADE_AGE:
                with self._lock:
                    self._stale_trade_ticks += 1
                return
        with self._lock:
            for aggregator in self.aggregators.values():
                self._pending.extend(aggregator.on_tick(tick))

    def _flush_closed_bars(self, now: datetime) -> None:
        with self._lock:
            for aggregator in self.aggregators.values():
                self._pending.extend(aggregator.flush(now))

    def _persist_pending(self) -> None:
        with self._lock:
            if not self._pending or monotonic() < self._next_retry_at:
                return
            batch = list(self._pending)[: self.batch_size]
        try:
            result = self.candle_repository.save_candles(batch, self.enabled_underlyings)
        except ValueError:
            with self._lock:
                self._rejected_candles += len(batch)
                self._last_error = "candle validation rejected a normalized batch"
                for _ in batch:
                    self._pending.popleft()
            return
        except Exception as exc:
            with self._lock:
                self._failed_batches += 1
                self._last_error = f"candle persistence failed: {type(exc).__name__}"
                self._next_retry_at = monotonic() + self._retry_delay
                self._retry_delay = min(self._retry_delay * 2, self.MAX_RETRY_SECONDS)
            return

        with self._lock:
            for _ in batch:
                self._pending.popleft()
            self._persisted_candles += result.get("inserted_rows", 0)
            self._last_error = None
            self._next_retry_at = 0.0
            self._retry_delay = self.INITIAL_RETRY_SECONDS

    def _run(self) -> None:
        try:
            while True:
                stopping = self._stop.is_set()
                if stopping and self._shutdown_deadline is not None:
                    if monotonic() >= self._shutdown_deadline:
                        break

                self._persist_pending()
                with self._lock:
                    pending_count = len(self._pending)
                if stopping and pending_count == 0:
                    break

                # Apply backpressure before reading more ticks. The upstream
                # bounded feed queue then absorbs a short outage and reports
                # any overflow rather than allowing unbounded worker memory.
                if pending_count >= self.max_pending_candles:
                    sleep(0.1)
                    continue

                tick = self.feed_runner.get_tick(timeout=0.1 if stopping else 0.25)
                if tick is not None:
                    self._aggregate(tick)
                    self._flush_closed_bars(datetime.now(timezone.utc))
                elif not stopping:
                    self._flush_closed_bars(datetime.now(timezone.utc))

            # Finalize any bars that actually closed by shutdown time. Never
            # force-close a still-open candle using an artificial timestamp.
            self._flush_closed_bars(datetime.now(timezone.utc))
            self._persist_pending()
        finally:
            with self._lock:
                self._status = "STOPPED" if not self._pending else "STOPPED_WITH_PENDING"

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        with self._lock:
            self._shutdown_deadline = monotonic() + max(0.0, timeout)
            thread = self._thread
            self._status = "STOPPING"
        if thread is not None and thread.is_alive():
            thread.join(timeout=max(0.0, timeout))
        with self._lock:
            if thread is not None and thread.is_alive():
                self._status = "STOPPING"
            elif self._pending:
                self._status = "STOPPED_WITH_PENDING"
            else:
                self._status = "STOPPED"

    def live_candles(self, *, interval: str, instrument_id: str) -> list[Candle]:
        """Return queued completed bars and the current forming bar for one index."""
        selected = next((
            aggregator for key, aggregator in self.aggregators.items()
            if key.value == interval
        ), None)
        if selected is None:
            return []
        with self._lock:
            queued = [
                candle for candle in self._pending
                if candle.interval.value == interval and candle.instrument_id == instrument_id
            ]
            forming = [
                candle for candle in selected.open_candles()
                if candle.instrument_id == instrument_id
            ]
            by_timestamp = {candle.timestamp: candle for candle in queued + forming}
            return [by_timestamp[key] for key in sorted(by_timestamp)]

    def status(self) -> dict:
        with self._lock:
            return {
                "status": self._status,
                "intervals": {
                    interval.value: aggregator.status()
                    for interval, aggregator in self.aggregators.items()
                },
                "persisted_candles": self._persisted_candles,
                "pending_candles": len(self._pending),
                "pending_capacity": self.max_pending_candles,
                "batch_size": self.batch_size,
                "failed_batches": self._failed_batches,
                "rejected_candles": self._rejected_candles,
                "stale_trade_ticks": self._stale_trade_ticks,
                "retry_delay_seconds": self._retry_delay if self._pending else 0,
                "last_error": self._last_error,
            }
        