import struct
from datetime import datetime, timezone
from unittest.mock import Mock
import pytest
from app.ingestion.tick_pipeline import VerifiedTickPipeline
from app.providers.dhan_feed import TICKER_PACKET
from app.providers.dhan_tick_ingestion import DhanTickIngestionService

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)

def packet(security_id=12345, epoch=None):
    timestamp = epoch or int(NOW.timestamp())
    return TICKER_PACKET.pack(2, TICKER_PACKET.size, 2, security_id, 25100.5, timestamp)

def test_refresh_loads_verified_snapshot_and_updates_pipeline_allowlist():
    repository = Mock()
    repository.list_verified_mappings.return_value = {(2, 12345): "NSE:NIFTY:INDEX"}
    service = DhanTickIngestionService(repository)
    assert service.refresh_verified_mappings() == 1
    tick = service.ingest_packet(packet(), observed_at=NOW)
    assert tick.instrument_id == "NSE:NIFTY:INDEX"
    repository.list_verified_mappings.assert_called_once_with("DHAN")

def test_packet_without_verified_mapping_is_rejected():
    repository = Mock()
    repository.list_verified_mappings.return_value = {}
    service = DhanTickIngestionService(repository)
    service.refresh_verified_mappings()
    with pytest.raises(ValueError, match="verified canonical"):
        service.ingest_packet(packet(), observed_at=NOW)

def test_refresh_revokes_previously_accepted_provider_token():
    repository = Mock()
    repository.list_verified_mappings.side_effect = [{(2, 12345): "NSE:NIFTY:INDEX"}, {}]
    service = DhanTickIngestionService(repository)
    service.refresh_verified_mappings()
    service.refresh_verified_mappings()
    with pytest.raises(ValueError, match="verified canonical"):
        service.ingest_packet(packet(), observed_at=NOW)

def test_service_rejects_non_dhan_pipeline():
    repository = Mock()
    pipeline = VerifiedTickPipeline("GROWW", [])
    with pytest.raises(ValueError, match="requires a DHAN"):
        DhanTickIngestionService(repository, pipeline=pipeline)

def test_subscription_defaults_to_full_depth_for_derivative_quotes():
    repository = Mock()
    repository.list_verified_mappings.return_value = {
        (2, 12345): "NSE:OPTION:CONTRACT", (2, 67890): "NSE:OPTION:OTHER"
    }
    service = DhanTickIngestionService(repository)
    service.refresh_verified_mappings()
    assert service.subscription_instruments() == [(2, "12345", 21), (2, "67890", 21)]

def test_subscription_modes_are_selected_per_canonical_instrument():
    repository = Mock()
    repository.list_verified_mappings.return_value = {
        (0, 13): "NSE:NIFTY:INDEX", (2, 67890): "NSE:OPTION:CONTRACT"
    }
    service = DhanTickIngestionService(repository)
    service.refresh_verified_mappings()
    assert service.subscription_instruments(
        request_codes={"NSE:NIFTY:INDEX": 15}
    ) == [(0, "13", 15), (2, "67890", 21)]

def test_subscription_rejects_unsupported_per_instrument_mode():
    repository = Mock()
    repository.list_verified_mappings.return_value = {(0, 13): "NSE:NIFTY:INDEX"}
    service = DhanTickIngestionService(repository)
    service.refresh_verified_mappings()
    with pytest.raises(ValueError, match="per-instrument"):
        service.subscription_instruments(request_codes={"NSE:NIFTY:INDEX": 99})
