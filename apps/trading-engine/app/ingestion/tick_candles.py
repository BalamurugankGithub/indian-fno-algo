"""Session-aligned OHLCV aggregation from normalized market ticks."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.contracts.market_data import Candle, CandleInterval, DataSource, Exchange
from app.market_session import get_exchange_holiday
from app.contracts.market_tick import MarketTick


INDIA = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
INTERVAL_MINUTES = {
    CandleInterval.ONE_MINUTE: 1,
    CandleInterval.THREE_MINUTES: 3,
    CandleInterval.FIVE_MINUTES: 5,
    CandleInterval.FIFTEEN_MINUTES: 15,
    CandleInterval.THIRTY_MINUTES: 30,
    CandleInterval.ONE_HOUR: 60,
}


@dataclass
class _Bar:
    start: datetime
    end: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    last_tick_timestamp: datetime


class TickCandleAggregator:
    """Aggregate only in-session ticks; never fabricate missing candles."""

    def __init__(self, interval: CandleInterval | str):
        self.interval = CandleInterval(interval)
        self._minutes = INTERVAL_MINUTES.get(self.interval)
        self._current: dict[str, _Bar] = {}
        self._volume_baseline: dict[tuple[str, object], int] = {}
        self._last_trade_timestamp: dict[str, datetime] = {}
        self.accepted_ticks = 0
        self.out_of_session_ticks = 0
        self.closed_market_ticks = 0
        self.out_of_order_ticks = 0
        self.incomplete_bars_dropped = 0

    def _bucket(self, local: datetime) -> tuple[datetime, datetime] | None:
        if not SESSION_OPEN <= local.time() < SESSION_CLOSE:
            return None
        start = datetime.combine(local.date(), SESSION_OPEN, tzinfo=INDIA)
        end_of_session = datetime.combine(local.date(), SESSION_CLOSE, tzinfo=INDIA)
        if self.interval == CandleInterval.ONE_DAY:
            return start, end_of_session
        elapsed_seconds = (local - start).total_seconds()
        bucket_index = int(elapsed_seconds // (self._minutes * 60))
        bucket_start = start + timedelta(minutes=bucket_index * self._minutes)
        bucket_end = bucket_start + timedelta(minutes=self._minutes)
        if bucket_end > end_of_session:
            return None
        return bucket_start, bucket_end

    def _volume_delta(self, tick: MarketTick, session_date) -> int:
        key = (tick.instrument_id, session_date)
        if tick.cumulative_volume is not None:
            previous = self._volume_baseline.get(key)
            if previous is not None and tick.cumulative_volume >= previous:
                delta = tick.cumulative_volume - previous
            else:
                delta = tick.last_quantity or 0
            self._volume_baseline[key] = tick.cumulative_volume
            self._last_trade_timestamp[tick.instrument_id] = tick.timestamp
            return delta

        previous_trade = self._last_trade_timestamp.get(tick.instrument_id)
        delta = tick.last_quantity or 0 if previous_trade is None or tick.timestamp > previous_trade else 0
        if previous_trade is None or tick.timestamp > previous_trade:
            self._last_trade_timestamp[tick.instrument_id] = tick.timestamp
        return delta

    def _finalize(self, instrument_id: str, bar: _Bar) -> Candle:
        return Candle(
            instrument_id=instrument_id,
            interval=self.interval.value,
            timestamp=bar.start.astimezone(timezone.utc),
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=bar.volume,
            source=DataSource.BROKER,
        )

    def on_tick(self, tick: MarketTick) -> list[Candle]:
        if tick.timestamp.tzinfo is None or tick.timestamp.utcoffset() is None:
            raise ValueError("market tick timestamp must include a timezone")
        local = tick.timestamp.astimezone(INDIA)
        exchange = tick.instrument_id.split(":", 1)[0].upper()
        if local.weekday() >= 5 or (
            exchange == Exchange.NSE.value
            and get_exchange_holiday(Exchange.NSE, local.date()) is not None
        ):
            self.closed_market_ticks += 1
            return []
        bucket = self._bucket(local)
        if bucket is None:
            if not SESSION_OPEN <= local.time() < SESSION_CLOSE:
                self.out_of_session_ticks += 1
            return []
        bucket_start, bucket_end = bucket
        current = self._current.get(tick.instrument_id)
        if current is not None:
            if tick.timestamp < current.last_tick_timestamp or bucket_start < current.start:
                self.out_of_order_ticks += 1
                return []
            if bucket_start == current.start and tick.timestamp == current.last_tick_timestamp:
                # Same last-trade timestamp can carry a fresh cumulative-volume snapshot.
                pass

        finalized: list[Candle] = []
        if current is not None and bucket_start > current.start:
            if current.end <= bucket_start:
                finalized.append(self._finalize(tick.instrument_id, current))
            else:
                self.incomplete_bars_dropped += 1
            self._current.pop(tick.instrument_id, None)
            current = None

        delta = self._volume_delta(tick, local.date())
        if current is None:
            self._current[tick.instrument_id] = _Bar(
                start=bucket_start,
                end=bucket_end,
                open=tick.last_price,
                high=tick.last_price,
                low=tick.last_price,
                close=tick.last_price,
                volume=delta,
                last_tick_timestamp=tick.timestamp,
            )
        else:
            current.high = max(current.high, tick.last_price)
            current.low = min(current.low, tick.last_price)
            current.close = tick.last_price
            current.volume += delta
            current.last_tick_timestamp = tick.timestamp
        self.accepted_ticks += 1
        return finalized

    def flush(self, now: datetime) -> list[Candle]:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("flush time must include a timezone")
        local_now = now.astimezone(INDIA)
        finalized = []
        for instrument_id, bar in list(self._current.items()):
            if local_now >= bar.end:
                finalized.append(self._finalize(instrument_id, bar))
                self._current.pop(instrument_id, None)
        return finalized

    def open_candles(self) -> list[Candle]:
        """Return snapshots of forming bars without closing or persisting them."""
        return [
            self._finalize(instrument_id, bar)
            for instrument_id, bar in sorted(self._current.items())
        ]

    def status(self) -> dict:
        return {
            "interval": self.interval.value,
            "open_bars": len(self._current),
            "accepted_ticks": self.accepted_ticks,
            "out_of_session_ticks": self.out_of_session_ticks,
            "closed_market_ticks": self.closed_market_ticks,
            "out_of_order_ticks": self.out_of_order_ticks,
            "incomplete_bars_dropped": self.incomplete_bars_dropped,
        }
