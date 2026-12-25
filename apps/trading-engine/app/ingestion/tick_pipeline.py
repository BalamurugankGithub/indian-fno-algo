"""Provider-neutral validation boundary for normalized live-feed ticks.

Provider adapters must normalize vendor payloads and resolve them to canonical
instrument IDs before calling this pipeline. Only instruments present in the
trusted verified-mapping snapshot are eligible for acceptance.
"""
from datetime import datetime
from threading import RLock
from typing import Iterable

from app.contracts.market_tick import MarketTick
from app.ingestion.tick_quality import TickQualityGate


class VerifiedTickPipeline:
    """Apply verified-instrument and tick-quality checks before downstream use.

    The verified instrument set is supplied by the trusted mapping repository
    at startup and can be atomically refreshed after a verified master update.
    This class intentionally performs no network, broker, database, or order
    operations.
    """

    def __init__(
        self,
        provider_id: str,
        verified_instrument_ids: Iterable[str],
        *,
        quality_gate: TickQualityGate | None = None,
    ) -> None:
        normalized_provider = provider_id.strip().upper() if isinstance(provider_id, str) else ""
        if not normalized_provider:
            raise ValueError("provider_id must be a nonblank string")
        self.provider_id = normalized_provider
        self._verified_instruments = self._normalize_instruments(verified_instrument_ids)
        self._quality_gate = quality_gate or TickQualityGate()
        self._lock = RLock()

    @staticmethod
    def _normalize_instruments(instrument_ids: Iterable[str]) -> frozenset[str]:
        normalized = frozenset(
            value.strip() for value in instrument_ids
            if isinstance(value, str) and value.strip()
        )
        return normalized

    def refresh_verified_instruments(self, instrument_ids: Iterable[str]) -> None:
        """Replace the trusted mapping snapshot atomically."""
        refreshed = self._normalize_instruments(instrument_ids)
        with self._lock:
            self._verified_instruments = refreshed

    def accept(self, tick: MarketTick, *, observed_at: datetime) -> MarketTick:
        """Return a quality-checked UTC tick or reject it with ValueError."""
        with self._lock:
            if tick.instrument_id not in self._verified_instruments:
                raise ValueError(
                    f"Instrument has no active verified mapping for provider {self.provider_id}: "
                    f"{tick.instrument_id}"
                )
            return self._quality_gate.accept(tick, observed_at=observed_at)
