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



class ConfluenceParameterSet(BaseModel):
    fast_period: int = Field(ge=2, le=500)
    slow_period: int = Field(ge=3, le=1000)
    entry_rsi_min: Decimal = Field(ge=0, le=100)
    entry_rsi_max: Decimal = Field(ge=0, le=100)
    exit_rsi_below: Decimal = Field(ge=0, le=100)
    stop_atr_multiple: Decimal = Field(gt=0, le=20)
    target_atr_multiple: Decimal = Field(gt=0, le=50)

    @model_validator(mode="after")
    def validate_parameter_order(self):
        if self.fast_period >= self.slow_period:
            raise ValueError("fast_period must be lower than slow_period")
        if self.entry_rsi_min >= self.entry_rsi_max:
            raise ValueError("entry_rsi_min must be lower than entry_rsi_max")
        if self.exit_rsi_below >= self.entry_rsi_min:
            raise ValueError("exit_rsi_below must be lower than entry_rsi_min")
        return self


class ConfluenceWalkForwardRequest(BaseModel):
    strategy: ConfluenceStrategyRequest
    training_bars: int = Field(default=250, ge=50, le=50000)
    testing_bars: int = Field(default=50, ge=20, le=10000)
    step_bars: int | None = Field(default=None, ge=20, le=10000)
    parameter_sets: list[ConfluenceParameterSet] = Field(min_length=2, max_length=50)
    starting_capital: Decimal = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=100000)
    costs: CostModel = Field(default_factory=CostModel)

    @model_validator(mode="after")
    def validate_walk_forward_windows(self):
        if self.step_bars is not None and self.step_bars < self.testing_bars:
            raise ValueError("step_bars must be at least testing_bars to avoid overlapping validation windows")
        max_slow = max(item.slow_period for item in self.parameter_sets)
        minimum_window = max(
            max_slow + 1,
            self.strategy.rsi_period + 1,
            self.strategy.atr_period,
        )
        if self.training_bars < minimum_window or self.testing_bars < minimum_window:
            raise ValueError("training_bars and testing_bars must include all configured indicator warm-up candles")
        if (
            self.strategy.confirmation_candles is not None
            and len(self.strategy.confirmation_candles) < max_slow + 1
        ):
            raise ValueError("confirmation candles must include slow_period + 1 warm-up bars for every parameter set")
        if len(self.strategy.candles) < self.training_bars + self.testing_bars:
            raise ValueError("candle series must contain at least one complete training and validation window")
        step = self.step_bars or self.testing_bars
        fold_count = 1 + (
            len(self.strategy.candles) - self.training_bars - self.testing_bars
        ) // step
        estimated_work = fold_count * (
            len(self.parameter_sets) * self.training_bars + self.testing_bars
        )
        if fold_count > 100 or estimated_work > 5_000_000:
            raise ValueError("walk-forward request exceeds the bounded evaluation work budget")
        return self
