from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.contracts.market_data import (
    Candle, CandleInterval, DataSource, Exchange, Instrument, InstrumentType,
    MarketSegment, OptionType,
)


def test_valid_nifty_option_contract():
    instrument = Instrument(
        instrument_id="NSE:NIFTY:2027-01-28:25000:CE",
        exchange=Exchange.NSE,
        segment=MarketSegment.DERIVATIVES,
        instrument_type=InstrumentType.OPTION,
        trading_symbol="NIFTY27JAN25000CE",
        underlying_symbol="NIFTY",
        expiry_date=date(2027, 1, 28),
        strike_price=Decimal("25000"),
        option_type=OptionType.CALL,
        lot_size=65,
        tick_size=Decimal("0.05"),
    )
    assert instrument.instrument_type == InstrumentType.OPTION


def test_option_requires_expiry_strike_and_type():
    with pytest.raises(ValidationError):
        Instrument(
            instrument_id="bad-option", segment="DERIVATIVES", instrument_type="OPTION",
            trading_symbol="NIFTYCE", tick_size=Decimal("0.05"),
        )


def test_valid_candle_requires_timezone_and_consistent_ohlc():
    candle = Candle(
        instrument_id="NSE:NIFTY:INDEX", interval=CandleInterval.FIVE_MINUTES,
        timestamp=datetime(2026, 12, 23, 9, 15, tzinfo=timezone.utc),
        open=Decimal("25000"), high=Decimal("25020"), low=Decimal("24990"),
        close=Decimal("25010"), volume=1000, source=DataSource.FILE_IMPORT,
    )
    assert candle.high == Decimal("25020")


def test_candle_rejects_invalid_ohlc():
    with pytest.raises(ValidationError):
        Candle(
            instrument_id="NSE:NIFTY:INDEX", interval="5m",
            timestamp=datetime(2026, 12, 23, 9, 15, tzinfo=timezone.utc),
            open=Decimal("25000"), high=Decimal("24900"), low=Decimal("24800"),
            close=Decimal("25010"), volume=1000, source="FILE_IMPORT",
        )


def test_candle_rejects_timezone_naive_timestamp():
    with pytest.raises(ValidationError):
        Candle(
            instrument_id="NSE:NIFTY:INDEX", interval="5m",
            timestamp=datetime(2026, 12, 23, 9, 15), open=100, high=105,
            low=95, close=101, volume=10, source="SIMULATED",
        )
