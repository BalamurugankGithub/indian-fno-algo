from datetime import datetime, timedelta
from decimal import Decimal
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


class ConfluenceStrategyRequest(BaseModel):
    """Configurable EMA trend + RSI momentum + optional VWAP confirmation."""
    instrument_id: str = Field(min_length=1, max_length=100)
    interval: CandleInterval
    candles: list[Candle] = Field(min_length=3, max_length=100000)
    fast_period: int = Field(default=9, ge=2, le=500)
    slow_period: int = Field(default=21, ge=3, le=1000)
    rsi_period: int = Field(default=14, ge=2, le=500)
    atr_period: int = Field(default=14, ge=2, le=500)
    entry_rsi_min: Decimal = Field(default=Decimal("50"), ge=0, le=100)
    entry_rsi_max: Decimal = Field(default=Decimal("70"), ge=0, le=100)
    exit_rsi_below: Decimal = Field(default=Decimal("45"), ge=0, le=100)
    require_vwap_confirmation: bool = True
    stop_atr_multiple: Decimal = Field(default=Decimal("1.5"), gt=0, le=20)
    target_atr_multiple: Decimal = Field(default=Decimal("2.0"), gt=0, le=50)
    confirmation_interval: CandleInterval | None = None
    confirmation_candles: list[Candle] | None = Field(default=None, max_length=100000)

    @model_validator(mode="after")
    def validate_series(self):
        if self.fast_period >= self.slow_period:
            raise ValueError("fast_period must be lower than slow_period")
        if self.entry_rsi_min >= self.entry_rsi_max:
            raise ValueError("entry_rsi_min must be lower than entry_rsi_max")
        if self.exit_rsi_below >= self.entry_rsi_min:
            raise ValueError("exit_rsi_below must be lower than entry_rsi_min")
        minimum = max(self.slow_period + 1, self.rsi_period + 1, self.atr_period)
        if len(self.candles) < minimum:
            raise ValueError(f"provide at least {minimum} candles for configured indicator warm-up")
        previous: datetime | None = None
        for candle in self.candles:
            if candle.instrument_id != self.instrument_id or candle.interval != self.interval:
                raise ValueError("all candles must match instrument_id and interval")
            if previous is not None and candle.timestamp <= previous:
                raise ValueError("candles must be strictly ordered oldest first")
            previous = candle.timestamp
        if (self.confirmation_interval is None) != (self.confirmation_candles is None):
            raise ValueError("confirmation_interval and confirmation_candles must be provided together")
        if self.confirmation_candles is not None:
            interval_minutes = {
                CandleInterval.ONE_MINUTE: 1,
                CandleInterval.THREE_MINUTES: 3,
                CandleInterval.FIVE_MINUTES: 5,
                CandleInterval.FIFTEEN_MINUTES: 15,
                CandleInterval.THIRTY_MINUTES: 30,
                CandleInterval.ONE_HOUR: 60,
                CandleInterval.ONE_DAY: 1440,
            }
            if interval_minutes[self.confirmation_interval] <= interval_minutes[self.interval]:
                raise ValueError("confirmation_interval must be higher than the strategy interval")
            if len(self.confirmation_candles) < self.slow_period + 1:
                raise ValueError("provide at least slow_period + 1 confirmation candles")
            confirmation_previous: datetime | None = None
            for candle in self.confirmation_candles:
                if candle.instrument_id != self.instrument_id or candle.interval != self.confirmation_interval:
                    raise ValueError("confirmation candles must match instrument_id and confirmation_interval")
                if confirmation_previous is not None and candle.timestamp <= confirmation_previous:
                    raise ValueError("confirmation candles must be strictly ordered oldest first")
                confirmation_previous = candle.timestamp
        return self
