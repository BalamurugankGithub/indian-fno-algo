from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.contracts.market_data import DataSource


class MarketTick(BaseModel):
    """Normalized provider snapshot; provider token fields never escape adapter."""
    model_config = ConfigDict(extra="forbid")
    instrument_id: str = Field(min_length=1, max_length=100)
    timestamp: datetime
    last_price: Decimal = Field(ge=0)
    last_quantity: int | None = Field(default=None, ge=0)
    cumulative_volume: int | None = Field(default=None, ge=0)
    open: Decimal | None = Field(default=None, ge=0)
    high: Decimal | None = Field(default=None, ge=0)
    low: Decimal | None = Field(default=None, ge=0)
    close: Decimal | None = Field(default=None, ge=0)
    open_interest: int | None = Field(default=None, ge=0)
    source: DataSource = DataSource.BROKER

    @model_validator(mode="after")
    def validate_snapshot(self):
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        if self.high is not None and self.low is not None and self.high < self.low:
            raise ValueError("high cannot be lower than low")
        if self.open is not None and self.high is not None and self.open > self.high:
            raise ValueError("open cannot exceed high")
        if self.close is not None and self.low is not None and self.close < self.low:
            raise ValueError("close cannot be lower than low")
        return self
