from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.backtesting.confluence_walk_forward import _training_selection_score, run_confluence_walk_forward
from app.contracts.backtesting import (
    ConfluenceParameterSet,
    ConfluenceWalkForwardRequest,
)
from app.contracts.market_data import Candle
from app.contracts.strategy_signals import ConfluenceStrategyRequest


def make_candles(count):
    start = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    candles = []
    for index in range(count):
        price = Decimal("100") + Decimal(index) * Decimal("0.2") + Decimal((index % 5) - 2) * Decimal("0.15")
        candles.append(Candle(
            instrument_id="NSE:NIFTY:INDEX",
            interval="5m",
            timestamp=start + timedelta(minutes=5 * index),
            open=price,
            high=price + 1,
            low=price - 1,
            close=price,
            volume=1000,
            source="SIMULATED",
        ))
    return candles


def parameters(fast, slow):
    return ConfluenceParameterSet(
        fast_period=fast,
        slow_period=slow,
        entry_rsi_min=Decimal("45"),
        entry_rsi_max=Decimal("100"),
        exit_rsi_below=Decimal("40"),
        stop_atr_multiple=Decimal("1.5"),
        target_atr_multiple=Decimal("3"),
    )


def make_request(candles, **overrides):
    strategy = ConfluenceStrategyRequest(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        candles=candles,
        fast_period=2,
        slow_period=4,
        rsi_period=3,
        atr_period=3,
        entry_rsi_min=Decimal("45"),
        entry_rsi_max=Decimal("100"),
        exit_rsi_below=Decimal("40"),
    )
    values = {
        "strategy": strategy,
        "training_bars": 50,
        "testing_bars": 20,
        "step_bars": 20,
        "parameter_sets": [parameters(2, 4), parameters(3, 5)],
        "starting_capital": Decimal("1000000"),
        "quantity": 1,
    }
    values.update(overrides)
    return ConfluenceWalkForwardRequest(**values)


def test_walk_forward_optimizes_only_on_training_and_reports_separate_validation_folds():
    result = run_confluence_walk_forward(make_request(make_candles(90)))

    assert result["fold_count"] == 2
    assert result["methodology"]["training_and_validation_overlap"] is False
    assert result["methodology"]["selection"].startswith("parameters are selected using training")
    assert result["out_of_sample_summary"]["capital_resets_each_fold"] is True
    summary = result["out_of_sample_summary"]
    assert summary["win_count"] + summary["loss_count"] + summary["breakeven_count"] == summary["trade_count"]
    assert 0 <= Decimal(summary["profitable_fold_rate"]) <= 1
    assert summary["profitable_fold_count"] <= result["fold_count"]
    assert "average_win" in summary and "average_loss" in summary
    assert "best_fold_net_pnl" in summary and "worst_fold_net_pnl" in summary
    assert len(result["folds"]) == 2
    for fold in result["folds"]:
        assert fold["training_end"] < fold["validation_start"]
        assert fold["selected_parameters"]["fast_period"] in {2, 3}
        assert "net_pnl" in fold["validation_metrics"]


def test_walk_forward_rejects_overlapping_validation_windows():
    with pytest.raises(ValueError, match="step_bars must be at least testing_bars"):
        make_request(make_candles(90), step_bars=10)



def test_training_selection_score_penalizes_drawdown_in_currency_terms():
    capital = Decimal("100000")
    low_drawdown = _training_selection_score(Decimal("12000"), Decimal("0.05"), capital)
    high_drawdown = _training_selection_score(Decimal("15000"), Decimal("0.10"), capital)
    assert low_drawdown == Decimal("7000")
    assert high_drawdown == Decimal("5000")
    assert low_drawdown > high_drawdown


def test_training_selection_score_handles_zero_drawdown_and_losses():
    assert _training_selection_score(Decimal("2500"), Decimal("0"), Decimal("100000")) == Decimal("2500")
    assert _training_selection_score(Decimal("-1000"), Decimal("0.02"), Decimal("100000")) == Decimal("-3000")


def test_walk_forward_reports_drawdown_adjusted_training_selection():
    result = run_confluence_walk_forward(make_request(make_candles(90)))
    assert result["selection_objective"] == "MAX_TRAINING_DRAWDOWN_ADJUSTED_PNL"
    assert "fractional training max drawdown" in result["methodology"]["selection"]
    for fold in result["folds"]:
        metrics = fold["training_metrics"]
        expected = Decimal(metrics["net_pnl"]) - Decimal("1000000") * Decimal(metrics["max_drawdown"])
        assert Decimal(metrics["selection_score"]) == expected
