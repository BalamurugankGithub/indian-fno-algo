"""Dhan packet ingestion through trusted mappings and the shared quality gate.

This service consumes already-received binary packets. It does not create a
websocket, authenticate, subscribe, persist ticks, or place orders.
"""
from datetime import datetime
from threading import RLock

from app.contracts.market_tick import MarketTick
from app.ingestion.tick_pipeline import VerifiedTickPipeline
from app.providers.dhan_feed import parse_dhan_packet
from app.storage.provider_mappings import ProviderInstrumentMappingRepository


class DhanTickIngestionService:
    """Normalize Dhan packets using a refreshable verified mapping snapshot."""

    def __init__(
        self,
        mapping_repository: ProviderInstrumentMappingRepository,
        *,
        pipeline: VerifiedTickPipeline | None = None,
    ) -> None:
        self._repository = mapping_repository
        self._pipeline = pipeline or VerifiedTickPipeline("DHAN", [])
        if self._pipeline.provider_id != "DHAN":
            raise ValueError("Dhan ingestion requires a DHAN tick pipeline")
        self._instrument_mapping: dict[tuple[int, int], str] = {}
        self._lock = RLock()

    def refresh_verified_mappings(self, instrument_ids: set[str] | None = None) -> int:
        """Atomically refresh both parser tokens and canonical-ID allowlist."""
        mappings = (
            self._repository.list_verified_mappings("DHAN")
            if instrument_ids is None
            else self._repository.list_verified_mappings("DHAN", instrument_ids=instrument_ids)
        )
        with self._lock:
            self._pipeline.refresh_verified_instruments(mappings.values())
            self._instrument_mapping = mappings
        return len(mappings)

    def subscription_instruments(
        self, *, request_code: int = 21, instrument_ids: set[str] | None = None
    ) -> list[tuple[int, str, int]]:
        """Return verified provider subscription tuples, optionally for a canonical subset."""
        if request_code not in {15, 17, 21}:
            raise ValueError("Unsupported Dhan v2 subscription request code")
        with self._lock:
            selected = [
                (segment, security_id)
                for (segment, security_id), canonical_id in self._instrument_mapping.items()
                if instrument_ids is None or canonical_id in instrument_ids
            ]
            return [
                (segment, str(security_id), request_code)
                for segment, security_id in sorted(selected)
            ]

    @property
    def verified_mapping_count(self) -> int:
        with self._lock:
            return len(self._instrument_mapping)

    def ingest_packet(self, packet: bytes, *, observed_at: datetime) -> MarketTick:
        """Parse, resolve, and quality-check one packet; reject on any failure."""
        with self._lock:
            tick = parse_dhan_packet(packet, self._instrument_mapping)
            return self._pipeline.accept(tick, observed_at=observed_at)
