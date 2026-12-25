"""Consume normalized Dhan ticks, aggregate candles and persist them safely."""
from collections import deque
from datetime import datetime, timezone
from threading import Event, RLock, Thread
from time import monotonic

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

    def __init__(
        self,
        feed_runner,
        *,
        candle_repository: PostgresCandleRepository | None = None,
        enabled_underlyings=None,
        intervals=None,
    ) -> None:
        self.feed_runner = feed_runner
        self.candle_repository = candle_repository or PostgresCandleRepository()
        self.enabled_underlyings = list(
            enabled_underlyings if enabled_underlyings is not None else get_enabled_underlyings()
        )
        normalized_intervals = (
            self.DEFAULT_INTERVALS if intervals is None else intervals
        )
        self.aggregators = {
            CandleInterval(interval): TickCandleAggregator(interval)
            for interval in normalized_intervals
        }
        self._pending: deque[Candle] = deque()
        self._stop = Event()
        self._thread: Thread | None = None
        self._lock = RLock()
        self._status = "NOT_STARTED"
        self._persisted_candles = 0
        self._failed_batches = 0
        self._rejected_candles = 0
        self._last_error: str | None = None
        self._next_retry_at = 0.0

    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop.clear()
            self._status = "RUNNING"
            self._thread = Thread(target=self._run, name="dhan-candle-ingestion", daemon=True)
            self._thread.start()
        return True

    def _aggregate(self, tick) -> None:
        for aggregator in self.aggregators.values():
            self._pending.extend(aggregator.on_tick(tick))

    def _flush_closed_bars(self, now: datetime) -> None:
        for aggregator in self.aggregators.values():
            self._pending.extend(aggregator.flush(now))

    def _persist_pending(self) -> None:
        if not self._pending or monotonic() < self._next_retry_at:
            return
        batch = list(self._pending)
        try:
            result = self.candle_repository.save_candles(
                batch, self.enabled_underlyings
            )
        except ValueError:
            with self._lock:
                self._rejected_candles += len(batch)
                self._last_error = "candle validation rejected a normalized batch"
            self._pending.clear()
            return
        except Exception as exc:
            with self._lock:
                self._failed_batches += 1
                self._last_error = f"candle persistence failed: {type(exc).__name__}"
                self._next_retry_at = monotonic() + 1.0
            return
        self._pending.clear()
        with self._lock:
            self._persisted_candles += result.get("inserted_rows", 0)
            self._last_error = None
            self._next_retry_at = 0.0

    def _run(self) -> None:
        try:
            while True:
                tick = self.feed_runner.get_tick(
                    timeout=0 if self._stop.is_set() else 0.25
                )
                if tick is not None:
                    self._aggregate(tick)
                    self._flush_closed_bars(datetime.now(timezone.utc))
                    self._persist_pending()
                    continue
                if self._stop.is_set():
                    break
                self._flush_closed_bars(datetime.now(timezone.utc))
                self._persist_pending()
            self._flush_closed_bars(datetime.now(timezone.utc))
            self._persist_pending()
        finally:
            with self._lock:
                if self._status != "STOPPED":
                    self._status = "STOPPED"

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            self._status = "STOPPED"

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
                "failed_batches": self._failed_batches,
                "rejected_candles": self._rejected_candles,
                "last_error": self._last_error,
            }
