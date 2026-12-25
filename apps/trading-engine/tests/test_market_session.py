from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.contracts.market_data import Candle, CandleInterval
from app.market_session import validate_derivative_candle_session


def make_candle(timestamp: datetime, interval: CandleInterval = CandleInterval.FIVE_MINUTES) -> Candle:
    return Candle(
        instrument_id="NSE:NIFTY:2027-01-28:25000:CE",
        interval=interval,
        timestamp=timestamp,
        open=Decimal("100"),
        high=Decimal("101"),
        low=Decimal("99"),
        close=Decimal("100"),
        volume=1000,
        source="SIMULATED",
    )


@pytest.mark.parametrize(
    "timestamp",
    [
        datetime(2026, 12, 25, 3, 45, tzinfo=timezone.utc),  # Christmas, 09:15 IST
        datetime(2027, 1, 26, 3, 45, tzinfo=timezone.utc),  # Republic Day, 09:15 IST
        datetime(2027, 3, 10, 3, 45, tzinfo=timezone.utc),  # Id-Ul-Fitr, 09:15 IST
    ],
)
def test_nse_fo_regular_session_rejects_official_weekday_holidays(timestamp):
    with pytest.raises(ValueError, match="NSE F&O market is closed"):
        validate_derivative_candle_session([make_candle(timestamp)], CandleInterval.FIVE_MINUTES)


def test_nse_fo_regular_session_rejects_daily_candles_on_holidays():
    daily = make_candle(
        datetime(2027, 1, 26, 0, 0, tzinfo=timezone.utc),
        CandleInterval.ONE_DAY,
    )
    with pytest.raises(ValueError, match="NSE F&O market is closed"):
        validate_derivative_candle_session([daily], CandleInterval.ONE_DAY)


def test_nse_fo_regular_session_rejects_muhurat_date_without_special_session_support():
    candle = make_candle(datetime(2027, 10, 29, 3, 45, tzinfo=timezone.utc))
    with pytest.raises(ValueError, match="Muhurat special session is not supported"):
        validate_derivative_candle_session([candle], CandleInterval.FIVE_MINUTES)


def test_nse_fo_regular_session_accepts_nonholiday_weekday():
    candle = make_candle(datetime(2027, 1, 27, 3, 45, tzinfo=timezone.utc))
    validate_derivative_candle_session([candle], CandleInterval.FIVE_MINUTES)
