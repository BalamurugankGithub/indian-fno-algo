from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.contracts.market_data import CandleInterval
from app.contracts.strategy_signals import ConfluenceStrategyRequest


class EmaCrossoverConfig(BaseModel):
    fast_period: int = Field(default=9, ge=2, le=500)
    slow_period: int = Field(default=21, ge=3, le=1000)
    allow_short: bool = False
    quantity: int = Field(default=1, ge=1, le=100000)
    stop_loss_pct: Decimal | None = Field(default=None, gt=0, le=Decimal("1"))
    take_profit_pct: Decimal | None = Field(default=None, gt=0, le=Decimal("10"))

    @model_validator(mode="after")
    def validate_periods(self):
        if self.fast_period >= self.slow_period:
            raise ValueError("fast_period must be lower than slow_period")
        return self


class CostModel(BaseModel):
    brokerage_per_order: Decimal = Field(default=Decimal("0"), ge=0)
    exchange_transaction_rate: Decimal = Field(default=Decimal("0"), ge=0)
    sebi_turnover_rate: Decimal = Field(default=Decimal("0"), ge=0)
    stt_sell_rate: Decimal = Field(default=Decimal("0"), ge=0)
    stamp_buy_rate: Decimal = Field(default=Decimal("0"), ge=0)
    gst_rate: Decimal = Field(default=Decimal("0"), ge=0)
    slippage_bps: Decimal = Field(default=Decimal("0"), ge=0, le=1000)


class BacktestRequest(BaseModel):
    instrument_id: str = Field(min_length=1, max_length=100)
    interval: CandleInterval
    start: datetime
    end: datetime
    starting_capital: Decimal = Field(gt=0)
    strategy: EmaCrossoverConfig = Field(default_factory=EmaCrossoverConfig)
    costs: CostModel = Field(default_factory=CostModel)
    candle_limit: int = Field(default=50000, ge=2, le=100000)

    @model_validator(mode="after")
    def validate_range(self):
        if self.start.tzinfo is None or self.start.utcoffset() is None:
            raise ValueError("start must include a timezone offset")
        if self.end.tzinfo is None or self.end.utcoffset() is None:
            raise ValueError("end must include a timezone offset")
        if self.start >= self.end:
            raise ValueError("start must be earlier than end")
        return self


class ConfluenceBacktestRequest(BaseModel):
    strategy: ConfluenceStrategyRequest
    starting_capital: Decimal = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=100000)
    costs: CostModel = Field(default_factory=CostModel)

