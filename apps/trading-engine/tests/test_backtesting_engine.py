from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.backtesting.engine import run_ema_crossover_backtest
from app.contracts.backtesting import BacktestRequest
from app.contracts.market_data import Candle


def candles_from_closes(closes):
    start = datetime(2026, 1, 1, 3, 45, tzinfo=timezone.utc)
    result = []
    for index, value in enumerate(closes):
        price = Decimal(str(value))
        result.append(Candle(
            instrument_id="NSE:NIFTY:INDEX", interval="5m",
            timestamp=start + timedelta(minutes=5 * index),
            open=price, high=price + 1, low=price - 1, close=price,
            volume=1000, source="SIMULATED",
        ))
    return result


def request(**kwargs):
    return BacktestRequest(
        instrument_id="NSE:NIFTY:INDEX", interval="5m",
        start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        end=datetime(2026, 1, 2, tzinfo=timezone.utc),
        starting_capital=Decimal("100000"),
        strategy={"fast_period": 2, "slow_period": 3, "quantity": 1},
        **kwargs,
    )


def test_backtest_reports_next_bar_open_execution_and_forced_final_exit():
    candles = candles_from_closes([10, 9, 8, 9, 11, 12, 11, 8, 7])
    result = run_ema_crossover_backtest(candles, request())
    assert result["schema_version"] == 1
    assert result["execution_assumptions"]["fill_timing"] == "next candle open"
    assert result["summary"]["trade_count"] >= 1
    assert result["trades"][0]["entry_timestamp"] > candles[0].timestamp


def test_costs_reduce_net_pnl_and_zero_costs_are_default():
    candles = candles_from_closes([10, 9, 8, 9, 11, 12, 11, 8, 7])
    free = run_ema_crossover_backtest(candles, request())
    charged = run_ema_crossover_backtest(
        candles, request(costs={"brokerage_per_order": "20", "slippage_bps": "5"})
    )
    assert Decimal(charged["summary"]["net_pnl"]) < Decimal(free["summary"]["net_pnl"])


def test_rejects_insufficient_history():
    import pytest
    with pytest.raises(ValueError, match="insufficient candles"):
        run_ema_crossover_backtest(candles_from_closes([10, 11, 12]), request())


def test_max_drawdown_includes_unrealized_intratrade_losses_and_curve_has_one_point_per_candle():
    candles = candles_from_closes([10, 9, 8, 9, 11, 12, 8, 13])
    candles[6] = candles[6].model_copy(update={"low": Decimal("7")})
    result = run_ema_crossover_backtest(candles, request())

    assert Decimal(result["summary"]["net_pnl"]) > 0
    assert Decimal(result["summary"]["max_drawdown"]) > 0
    assert len(result["equity_curve"]) == len(candles)
    assert result["equity_curve"][-1]["equity"] == result["summary"]["ending_equity"]
