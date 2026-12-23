from collections.abc import Iterator
from datetime import datetime

from app.contracts.market_data import Candle, CandleInterval
from app.providers.base import MarketDataProvider
from app.storage.postgres_candles import PostgresCandleRepository


class PostgresCandleReplayProvider:
    """Replay persisted canonical candles in deterministic chronological order."""

    def __init__(self, repository: PostgresCandleRepository | None = None):
        self.repository = repository or PostgresCandleRepository()

    @property
    def provider_id(self) -> str:
        return "POSTGRES_REPLAY"

    def iter_candles(
        self,
        instrument_id: str,
        interval: CandleInterval,
        start: datetime,
        end: datetime,
        limit: int = 50000,
    ) -> Iterator[Candle]:
        candles = self.repository.get_candles(
            instrument_id=instrument_id,
            interval=interval.value,
            start=start,
            end=end,
            limit=limit,
        )
        yield from candles
