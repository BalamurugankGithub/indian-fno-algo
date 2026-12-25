from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.contracts.market_data import Candle
from app.contracts.strategy_signals import ConfluenceStrategyRequest
from app.strategies.confluence import generate_confluence_signals


def make_candles(values):
    start = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    return [
        Candle(
            instrument_id="NSE:NIFTY:INDEX",
            interval="5m",
            timestamp=start + timedelta(minutes=5 * index),
            open=Decimal(value),
            high=Decimal(value) + 1,
            low=Decimal(value) - 1,
            close=Decimal(value),
            volume=1000,
            source="SIMULATED",
        )
        for index, value in enumerate(values)
    ]


def test_confluence_strategy_requires_ema_rsi_vwap_and_uses_atr_reference_levels():
    candles = make_candles([
        "100", "101", "100.5", "102", "101.5", "103",
        "102.5", "104", "103.5", "105", "90",
    ])
    request = ConfluenceStrategyRequest(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        candles=candles,
        fast_period=2,
        slow_period=4,
        rsi_period=3,
        atr_period=3,
        entry_rsi_min=Decimal("50"),
        entry_rsi_max=Decimal("90"),
        exit_rsi_below=Decimal("45"),
        stop_atr_multiple=Decimal("1.5"),
        target_atr_multiple=Decimal("20"),
    )

    result = generate_confluence_signals(request)
    entries = [item for item in result["signals"] if item["action"] == "ENTER_LONG"]
    exits = [item for item in result["signals"] if item["action"] == "EXIT_LONG"]

    assert entries
    assert entries[0]["reason"] == "EMA_RSI_VWAP_CONFLUENCE"
    assert entries[0]["signal_timestamp"] == candles[3].timestamp
    assert Decimal(entries[0]["reference_stop_loss"]) < candles[3].close
    assert Decimal(entries[0]["reference_target"]) > candles[3].close
    assert exits
    assert exits[-1]["reason"] == "ATR_TRAILING_STOP_CLOSE"
    assert exits[-1]["position_after_signal"] == "FLAT"
    assert exits[-1]["earliest_execution_timestamp"] is None
    assert "does not submit or simulate orders" in result["execution_policy"]


def test_confluence_strategy_can_disable_vwap_filter():
    candles = make_candles(["100", "101", "100.5", "102", "101.5", "103"])
    request = ConfluenceStrategyRequest(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        candles=candles,
        fast_period=2,
        slow_period=4,
        rsi_period=3,
        atr_period=3,
        entry_rsi_min=Decimal("50"),
        entry_rsi_max=Decimal("90"),
        exit_rsi_below=Decimal("45"),
        require_vwap_confirmation=False,
    )
    result = generate_confluence_signals(request)
    assert result["strategy"]["require_vwap_confirmation"] is False
    assert any(item["action"] == "ENTER_LONG" for item in result["signals"])


def test_confluence_request_rejects_invalid_rsi_threshold_order():
    candles = make_candles(["100", "101", "100.5", "102", "101.5"])
    try:
        ConfluenceStrategyRequest(
            instrument_id="NSE:NIFTY:INDEX",
            interval="5m",
            candles=candles,
            fast_period=2,
            slow_period=4,
            rsi_period=3,
            atr_period=3,
            entry_rsi_min=Decimal("50"),
            entry_rsi_max=Decimal("90"),
            exit_rsi_below=Decimal("55"),
        )
    except ValueError as exc:
        assert "exit_rsi_below must be lower than entry_rsi_min" in str(exc)
    else:
        raise AssertionError("Invalid RSI threshold order must be rejected")


def test_higher_timeframe_confirmation_uses_only_completed_bars():
    base_values = [
        "100", "101", "100.5", "102", "101.5", "103",
        "102.5", "104", "103.5", "105", "104.5", "106",
    ]
    base_candles = make_candles(base_values)
    htf_start = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    htf_values = ["100", "101", "102", "103", "104"]
    confirmation_candles = [
        Candle(
            instrument_id="NSE:NIFTY:INDEX",
            interval="15m",
            timestamp=htf_start + timedelta(minutes=15 * index),
            open=Decimal(value),
            high=Decimal(value) + 1,
            low=Decimal(value) - 1,
            close=Decimal(value),
            volume=3000,
            source="SIMULATED",
        )
        for index, value in enumerate(htf_values)
    ]
    request = ConfluenceStrategyRequest(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        candles=base_candles,
        fast_period=2,
        slow_period=3,
        rsi_period=2,
        atr_period=2,
        entry_rsi_min=Decimal("45"),
        entry_rsi_max=Decimal("100"),
        exit_rsi_below=Decimal("40"),
        confirmation_interval="15m",
        confirmation_candles=confirmation_candles,
    )

    result = generate_confluence_signals(request)
    # The 09:30 higher-timeframe bar closes at 09:45. It must not be used
    # by the 09:35 base candle, but is available at the 09:40 base close.
    assert result["signals"][4]["confirmation_candle_timestamp"] == confirmation_candles[0].timestamp
    assert result["signals"][5]["confirmation_candle_timestamp"] == confirmation_candles[1].timestamp
    assert result["strategy"]["multi_timeframe_confirmation"] is True
    assert any(item["action"] == "ENTER_LONG" for item in result["signals"])


def test_confirmation_interval_must_be_higher_than_strategy_interval():
    candles = make_candles(["100", "101", "100.5", "102", "101.5"])
    confirmation = make_candles(["100", "101", "100.5", "102", "101.5"])
    confirmation = [
        candle.model_copy(update={"interval": "5m"}) for candle in confirmation
    ]
    try:
        ConfluenceStrategyRequest(
            instrument_id="NSE:NIFTY:INDEX",
            interval="5m",
            candles=candles,
            fast_period=2,
            slow_period=3,
            rsi_period=2,
            atr_period=2,
            confirmation_interval="5m",
            confirmation_candles=confirmation,
        )
    except ValueError as exc:
        assert "confirmation_interval must be higher" in str(exc)
    else:
        raise AssertionError("Same-timeframe confirmation must be rejected")
