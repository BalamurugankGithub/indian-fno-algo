from collections.abc import Iterator
from datetime import datetime

import pytest

from app.contracts.market_data import Candle, CandleInterval
from app.providers.registry import MarketDataProviderRegistry


class StubProvider:
    def __init__(self, provider_id: str):
        self._provider_id = provider_id

    @property
    def provider_id(self) -> str:
        return self._provider_id

    def iter_candles(
        self,
        instrument_id: str,
        interval: CandleInterval,
        start: datetime,
        end: datetime,
        limit: int = 50000,
    ) -> Iterator[Candle]:
        return iter(())


def test_registry_registers_and_resolves_provider_case_insensitively():
    registry = MarketDataProviderRegistry()
    provider = StubProvider("lemonn")

    registry.register(provider)

    assert registry.get("LEMONN") is provider
    assert registry.provider_ids() == ("LEMONN",)
    assert len(registry) == 1


def test_registry_rejects_duplicate_provider_without_explicit_replace():
    registry = MarketDataProviderRegistry()
    registry.register(StubProvider("DHAN"))

    with pytest.raises(ValueError, match="already registered"):
        registry.register(StubProvider("dhan"))


def test_registry_allows_explicit_provider_replacement():
    registry = MarketDataProviderRegistry()
    original = StubProvider("GROWW")
    replacement = StubProvider("GROWW")
    registry.register(original)

    registry.register(replacement, replace=True)

    assert registry.get("GROWW") is replacement


def test_registry_reports_unknown_provider():
    registry = MarketDataProviderRegistry()

    with pytest.raises(KeyError, match="not registered"):
        registry.get("INDMONEY")


@pytest.mark.parametrize("provider_id", ["", "  ", None])
def test_registry_rejects_blank_provider_ids(provider_id):
    registry = MarketDataProviderRegistry()
    with pytest.raises(ValueError, match="provider_id"):
        registry.register(StubProvider(provider_id))
