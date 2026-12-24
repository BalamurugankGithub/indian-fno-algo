"""Runtime registry for broker-neutral canonical market-data providers."""
from threading import RLock

from app.providers.base import MarketDataProvider


class MarketDataProviderRegistry:
    """Register providers behind one stable interface without broker coupling.

    The registry contains provider implementations only. Credentials, provider
    readiness, and instrument-token verification remain separate concerns.
    """

    def __init__(self) -> None:
        self._providers: dict[str, MarketDataProvider] = {}
        self._lock = RLock()

    @staticmethod
    def _provider_key(provider_id: str) -> str:
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("provider_id must be a nonblank string")
        return provider_id.strip().upper()

    def register(self, provider: MarketDataProvider, *, replace: bool = False) -> None:
        key = self._provider_key(provider.provider_id)
        with self._lock:
            if key in self._providers and not replace:
                raise ValueError(f"Market-data provider is already registered: {key}")
            self._providers[key] = provider

    def get(self, provider_id: str) -> MarketDataProvider:
        key = self._provider_key(provider_id)
        with self._lock:
            try:
                return self._providers[key]
            except KeyError as exc:
                raise KeyError(f"Market-data provider is not registered: {key}") from exc

    def provider_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._providers))

    def __len__(self) -> int:
        with self._lock:
            return len(self._providers)
