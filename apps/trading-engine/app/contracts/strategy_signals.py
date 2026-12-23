from datetime import datetime
from pydantic import BaseModel, Field, model_validator

from app.contracts.market_data import Candle, CandleInterval


class StrategySignalRequest(BaseModel):
    instrument_id: str = Field(min_length=1, max_length=100)
    interval: CandleInterval
    candles: list[Candle] = Field(min_length=3, max_length=100000)
    fast_period: int = Field(default=9, ge=2, le=500)
    slow_period: int = Field(default=21, ge=3, le=1000)

    @model_validator(mode="after")
    def validate_series(self):
        if self.fast_period >= self.slow_period:
            raise ValueError("fast_period must be lower than slow_period")
        previous: datetime | None = None
        for candle in self.candles:
            if candle.instrument_id != self.instrument_id or candle.interval != self.interval:
                raise ValueError("all candles must match instrument_id and interval")
            if previous is not None and candle.timestamp <= previous:
                raise ValueError("candles must be strictly ordered oldest first")
            previous = candle.timestamp
        if len(self.candles) < self.slow_period + 1:
            raise ValueError("provide at least slow_period + 1 candles")
        return self
