from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Exchange(str, Enum):
    NSE = "NSE"
    BSE = "BSE"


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
    TWENTY_FIVE_MINUTES = "25m"
    THIRTY_MINUTES = "30m"
    ONE_HOUR = "1h"
    ONE_DAY = "1d"
    ONE_WEEK = "1w"
    ONE_MONTH = "1M"


class DataSource(str, Enum):
    BROKER = "BROKER"
    MARKET_DATA_VENDOR = "MARKET_DATA_VENDOR"
    FILE_IMPORT = "FILE_IMPORT"
    SIMULATED = "SIMULATED"


class Instrument(BaseModel):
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
        if self.instrument_type == InstrumentType.OPTION and not all(
            (self.expiry_date, self.strike_price, self.option_type)
        ):
            raise ValueError("Options require expiry_date, strike_price and option_type")
        if self.instrument_type == InstrumentType.FUTURE and self.expiry_date is None:
            raise ValueError("Futures require expiry_date")
        if self.segment == MarketSegment.DERIVATIVES:
            if self.instrument_type not in {InstrumentType.FUTURE, InstrumentType.OPTION}:
                raise ValueError("DERIVATIVES segment supports FUTURE or OPTION instruments")
            if not self.underlying_symbol:
                raise ValueError("Derivative contracts require underlying_symbol")
            if self.lot_size is None:
                raise ValueError("Derivative contracts require lot_size")
            if self.instrument_type == InstrumentType.FUTURE and (self.strike_price is not None or self.option_type is not None):
                raise ValueError("Futures cannot define strike_price or option_type")
        elif self.instrument_type in {InstrumentType.FUTURE, InstrumentType.OPTION}:
            raise ValueError("FUTURE and OPTION instruments must use DERIVATIVES segment")
        elif any((self.expiry_date, self.strike_price, self.option_type, self.lot_size is not None)):
            raise ValueError("Non-derivative instruments cannot define derivative contract fields")
        return self


class Candle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument_id: str = Field(min_length=1, max_length=100)
    interval: CandleInterval
    timestamp: datetime  # bar-open time; normalized to UTC by ingestion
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
