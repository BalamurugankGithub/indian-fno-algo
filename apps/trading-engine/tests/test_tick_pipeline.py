from datetime import datetime, timedelta, timezone

import pytest

from app.contracts.market_tick import MarketTick
from app.ingestion.tick_pipeline import VerifiedTickPipeline


NOW = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
NIFTY = "NSE:NIFTY:INDEX"
BANKNIFTY = "NSE:BANKNIFTY:INDEX"


def make_tick(instrument_id=NIFTY, seconds=0, price="100"):
    return MarketTick(
        instrument_id=instrument_id,
        timestamp=NOW + timedelta(seconds=seconds),
        last_price=price,
    )


def test_pipeline_requires_provider_and_verified_instrument():
    with pytest.raises(ValueError, match="provider_id"):
        VerifiedTickPipeline(" ", [NIFTY])
    pipeline = VerifiedTickPipeline(" dhan ", [])
    with pytest.raises(ValueError, match="no active verified mapping"):
        pipeline.accept(make_tick(), observed_at=NOW)


def test_pipeline_normalizes_provider_and_accepts_verified_fresh_tick():
    pipeline = VerifiedTickPipeline(" dhan ", [NIFTY])
    accepted = pipeline.accept(make_tick(), observed_at=NOW)
    assert pipeline.provider_id == "DHAN"
    assert accepted.instrument_id == NIFTY
    assert accepted.timestamp.tzinfo == timezone.utc\n    assert accepted.received_at == NOW


def test_unverified_tick_does_not_advance_quality_watermark():
    pipeline = VerifiedTickPipeline("DHAN", [BANKNIFTY])
    with pytest.raises(ValueError, match="no active verified mapping"):
        pipeline.accept(make_tick(NIFTY, seconds=2), observed_at=NOW + timedelta(seconds=2))
    accepted = pipeline.accept(make_tick(BANKNIFTY), observed_at=NOW)
    assert accepted.instrument_id == BANKNIFTY


def test_verified_mapping_refresh_replaces_old_allowlist():
    pipeline = VerifiedTickPipeline("DHAN", [NIFTY])
    pipeline.refresh_verified_instruments([BANKNIFTY])
    with pytest.raises(ValueError, match="no active verified mapping"):
        pipeline.accept(make_tick(NIFTY), observed_at=NOW)
    assert pipeline.accept(make_tick(BANKNIFTY), observed_at=NOW).instrument_id == BANKNIFTY


def test_pipeline_applies_tick_freshness_and_ordering_gate():
    pipeline = VerifiedTickPipeline("DHAN", [NIFTY])
    pipeline.accept(make_tick(seconds=2), observed_at=NOW + timedelta(seconds=2))
    with pytest.raises(ValueError, match="Out-of-order"):
        pipeline.accept(make_tick(), observed_at=NOW + timedelta(seconds=2))
