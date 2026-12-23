from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field, model_validator

from app.contracts.market_data import Instrument


class TradeDirection(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class PositionSizingRequest(BaseModel):
    contract: Instrument
    direction: TradeDirection
    entry_price: Decimal = Field(gt=0)
    stop_loss_price: Decimal = Field(gt=0)
    target_price: Decimal = Field(gt=0)
    available_capital: Decimal = Field(gt=0)
    risk_percent: Decimal = Field(default=Decimal("1"), gt=0, le=Decimal("5"))
    max_capital_usage_percent: Decimal = Field(default=Decimal("50"), gt=0, le=Decimal("100"))
    margin_required_per_lot: Decimal | None = Field(default=None, gt=0)
    estimated_round_trip_cost_per_lot: Decimal = Field(default=Decimal("0"), ge=0)
    slippage_per_unit: Decimal = Field(default=Decimal("0"), ge=0)
    daily_realized_loss: Decimal = Field(default=Decimal("0"), ge=0)
    max_daily_loss_percent: Decimal = Field(default=Decimal("3"), gt=0, le=Decimal("10"))
    current_open_risk: Decimal = Field(default=Decimal("0"), ge=0)
    max_total_open_risk_percent: Decimal = Field(default=Decimal("3"), gt=0, le=Decimal("10"))
    max_lots: int = Field(default=100, ge=1, le=10000)

    @model_validator(mode="after")
    def validate_trade(self):
        if not self.contract.is_active:
            raise ValueError("Cannot size an inactive derivative contract")
        if self.contract.segment.value != "DERIVATIVES":
            raise ValueError("Position sizing requires a registered derivative contract")
        if self.contract.lot_size is None:
            raise ValueError("Derivative contract must have a valid lot_size")
        if self.direction == TradeDirection.BUY:
            if self.stop_loss_price >= self.entry_price:
                raise ValueError("BUY stop_loss_price must be below entry_price")
            if self.target_price <= self.entry_price:
                raise ValueError("BUY target_price must be above entry_price")
        else:
            if self.stop_loss_price <= self.entry_price:
                raise ValueError("SELL stop_loss_price must be above entry_price")
            if self.target_price >= self.entry_price:
                raise ValueError("SELL target_price must be below entry_price")
        if self.contract.instrument_type.value in {"FUTURE"} and self.margin_required_per_lot is None:
            raise ValueError("Futures sizing requires margin_required_per_lot from an authorized margin source")
        if self.direction == TradeDirection.SELL and self.contract.instrument_type.value == "OPTION" and self.margin_required_per_lot is None:
            raise ValueError("Short-option sizing requires margin_required_per_lot from an authorized margin source")
        return self
