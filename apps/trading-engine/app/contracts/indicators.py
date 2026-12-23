from pydantic import BaseModel, Field, model_validator

from app.contracts.market_data import Candle, CandleInterval


class IndicatorCalculationRequest(BaseModel):
    instrument_id: str = Field(min_length=1, max_length=100)
    interval: CandleInterval
    candles: list[Candle] = Field(min_length=1, max_length=100000)
    ema_periods: list[int] = Field(default_factory=lambda: [9, 20, 50, 200], min_length=1)
    rsi_period: int = Field(default=14, ge=1, le=500)
    atr_period: int = Field(default=14, ge=1, le=500)

    @model_validator(mode="after")
    def validate_request_candles(self):
        if any(c.instrument_id != self.instrument_id for c in self.candles):
            raise ValueError("all candles must match instrument_id")
        if any(c.interval != self.interval for c in self.candles):
            raise ValueError("all candles must match interval")
        if any(a.timestamp >= b.timestamp for a, b in zip(self.candles, self.candles[1:])):
            raise ValueError("candles must be strictly ordered by timestamp ascending")
        if any(period < 1 or period > 500 for period in self.ema_periods):
            raise ValueError("EMA periods must be between 1 and 500")
        if len(set(self.ema_periods)) != len(self.ema_periods):
            raise ValueError("EMA periods must be unique")
        return self
