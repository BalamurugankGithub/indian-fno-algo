"""Shared India regular-session validation for derivative candles."""
from datetime import date, time, timedelta
from zoneinfo import ZoneInfo

from app.contracts.market_data import Candle, CandleInterval, Exchange

INDIA = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)

# Official NSE F&O regular-session closures published in circulars
# NSE/FAOP/71777 (2026) and NSE/FAOP/78112 (2027).
# The 2027-10-29 Muhurat date is excluded from the regular-session simulator;
# its special session timings are not implemented here.
NSE_FO_HOLIDAYS = {
    date(2026, 1, 26): "Republic Day",
    date(2026, 3, 3): "Holi",
    date(2026, 3, 26): "Shri Ram Navami",
    date(2026, 3, 31): "Shri Mahavir Jayanti",
    date(2026, 4, 3): "Good Friday",
    date(2026, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2026, 5, 1): "Maharashtra Day",
    date(2026, 5, 28): "Bakri Id",
    date(2026, 6, 26): "Muharram",
    date(2026, 9, 14): "Ganesh Chaturthi",
    date(2026, 10, 2): "Mahatma Gandhi Jayanti",
    date(2026, 10, 20): "Dussehra",
    date(2026, 11, 10): "Diwali-Balipratipada",
    date(2026, 11, 24): "Prakash Gurpurb Sri Guru Nanak Dev",
    date(2026, 12, 25): "Christmas",
    date(2027, 1, 26): "Republic Day",
    date(2027, 3, 10): "Id-Ul-Fitr (Ramadan Eid)",
    date(2027, 3, 22): "Holi",
    date(2027, 3, 26): "Good Friday",
    date(2027, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2027, 4, 15): "Shri Ram Navami",
    date(2027, 4, 19): "Shri Mahavir Jayanti",
    date(2027, 5, 17): "Bakri Id",
    date(2027, 6, 16): "Muharram",
    date(2027, 10, 29): "Diwali Laxmi Pujan (Muhurat special session)",
}
NSE_FO_SPECIAL_SESSION_DATES = {date(2027, 10, 29)}

def get_exchange_holiday(exchange: Exchange, session_date: date) -> tuple[str, bool] | None:
    """Return the bundled holiday name and special-session flag for an exchange date."""
    if exchange != Exchange.NSE:
        return None
    holiday = NSE_FO_HOLIDAYS.get(session_date)
    if holiday is None:
        return None
    return holiday, session_date in NSE_FO_SPECIAL_SESSION_DATES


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
    exchange: Exchange = Exchange.NSE,
    paper: bool = False,
) -> None:
    """Require weekday candles and keep each intraday bar inside 09:15–15:30 IST.

    Daily bars are exempt from clock-boundary checks because vendors use
    different timestamp conventions, but weekend- and holiday-dated bars are
    rejected. The bundled holiday calendar covers NSE F&O only for 2026–2027.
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
        if exchange == Exchange.NSE and local_start.date() in NSE_FO_HOLIDAYS:
            holiday = NSE_FO_HOLIDAYS[local_start.date()]
            if local_start.date() in NSE_FO_SPECIAL_SESSION_DATES:
                message = "NSE F&O Muhurat special session is not supported by the regular-session simulator"
            else:
                message = f"NSE F&O market is closed on {local_start.date().isoformat()} ({holiday})"
            if paper:
                raise ValueError(f"Paper candle is outside the regular trading session: {message}")
            raise ValueError(message)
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
