"""Provider-neutral freshness and ordering checks for normalized market ticks.

The gate is deliberately in-memory and has no broker or database dependency.
Callers supply the observation time so behavior is deterministic in tests and
can be coordinated with the feed runtime's clock.
"""
from datetime import datetime, timedelta, timezone

from app.contracts.market_tick import MarketTick


class TickQualityGate:
    """Reject stale, future-dated, duplicate and out-of-order market snapshots."""

    def __init__(
        self,
        *,
        max_age: timedelta = timedelta(seconds=10),
        max_future_skew: timedelta = timedelta(seconds=2),
    ) -> None:
        if max_age <= timedelta(0):
            raise ValueError("max_age must be positive")
        if max_future_skew < timedelta(0):
            raise ValueError("max_future_skew cannot be negative")
        self.max_age = max_age
        self.max_future_skew = max_future_skew
        self._last_accepted: dict[str, MarketTick] = {}

    def accept(self, tick: MarketTick, *, observed_at: datetime) -> MarketTick:
        """Validate a tick and return it with a UTC timestamp.

        A rejected tick never advances the per-instrument watermark. Multiple
        distinct updates within the same provider timestamp second are allowed;
        an identical repeated snapshot is treated as a duplicate.
        """
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError("observed_at must include a timezone")
        now = observed_at.astimezone(timezone.utc)
        received_at = (
            tick.received_at.astimezone(timezone.utc)
            if tick.received_at is not None else now
        )
        normalized = tick.model_copy(
            update={
                "timestamp": tick.timestamp.astimezone(timezone.utc),
                "received_at": received_at,
            }
        )
        timestamp = normalized.timestamp

        # Provider timestamp is the last-trade time (LTT) for Dhan, not the
        # time its bid/ask snapshot was emitted. Freshness therefore follows
        # local receipt time; source time remains responsible for ordering and
        # future-skew checks.
        if received_at < now - self.max_age:
            raise ValueError("Market tick receipt is stale")
        if received_at > now + self.max_future_skew:
            raise ValueError("Market tick receipt timestamp is too far in the future")
        if timestamp > now + self.max_future_skew:
            raise ValueError("Market tick timestamp is too far in the future")

        previous = self._last_accepted.get(normalized.instrument_id)
        if previous is not None:
            if timestamp < previous.timestamp:
                raise ValueError("Out-of-order market tick")
            if timestamp == previous.timestamp and normalized.model_dump(exclude={"received_at"}) == previous.model_dump(exclude={"received_at"}):
                raise ValueError("Duplicate market tick")

        self._last_accepted[normalized.instrument_id] = normalized
        return normalized

    def reset(self, instrument_id: str | None = None) -> None:
        """Clear one instrument watermark, or all watermarks after reconnect."""
        if instrument_id is None:
            self._last_accepted.clear()
        else:
            self._last_accepted.pop(instrument_id, None)
