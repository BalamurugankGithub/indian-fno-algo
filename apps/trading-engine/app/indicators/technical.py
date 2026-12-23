from decimal import Decimal
from zoneinfo import ZoneInfo

from app.contracts.market_data import Candle

IST = ZoneInfo("Asia/Kolkata")
ZERO = Decimal("0")
ONE = Decimal("1")


def exponential_moving_average(values: list[Decimal], period: int) -> list[Decimal | None]:
    """EMA seeded with the SMA of the first complete period."""
    if period < 1:
        raise ValueError("period must be at least 1")
    result: list[Decimal | None] = [None] * len(values)
    if len(values) < period:
        return result
    previous = sum(values[:period], ZERO) / Decimal(period)
    result[period - 1] = previous
    multiplier = Decimal(2) / Decimal(period + 1)
    for index in range(period, len(values)):
        previous = (values[index] - previous) * multiplier + previous
        result[index] = previous
    return result


def relative_strength_index(values: list[Decimal], period: int = 14) -> list[Decimal | None]:
    """Wilder RSI. The first value appears after 'period' price changes."""
    if period < 1:
        raise ValueError("period must be at least 1")
    result: list[Decimal | None] = [None] * len(values)
    if len(values) <= period:
        return result

    changes = [current - previous for previous, current in zip(values, values[1:])]
    gains = [max(change, ZERO) for change in changes]
    losses = [max(-change, ZERO) for change in changes]
    average_gain = sum(gains[:period], ZERO) / Decimal(period)
    average_loss = sum(losses[:period], ZERO) / Decimal(period)

    def value(gain: Decimal, loss: Decimal) -> Decimal:
        if loss == ZERO:
            return Decimal("50") if gain == ZERO else Decimal("100")
        if gain == ZERO:
            return ZERO
        return Decimal("100") - Decimal("100") / (ONE + gain / loss)

    result[period] = value(average_gain, average_loss)
    for index in range(period + 1, len(values)):
        change_index = index - 1
        average_gain = (average_gain * Decimal(period - 1) + gains[change_index]) / Decimal(period)
        average_loss = (average_loss * Decimal(period - 1) + losses[change_index]) / Decimal(period)
        result[index] = value(average_gain, average_loss)
    return result


def session_volume_weighted_average_price(candles: list[Candle]) -> list[Decimal | None]:
    """HLC3 VWAP, reset at each Indian exchange session date."""
    result: list[Decimal | None] = []
    active_session = None
    cumulative_pv = ZERO
    cumulative_volume = ZERO
    for candle in candles:
        session_date = candle.timestamp.astimezone(IST).date()
        if session_date != active_session:
            active_session = session_date
            cumulative_pv = ZERO
            cumulative_volume = ZERO
        typical_price = (candle.high + candle.low + candle.close) / Decimal(3)
        if candle.volume > 0:
            volume = Decimal(candle.volume)
            cumulative_pv += typical_price * volume
            cumulative_volume += volume
        result.append(cumulative_pv / cumulative_volume if cumulative_volume > ZERO else None)
    return result


def average_true_range(candles: list[Candle], period: int = 14) -> list[Decimal | None]:
    """Wilder ATR, seeded with the simple average of the first period true ranges."""
    if period < 1:
        raise ValueError("period must be at least 1")
    result: list[Decimal | None] = [None] * len(candles)
    if len(candles) < period:
        return result
    true_ranges: list[Decimal] = []
    previous_close = None
    for candle in candles:
        high_low = candle.high - candle.low
        if previous_close is None:
            true_range = high_low
        else:
            true_range = max(high_low, abs(candle.high - previous_close), abs(candle.low - previous_close))
        true_ranges.append(true_range)
        previous_close = candle.close
    current_atr = sum(true_ranges[:period], ZERO) / Decimal(period)
    result[period - 1] = current_atr
    for index in range(period, len(candles)):
        current_atr = (current_atr * Decimal(period - 1) + true_ranges[index]) / Decimal(period)
        result[index] = current_atr
    return result


def calculate_technical_indicators(
    candles: list[Candle],
    ema_periods: list[int] | None = None,
    rsi_period: int = 14,
    atr_period: int = 14,
) -> list[dict]:
    """Calculate aligned indicator values for an ordered candle series."""
    if not candles:
        raise ValueError("at least one candle is required")
    instrument_id, interval = candles[0].instrument_id, candles[0].interval
    previous_timestamp = None
    for candle in candles:
        if candle.instrument_id != instrument_id or candle.interval != interval:
            raise ValueError("all candles must have the same instrument_id and interval")
        if previous_timestamp is not None and candle.timestamp <= previous_timestamp:
            raise ValueError("candles must be strictly ordered by timestamp ascending")
        previous_timestamp = candle.timestamp

    periods = ema_periods if ema_periods is not None else [9, 20, 50, 200]
    if not periods or any(period < 1 for period in periods) or len(set(periods)) != len(periods):
        raise ValueError("ema_periods must contain unique positive integers")
    if rsi_period < 1 or atr_period < 1:
        raise ValueError("RSI and ATR periods must be positive")

    closes = [candle.close for candle in candles]
    emas = {period: exponential_moving_average(closes, period) for period in periods}
    rsis = relative_strength_index(closes, rsi_period)
    vwaps = session_volume_weighted_average_price(candles)
    atrs = average_true_range(candles, atr_period)
    return [{
        "timestamp": candle.timestamp,
        "close": candle.close,
        "ema": {str(period): emas[period][index] for period in periods},
        "rsi": rsis[index],
        "vwap": vwaps[index],
        "atr": atrs[index],
    } for index, candle in enumerate(candles)]
