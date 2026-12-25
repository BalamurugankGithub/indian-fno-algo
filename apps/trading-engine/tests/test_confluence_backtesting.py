from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.backtesting.confluence import run_confluence_backtest
from app.contracts.backtesting import ConfluenceBacktestRequest, CostModel
from app.contracts.market_data import Candle
from app.contracts.strategy_signals import ConfluenceStrategyRequest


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


def make_strategy(candles):
    return ConfluenceStrategyRequest(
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


def test_confluence_backtest_fills_only_at_next_candle_open_and_applies_costs():
    candles = make_candles([
        "100", "101", "100.5", "102", "101.5", "103",
        "102.5", "104", "103.5", "105", "90", "89",
    ])
    request = ConfluenceBacktestRequest(
        strategy=make_strategy(candles),
        starting_capital=Decimal("100000"),
        quantity=10,
        costs=CostModel(
            brokerage_per_order=Decimal("1"),
            slippage_bps=Decimal("10"),
        ),
    )

    result = run_confluence_backtest(request)

    assert result["summary"]["trade_count"] == 1
    trade = result["trades"][0]
    assert trade["entry_signal_timestamp"] == candles[3].timestamp
    assert trade["entry_timestamp"] == candles[4].timestamp
    assert trade["exit_signal_timestamp"] == candles[10].timestamp
    assert trade["exit_timestamp"] == candles[11].timestamp
    assert trade["exit_reason"] == "ATR_TRAILING_STOP_CLOSE"
    assert Decimal(trade["entry_price"]) > candles[4].open
    assert Decimal(trade["exit_price"]) < candles[11].open
    assert Decimal(trade["total_costs"]) > 0
    assert Decimal(result["summary"]["ending_equity"]) == (
        Decimal("100000") + Decimal(result["summary"]["net_pnl"])
    )
    assert result["execution_assumptions"]["fill_timing"] == "next candle open"
    assert result["execution_assumptions"]["execution_mode"] == "BACKTEST_ONLY"


def test_confluence_backtest_does_not_fill_last_candle_signal_without_next_bar():
    candles = make_candles(["100", "101", "100.5", "102"])
    strategy = ConfluenceStrategyRequest(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        candles=candles,
        fast_period=2,
        slow_period=3,
        rsi_period=2,
        atr_period=2,
        entry_rsi_min=Decimal("45"),
        entry_rsi_max=Decimal("100"),
        exit_rsi_below=Decimal("40"),
    )
    request = ConfluenceBacktestRequest(
        strategy=strategy,
        starting_capital=Decimal("100000"),
        quantity=1,
    )

    result = run_confluence_backtest(request)
    assert result["summary"]["trade_count"] == 0
    assert result["summary"]["ending_equity"] == "100000"


def test_confluence_backtest_rejects_option_entry_when_premium_exceeds_available_capital():
    candles = make_candles([
        "100", "101", "100.5", "102", "101.5", "103",
        "102.5", "104", "103.5", "105", "90", "89",
    ])
    request = ConfluenceBacktestRequest(
        strategy=make_strategy(candles),
        starting_capital=Decimal("1000"),
        quantity=10,
        costs=CostModel(brokerage_per_order=Decimal("1")),
    )

    import pytest
    with pytest.raises(ValueError, match="insufficient available capital"):
        run_confluence_backtest(request)


def test_confluence_backtest_uses_premium_cash_ledger_for_option_positions():
    candles = make_candles([
        "100", "101", "100.5", "102", "101.5", "103",
        "102.5", "104", "103.5", "105", "90", "89",
    ])
    request = ConfluenceBacktestRequest(
        strategy=make_strategy(candles),
        starting_capital=Decimal("10000"),
        quantity=10,
        costs=CostModel(brokerage_per_order=Decimal("1")),
    )

    result = run_confluence_backtest(request)

    assert Decimal(result["summary"]["ending_equity"]) == (
        Decimal("10000") + Decimal(result["summary"]["net_pnl"])
    )
    assert Decimal(result["equity_curve"][-1]["equity"]) == Decimal(
        result["summary"]["ending_equity"]
    )
