from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.contracts.market_tick import MarketTick
from app.ingestion.tick_quality import TickQualityGate


NOW = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def tick(*, seconds=0, price="100", instrument_id="NSE:NIFTY:INDEX"):
    return MarketTick(
        instrument_id=instrument_id,
        timestamp=NOW + timedelta(seconds=seconds),
        last_price=Decimal(price),
    )


def test_tick_accepts_timezone_aware_positive_last_price():
    value = tick()
    assert value.last_price == Decimal("100")


def test_tick_rejects_naive_timestamp_and_zero_price():
    with pytest.raises(ValidationError, match="timestamp must include a timezone"):
        MarketTick(instrument_id="NSE:NIFTY:INDEX", timestamp=NOW.replace(tzinfo=None), last_price=100)
    with pytest.raises(ValidationError):
        MarketTick(instrument_id="NSE:NIFTY:INDEX", timestamp=NOW, last_price=0)
    with pytest.raises(ValidationError, match="received_at must include a timezone"):
        MarketTick(instrument_id="NSE:NIFTY:INDEX", timestamp=NOW,
                   received_at=NOW.replace(tzinfo=None), last_price=100)


def test_tick_requires_complete_consistent_ohlc_snapshot():
    with pytest.raises(ValidationError, match="provide open, high, low and close together"):
        MarketTick(instrument_id="NSE:NIFTY:INDEX", timestamp=NOW, last_price=100, high=105)
    with pytest.raises(ValidationError, match="high must be"):
        MarketTick(instrument_id="NSE:NIFTY:INDEX", timestamp=NOW, last_price=100,
                   open=100, high=99, low=95, close=98)
    with pytest.raises(ValidationError, match="last_price must be within"):
        MarketTick(instrument_id="NSE:NIFTY:INDEX", timestamp=NOW, last_price=110,
                   open=100, high=105, low=95, close=102)


def test_tick_quality_gate_normalizes_to_utc_and_records_receipt_time():
    gate = TickQualityGate()
    local = tick().model_copy(update={"timestamp": NOW.astimezone(timezone(timedelta(hours=5, minutes=30)))})
    accepted = gate.accept(local, observed_at=NOW)
    assert accepted.timestamp.tzinfo == timezone.utc
    assert accepted.received_at == NOW


def test_tick_quality_gate_rejects_stale_receipt_and_future_source_time():
    gate = TickQualityGate(max_age=timedelta(seconds=5), max_future_skew=timedelta(seconds=1))
    stale_receipt = tick().model_copy(update={"received_at": NOW - timedelta(seconds=6)})
    with pytest.raises(ValueError, match="receipt is stale"):
        gate.accept(stale_receipt, observed_at=NOW)
    with pytest.raises(ValueError, match="future"):
        gate.accept(tick(seconds=2), observed_at=NOW)
    future_receipt = tick().model_copy(update={"received_at": NOW + timedelta(seconds=2)})
    with pytest.raises(ValueError, match="receipt timestamp is too far in the future"):
        gate.accept(future_receipt, observed_at=NOW)
    accepted = gate.accept(tick(), observed_at=NOW)
    assert accepted.timestamp == tick().timestamp
    assert accepted.received_at == NOW


def test_old_last_trade_time_is_accepted_when_snapshot_was_just_received():
    gate = TickQualityGate(max_age=timedelta(seconds=5))
    old_ltt = tick(seconds=-3600)
    accepted = gate.accept(old_ltt, observed_at=NOW)
    assert accepted.timestamp == NOW - timedelta(hours=1)
    assert accepted.received_at == NOW


def test_tick_quality_gate_rejects_duplicates_and_out_of_order_ticks():
    gate = TickQualityGate()
    first = tick(seconds=1)
    gate.accept(first, observed_at=NOW + timedelta(seconds=1))
    with pytest.raises(ValueError, match="Duplicate"):
        gate.accept(first, observed_at=NOW + timedelta(seconds=2))
    with pytest.raises(ValueError, match="Out-of-order"):
        gate.accept(tick(seconds=0), observed_at=NOW + timedelta(seconds=1))


def test_tick_quality_gate_allows_distinct_updates_with_same_second_timestamp():
    gate = TickQualityGate()
    gate.accept(tick(price="100"), observed_at=NOW)
    updated = gate.accept(tick(price="101"), observed_at=NOW)
    assert updated.last_price == Decimal("101")


def test_tick_quality_gate_tracks_instruments_independently_and_can_reset():
    gate = TickQualityGate()
    gate.accept(tick(seconds=2), observed_at=NOW + timedelta(seconds=2))
    other = tick(seconds=0, instrument_id="NSE:BANKNIFTY:INDEX")
    accepted_other = gate.accept(other, observed_at=NOW)
    assert accepted_other.timestamp == other.timestamp
    assert accepted_other.received_at == NOW
    gate.reset("NSE:NIFTY:INDEX")
    accepted = gate.accept(tick(seconds=0), observed_at=NOW)
    assert accepted.timestamp == tick().timestamp
    assert accepted.received_at == NOW
    gate.reset()
