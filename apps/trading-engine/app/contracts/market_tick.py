from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.contracts.market_data import DataSource


class MarketTick(BaseModel):
    """Normalized provider snapshot; provider token fields never escape adapter."""
    model_config = ConfigDict(extra="forbid")
    instrument_id: str = Field(min_length=1, max_length=100)
    timestamp: datetime
    received_at: datetime | None = None
    last_price: Decimal = Field(gt=0)
    bid_price: Decimal | None = Field(default=None, gt=0)
    ask_price: Decimal | None = Field(default=None, gt=0)
    bid_quantity: int | None = Field(default=None, ge=0)
    ask_quantity: int | None = Field(default=None, ge=0)
    last_quantity: int | None = Field(default=None, ge=0)
    cumulative_volume: int | None = Field(default=None, ge=0)
    open: Decimal | None = Field(default=None, gt=0)
    high: Decimal | None = Field(default=None, gt=0)
    low: Decimal | None = Field(default=None, gt=0)
    close: Decimal | None = Field(default=None, gt=0)
    open_interest: int | None = Field(default=None, ge=0)
    source: DataSource = DataSource.BROKER

    @model_validator(mode="after")
    def validate_snapshot(self):
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        if self.received_at is not None and (self.received_at.tzinfo is None or self.received_at.utcoffset() is None):
            raise ValueError("received_at must include a timezone")

        if (self.bid_price is None) != (self.ask_price is None):
            raise ValueError("bid_price and ask_price must be provided together")
        if self.bid_price is not None and self.ask_price is not None:
            if self.bid_price > self.ask_price:
                raise ValueError("bid_price cannot exceed ask_price")
        if (self.bid_quantity is None) != (self.ask_quantity is None):
            raise ValueError("bid_quantity and ask_quantity must be provided together")
        if self.bid_quantity is not None and self.bid_price is None:
            raise ValueError("depth quantities require a two-sided bid/ask quote")

        ohlc = (self.open, self.high, self.low, self.close)
        if any(value is not None for value in ohlc):
            if any(value is None for value in ohlc):
                raise ValueError("OHLC snapshot must provide open, high, low and close together")
            assert self.open is not None and self.high is not None
            assert self.low is not None and self.close is not None
            if self.high < max(self.open, self.close, self.low):
                raise ValueError("high must be greater than or equal to open, close and low")
            if self.low > min(self.open, self.close, self.high):
                raise ValueError("low must be less than or equal to open, close and high")
            if not self.low <= self.last_price <= self.high:
                raise ValueError("last_price must be within the snapshot high/low range")
        return self
