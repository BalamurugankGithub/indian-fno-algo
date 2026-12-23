from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.contracts.strategy_signals import StrategySignalRequest
from app.contracts.market_data import Candle
from app.strategies.ema_crossover import generate_ema_crossover_signals


def make_candles(values):
    start = datetime(2026, 1, 1, 3, 45, tzinfo=timezone.utc)
    return [
        Candle(
            instrument_id="NSE:NIFTY:INDEX",
            interval="5m",
            timestamp=start + timedelta(minutes=5 * i),
            open=Decimal(value),
            high=Decimal(value) + 1,
            low=Decimal(value) - 1,
            close=Decimal(value),
            volume=1000,
            source="SIMULATED",
        )
        for i, value in enumerate(values)
    ]


def test_signals_are_close_confirmed_and_execution_is_next_candle():
    candles = make_candles(["10", "9", "8", "9", "11", "12", "11", "8", "7"])
    request = StrategySignalRequest(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        candles=candles,
        fast_period=2,
        slow_period=3,
    )
    result = generate_ema_crossover_signals(request)
    entries = [s for s in result["signals"] if s["action"] == "ENTER_LONG"]
    exits = [s for s in result["signals"] if s["action"] == "EXIT_LONG"]
    assert entries and exits
    entry = entries[0]
    assert entry["earliest_execution_timestamp"] > entry["signal_timestamp"]
    assert entry["execution_status"] == "NEXT_CANDLE_AVAILABLE"
    assert exits[0]["position_after_signal"] == "FLAT"


def test_last_signal_has_no_execution_timestamp_inside_input():
    candles = make_candles(["10", "9", "8", "9", "11"])
    result = generate_ema_crossover_signals(StrategySignalRequest(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        candles=candles,
        fast_period=2,
        slow_period=3,
    ))
    assert result["signals"][-1]["earliest_execution_timestamp"] is None
    assert result["signals"][-1]["execution_status"] == "NO_NEXT_CANDLE_IN_INPUT"
