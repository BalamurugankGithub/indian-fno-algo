"""Shared India regular-session validation for derivative candles."""
from datetime import time, timedelta
from zoneinfo import ZoneInfo

from app.contracts.market_data import Candle, CandleInterval

INDIA = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
INTRADAY_INTERVAL_DURATIONS = {
    CandleInterval.ONE_MINUTE: timedelta(minutes=1),
    CandleInterval.THREE_MINUTES: timedelta(minutes=3),
    CandleInterval.FIVE_MINUTES: timedelta(minutes=5),
    CandleInterval.FIFTEEN_MINUTES: timedelta(minutes=15),
    CandleInterval.THIRTY_MINUTES: timedelta(minutes=30),
    CandleInterval.ONE_HOUR: timedelta(hours=1),
}


def validate_derivative_candle_session(
    candles: list[Candle],
    interval: CandleInterval,
    *,
    paper: bool = False,
) -> None:
    """Require weekday candles and keep each intraday bar inside 09:15–15:30 IST.

    Daily bars are exempt from clock-boundary checks because vendors use
    different timestamp conventions, but weekend-dated bars are still rejected.
    Exchange holidays and special sessions require a separate exchange calendar.
    """
    duration = INTRADAY_INTERVAL_DURATIONS.get(interval)
    for candle in candles:
        local_start = candle.timestamp.astimezone(INDIA)
        if local_start.weekday() >= 5:
            if paper:
                raise ValueError(
                    "Paper candle is outside the regular trading session: weekends are not trading days"
                )
            raise ValueError(
                "Intraday derivative candles must fall on a weekday; weekends are not trading days"
            )
        if duration is None:
            continue

        local_end = local_start + duration
        if local_start.time().replace(tzinfo=None) < SESSION_OPEN:
            if paper:
                raise ValueError(
                    "Paper candle is outside the regular trading session (09:15–15:30 Asia/Kolkata)"
                )
            raise ValueError(
                "Intraday derivative candles must start at or after 09:15 Asia/Kolkata"
            )
        if local_end.time().replace(tzinfo=None) > SESSION_CLOSE or (
            local_end.date() != local_start.date()
        ):
            if paper:
                raise ValueError(
                    "Paper candle is outside the regular trading session (09:15–15:30 Asia/Kolkata)"
                )
            raise ValueError(
                "Intraday derivative candles must finish by 15:30 Asia/Kolkata"
            )
