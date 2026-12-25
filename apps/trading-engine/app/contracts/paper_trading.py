from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field, model_validator

from app.contracts.market_data import Candle, CandleInterval
from app.contracts.market_tick import MarketTick


class PaperOrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class PaperOrderStatus(str, Enum):
    PENDING = "PENDING"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class PaperAccountCreate(BaseModel):
    account_id: str = Field(min_length=1, max_length=64)
    starting_capital: Decimal = Field(gt=0)
    risk_percent: Decimal = Field(default=Decimal("1"), gt=0, le=Decimal("5"))
    max_daily_loss_percent: Decimal = Field(default=Decimal("3"), gt=0, le=Decimal("10"))
    max_total_open_risk_percent: Decimal = Field(default=Decimal("3"), gt=0, le=Decimal("10"))
    max_capital_usage_percent: Decimal = Field(default=Decimal("50"), gt=0, le=Decimal("100"))
    brokerage_per_order: Decimal = Field(default=Decimal("20"), ge=0)
    exchange_transaction_rate: Decimal = Field(default=Decimal("0"), ge=0)
    sebi_turnover_rate: Decimal = Field(default=Decimal("0"), ge=0)
    stt_sell_rate: Decimal = Field(default=Decimal("0"), ge=0)
    stamp_buy_rate: Decimal = Field(default=Decimal("0"), ge=0)
    gst_rate: Decimal = Field(default=Decimal("0"), ge=0)
    slippage_bps: Decimal = Field(default=Decimal("5"), ge=0, le=1000)


class PaperEntryOrderRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=64)
    client_order_id: str = Field(min_length=1, max_length=100)
    contract_id: str = Field(min_length=1, max_length=100)
    lots: int = Field(ge=1, le=1000)
    stop_loss_price: Decimal = Field(gt=0)
    target_price: Decimal = Field(gt=0)
    execution_timestamp: datetime | None = None
    execution_interval: CandleInterval | None = None

    @model_validator(mode="after")
    def validate_levels(self):
        if self.stop_loss_price >= self.target_price:
            raise ValueError("Long-option stop_loss_price must be below target_price")
        if (self.execution_timestamp is None) != (self.execution_interval is None):
            raise ValueError("execution_timestamp and execution_interval must be provided together")
        if self.execution_timestamp is not None and (self.execution_timestamp.tzinfo is None or self.execution_timestamp.utcoffset() is None):
            raise ValueError("execution_timestamp must include a timezone offset")
        return self


class PaperRiskPreviewRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=64)
    contract_id: str = Field(min_length=1, max_length=100)
    lots: int = Field(ge=1, le=1000)
    entry_price: Decimal = Field(gt=0)
    stop_loss_price: Decimal = Field(gt=0)
    target_price: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def validate_levels(self):
        if not self.stop_loss_price < self.entry_price < self.target_price:
            raise ValueError("Long-option levels must satisfy stop_loss < entry < target")
        return self


class PaperExitOrderRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=64)
    client_order_id: str = Field(min_length=1, max_length=100)
    position_id: str = Field(min_length=1, max_length=64)
    execution_timestamp: datetime | None = None
    execution_interval: CandleInterval | None = None

    @model_validator(mode="after")
    def validate_execution_timestamp(self):
        if (self.execution_timestamp is None) != (self.execution_interval is None):
            raise ValueError("execution_timestamp and execution_interval must be provided together")
        if self.execution_timestamp is not None and (self.execution_timestamp.tzinfo is None or self.execution_timestamp.utcoffset() is None):
            raise ValueError("execution_timestamp must include a timezone offset")
        return self


class PaperCandleProcessRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=64)
    candle: Candle


class PaperQuoteProcessRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=64)
    tick: MarketTick

    @model_validator(mode="after")
    def validate_executable_quote(self):
        if self.tick.received_at is None:
            raise ValueError("Quote must include a local receipt timestamp")
        if (
            self.tick.bid_price is None or self.tick.ask_price is None
            or self.tick.bid_quantity is None or self.tick.ask_quantity is None
            or self.tick.bid_quantity <= 0 or self.tick.ask_quantity <= 0
        ):
            raise ValueError("Quote must include positive two-sided top-of-book depth")
        return self


class PaperQuoteExecutionToggle(BaseModel):
    enabled: bool


class PaperOrderView(BaseModel):
    order_id: str
    account_id: str
    client_order_id: str
    contract_id: str
    side: PaperOrderSide
    lots: int
    quantity: int
    status: PaperOrderStatus
    rejection_reason: str | None = None
    fill_timestamp: datetime | None = None
    fill_price: Decimal | None = None


class PaperPositionView(BaseModel):
    position_id: str
    account_id: str
    contract_id: str
    lots: int
    quantity: int
    entry_price: Decimal
    stop_loss_price: Decimal
    target_price: Decimal
    open_risk: Decimal
    opened_at: datetime


class PaperAccountView(BaseModel):
    account_id: str
    starting_capital: Decimal
    available_cash: Decimal
    realized_pnl_today: Decimal
    open_risk: Decimal
    open_positions: int
    total_orders: int
