from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.contracts.market_data import Candle
from app.indicators.technical import (
    average_true_range,
    calculate_technical_indicators,
    exponential_moving_average,
    relative_strength_index,
    session_volume_weighted_average_price,
)


def candle(index, open_, high, low, close, volume=100, day=23, hour=9, minute=15):
    return Candle(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        timestamp=datetime(2026, 12, day, hour, minute + index * 5, tzinfo=timezone.utc),
        open=Decimal(str(open_)), high=Decimal(str(high)), low=Decimal(str(low)),
        close=Decimal(str(close)), volume=volume, source="SIMULATED",
    )


def test_ema_is_seeded_with_sma_then_uses_ema_multiplier():
    result = exponential_moving_average([Decimal("10"), Decimal("11"), Decimal("12"), Decimal("13")], 3)
    assert result[:2] == [None, None]
    assert result[2] == Decimal("11")
    assert result[3] == Decimal("12")


def test_rsi_wilder_handles_all_gains_and_flat_market():
    gains = relative_strength_index([Decimal(x) for x in ["10", "11", "12", "13"]], 2)
    flat = relative_strength_index([Decimal("10")] * 4, 2)
    assert gains[2:] == [Decimal("100"), Decimal("100")]
    assert flat[2:] == [Decimal("50"), Decimal("50")]


def test_vwap_uses_hlc3_and_resets_on_ist_session_date():
    candles = [
        candle(0, 10, 13, 9, 11, 100, day=23, hour=18, minute=30),
        candle(1, 11, 14, 10, 13, 100, day=23, hour=18, minute=35),
        candle(2, 20, 23, 19, 21, 100, day=24, hour=18, minute=30),
    ]
    result = session_volume_weighted_average_price(candles)
    assert result[0] == Decimal(11)
    assert abs(result[1] - (Decimal(35) / Decimal(3))) < Decimal("1e-25")
    assert result[2] == Decimal(21)


def test_atr_uses_true_range_and_wilder_smoothing():
    candles = [
        candle(0, 10, 12, 9, 11), candle(1, 11, 15, 10, 14),
        candle(2, 14, 16, 13, 15), candle(3, 15, 18, 14, 17),
    ]
    result = average_true_range(candles, 3)
    assert result[:2] == [None, None]
    assert abs(result[2] - (Decimal(11) / Decimal(3))) < Decimal("1e-25")
    assert abs(result[3] - (Decimal(34) / Decimal(9))) < Decimal("1e-25")


def test_calculation_aligns_indicators_to_candles_and_warmup_is_null():
    candles = [candle(0, 10, 12, 9, 11), candle(1, 11, 13, 10, 12), candle(2, 12, 14, 11, 13)]
    result = calculate_technical_indicators(candles, ema_periods=[2], rsi_period=2, atr_period=2)
    assert len(result) == 3
    assert result[0]["ema"]["2"] is None
    assert result[1]["ema"]["2"] == Decimal("11.5")
    assert result[2]["rsi"] == Decimal("100")
    assert result[0]["vwap"] is not None


def test_calculation_rejects_out_of_order_candles():
    candles = [candle(0, 10, 12, 9, 11), candle(1, 11, 13, 10, 12)]
    with pytest.raises(ValueError, match="strictly ordered"):
        calculate_technical_indicators(list(reversed(candles)), ema_periods=[2])



def test_ema_period_one_and_insufficient_history():
    values = [Decimal("10"), Decimal("12")]
    assert exponential_moving_average(values, 1) == values
    assert exponential_moving_average(values[:1], 2) == [None]


def test_indicator_periods_must_be_positive():
    with pytest.raises(ValueError, match="period must be at least 1"):
        exponential_moving_average([Decimal("10")], 0)
    with pytest.raises(ValueError, match="period must be at least 1"):
        relative_strength_index([Decimal("10")], 0)
    with pytest.raises(ValueError, match="period must be at least 1"):
        average_true_range([], 0)


def test_rsi_handles_all_losses_and_wilder_mixed_changes():
    losses = relative_strength_index(
        [Decimal("10"), Decimal("9"), Decimal("8"), Decimal("7")], 2
    )
    mixed = relative_strength_index(
        [Decimal("10"), Decimal("8"), Decimal("6"), Decimal("7"), Decimal("9")], 2
    )
    assert losses[2:] == [Decimal("0"), Decimal("0")]
    assert mixed[2] == Decimal("0")
    assert abs(mixed[3] - (Decimal("100") / Decimal("3"))) < Decimal("1e-25")
    assert abs(mixed[4] - (Decimal("500") / Decimal("7"))) < Decimal("1e-25")


def test_vwap_ignores_zero_volume_until_volume_is_available():
    candles = [
        candle(0, 10, 12, 9, 11, volume=0),
        candle(1, 11, 15, 10, 14, volume=100),
    ]
    result = session_volume_weighted_average_price(candles)
    assert result == [None, Decimal("13")]


def test_atr_includes_gaps_from_previous_close():
    candles = [
        candle(0, 10, 12, 9, 10),
        candle(1, 14, 16, 14, 15),
        candle(2, 16, 18, 15, 17),
    ]
    result = average_true_range(candles, 2)
    assert result[0] is None
    assert result[1] == Decimal("4.5")
    assert result[2] == Decimal("3.75")
