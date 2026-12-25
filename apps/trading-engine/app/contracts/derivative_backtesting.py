from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.contracts.backtesting import CostModel
from app.contracts.market_data import CandleInterval
from app.contracts.strategy_signals import ConfluenceStrategyRequest


class DerivativeBacktestRequest(BaseModel):
    contract_id: str = Field(min_length=1, max_length=100)
    interval: CandleInterval
    start: datetime
    end: datetime
    starting_capital: Decimal = Field(gt=0)
    lots: int = Field(default=1, ge=1, le=1000)
    fast_period: int = Field(default=9, ge=2, le=500)
    slow_period: int = Field(default=21, ge=3, le=1000)
    stop_loss_pct: Decimal | None = Field(default=None, gt=0, le=Decimal("1"))
    take_profit_pct: Decimal | None = Field(default=None, gt=0, le=Decimal("10"))
    costs: CostModel = Field(default_factory=CostModel)
    candle_limit: int = Field(default=50000, ge=2, le=100000)

    @model_validator(mode="after")
    def validate_request(self):
        if self.fast_period >= self.slow_period:
            raise ValueError("fast_period must be lower than slow_period")
        for field in ("start", "end"):
            value = getattr(self, field)
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{field} must include a timezone offset")
        if self.start >= self.end:
            raise ValueError("start must be earlier than end")
        return self


class ConfluenceDerivativeBacktestRequest(BaseModel):
    contract_id: str = Field(min_length=1, max_length=100)
    strategy: ConfluenceStrategyRequest
    starting_capital: Decimal = Field(gt=0)
    lots: int = Field(default=1, ge=1, le=1000)
    costs: CostModel = Field(default_factory=CostModel)

    @model_validator(mode="after")
    def validate_contract_series(self):
        if self.strategy.instrument_id != self.contract_id:
            raise ValueError("strategy instrument_id must match contract_id")
        return self
