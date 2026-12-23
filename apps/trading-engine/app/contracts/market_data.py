from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Exchange(str, Enum):
    NSE = "NSE"


class MarketSegment(str, Enum):
    EQUITY = "EQUITY"
    DERIVATIVES = "DERIVATIVES"


class InstrumentType(str, Enum):
    INDEX = "INDEX"
    EQUITY = "EQUITY"
    FUTURE = "FUTURE"
    OPTION = "OPTION"


class OptionType(str, Enum):
    CALL = "CE"
    PUT = "PE"


class CandleInterval(str, Enum):
    ONE_MINUTE = "1m"
    THREE_MINUTES = "3m"
    FIVE_MINUTES = "5m"
    FIFTEEN_MINUTES = "15m"
    THIRTY_MINUTES = "30m"
    ONE_HOUR = "1h"
    ONE_DAY = "1d"


class DataSource(str, Enum):
    BROKER = "BROKER"
    MARKET_DATA_VENDOR = "MARKET_DATA_VENDOR"
    FILE_IMPORT = "FILE_IMPORT"
    SIMULATED = "SIMULATED"


class Instrument(BaseModel):
    """Canonical instrument identity; provider tokens belong in adapter mappings."""

    model_config = ConfigDict(extra="forbid")

    instrument_id: str = Field(min_length=1, max_length=100)
    exchange: Exchange = Exchange.NSE
    segment: MarketSegment
    instrument_type: InstrumentType
    trading_symbol: str = Field(min_length=1, max_length=100)
    underlying_symbol: str | None = Field(default=None, max_length=100)
    expiry_date: date | None = None
    strike_price: Decimal | None = Field(default=None, gt=0)
    option_type: OptionType | None = None
    lot_size: int | None = Field(default=None, gt=0)
    tick_size: Decimal = Field(gt=0)
    is_active: bool = True

    @model_validator(mode="after")
    def validate_derivative_fields(self):
        if self.instrument_type == InstrumentType.OPTION:
            if self.expiry_date is None or self.strike_price is None or self.option_type is None:
                raise ValueError("Options require expiry_date, strike_price and option_type")
        if self.instrument_type == InstrumentType.FUTURE and self.expiry_date is None:
            raise ValueError("Futures require expiry_date")
        if self.segment == MarketSegment.DERIVATIVES and self.instrument_type not in {
            InstrumentType.FUTURE, InstrumentType.OPTION
        }:
            raise ValueError("DERIVATIVES segment supports FUTURE or OPTION instruments")
        return self


class Candle(BaseModel):
    """Canonical OHLCV bar. timestamp is the bar-open time in UTC."""

    model_config = ConfigDict(extra="forbid")

    instrument_id: str = Field(min_length=1, max_length=100)
    interval: CandleInterval
    timestamp: datetime
    open: Decimal = Field(ge=0)
    high: Decimal = Field(ge=0)
    low: Decimal = Field(ge=0)
    close: Decimal = Field(ge=0)
    volume: int = Field(ge=0)
    source: DataSource

    @model_validator(mode="after")
    def validate_ohlc(self):
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must include a timezone; store normalized UTC")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("high must be greater than or equal to open, close and low")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("low must be less than or equal to open, close and high")
        return self
