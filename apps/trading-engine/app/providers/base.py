from collections.abc import Iterator
from datetime import datetime
from typing import Protocol, runtime_checkable

from app.contracts.market_data import Candle, CandleInterval


@runtime_checkable
class MarketDataProvider(Protocol):
    """Common candle-feed contract; providers must emit canonical candles.

    Broker/vendor identifiers and payloads must be normalized before a Candle
    crosses this boundary. Implementations must preserve chronological order.
    """

    @property
    def provider_id(self) -> str: ...

    def iter_candles(
        self,
        instrument_id: str,
        interval: CandleInterval,
        start: datetime,
        end: datetime,
        limit: int = 50000,
    ) -> Iterator[Candle]: ...
