"""Rolling train/validation evaluation with parameter selection confined to training."""
from decimal import Decimal

from app.backtesting.confluence import run_confluence_backtest
from app.contracts.backtesting import (
    ConfluenceBacktestRequest,
    ConfluenceParameterSet,
    ConfluenceWalkForwardRequest,
)
from app.contracts.strategy_signals import ConfluenceStrategyRequest

ZERO = Decimal("0")


def _training_selection_score(net_pnl: Decimal, max_drawdown: Decimal, starting_capital: Decimal) -> Decimal:
    """Reward net profit while charging one currency unit per unit of capital drawdown."""
    return net_pnl - (starting_capital * max_drawdown)


def _strategy_for_window(
    base: ConfluenceStrategyRequest,
    candles,
    parameters: ConfluenceParameterSet,
) -> ConfluenceStrategyRequest:
    return ConfluenceStrategyRequest(
        instrument_id=base.instrument_id,
        interval=base.interval,
        candles=candles,
        fast_period=parameters.fast_period,
        slow_period=parameters.slow_period,
        rsi_period=base.rsi_period,
        atr_period=base.atr_period,
        entry_rsi_min=parameters.entry_rsi_min,
        entry_rsi_max=parameters.entry_rsi_max,
        exit_rsi_below=parameters.exit_rsi_below,
        require_vwap_confirmation=base.require_vwap_confirmation,
        stop_atr_multiple=parameters.stop_atr_multiple,
        target_atr_multiple=parameters.target_atr_multiple,
        confirmation_interval=base.confirmation_interval,
        confirmation_candles=base.confirmation_candles,
    )


def run_confluence_walk_forward(request: ConfluenceWalkForwardRequest) -> dict:
    candles = request.strategy.candles
    step = request.step_bars or request.testing_bars
    folds = []
    out_of_sample_trades = []
    total_net_pnl = ZERO
    total_gross_pnl = ZERO
    total_costs = ZERO
    total_trade_count = 0
    total_wins = 0
    fold_drawdowns = []

    fold_start = 0
    fold_number = 1
    while fold_start + request.training_bars + request.testing_bars <= len(candles):
        train_end = fold_start + request.training_bars
        test_end = train_end + request.testing_bars
        training_candles = candles[fold_start:train_end]
        validation_candles = candles[train_end:test_end]

        candidates = []
        for parameters in request.parameter_sets:
            train_strategy = _strategy_for_window(
                request.strategy, training_candles, parameters
            )
            training_result = run_confluence_backtest(ConfluenceBacktestRequest(
                strategy=train_strategy,
                starting_capital=request.starting_capital,
                quantity=request.quantity,
                costs=request.costs,
            ))
            summary = training_result["summary"]
            candidates.append({
                "parameters": parameters,
                "result": training_result,
                "net_pnl": Decimal(summary["net_pnl"]),
                "max_drawdown": Decimal(summary["max_drawdown"]),
                "trade_count": int(summary["trade_count"]),
                "selection_score": _training_selection_score(Decimal(summary["net_pnl"]), Decimal(summary["max_drawdown"]), request.starting_capital),
            })

        # Training-only objective: net P&L less capital-weighted fractional drawdown.
        # Validation data is not consulted until the selected parameters are frozen.
        best = max(
            candidates,
            key=lambda item: (
                item["selection_score"],
                item["net_pnl"],
                -item["max_drawdown"],
                item["trade_count"],
            ),
        )
        validation_strategy = _strategy_for_window(
            request.strategy, validation_candles, best["parameters"]
        )
        validation_result = run_confluence_backtest(ConfluenceBacktestRequest(
            strategy=validation_strategy,
            starting_capital=request.starting_capital,
            quantity=request.quantity,
            costs=request.costs,
        ))
        validation_summary = validation_result["summary"]
        validation_trades = [
            {"fold": fold_number, **trade}
            for trade in validation_result["trades"]
        ]
        out_of_sample_trades.extend(validation_trades)

        fold_net = Decimal(validation_summary["net_pnl"])
        fold_gross = Decimal(validation_summary["gross_pnl"])
        fold_costs = Decimal(validation_summary["total_costs"])
        fold_trade_count = int(validation_summary["trade_count"])
        fold_wins = sum(
            1 for trade in validation_result["trades"]
            if Decimal(trade["net_pnl"]) > ZERO
        )
        total_net_pnl += fold_net
        total_gross_pnl += fold_gross
        total_costs += fold_costs
        total_trade_count += fold_trade_count
        total_wins += fold_wins
        fold_drawdowns.append(Decimal(validation_summary["max_drawdown"]))

        folds.append({
            "fold": fold_number,
            "training_start": training_candles[0].timestamp,
            "training_end": training_candles[-1].timestamp,
            "validation_start": validation_candles[0].timestamp,
            "validation_end": validation_candles[-1].timestamp,
            "selected_parameters": best["parameters"].model_dump(mode="json"),
            "training_metrics": {
                "net_pnl": str(best["net_pnl"]),
                "max_drawdown": str(best["max_drawdown"]),
                "trade_count": best["trade_count"],
                "selection_score": str(best["selection_score"]),
            },
            "validation_metrics": validation_summary,
            "validation_trade_count": fold_trade_count,
        })

        fold_number += 1
        fold_start += step

    total_losses = sum(
        (abs(Decimal(trade["net_pnl"])) for trade in out_of_sample_trades
         if Decimal(trade["net_pnl"]) < ZERO),
        ZERO,
    )
    winning_pnl = sum(
        (Decimal(trade["net_pnl"]) for trade in out_of_sample_trades
         if Decimal(trade["net_pnl"]) > ZERO),
        ZERO,
    )
    profit_factor = (
        winning_pnl / total_losses
        if total_losses else (None if winning_pnl == ZERO else Decimal("Infinity"))
    )
    losing_trades = [
        Decimal(trade["net_pnl"]) for trade in out_of_sample_trades
        if Decimal(trade["net_pnl"]) < ZERO
    ]
    breakeven_trade_count = sum(
        1 for trade in out_of_sample_trades
        if Decimal(trade["net_pnl"]) == ZERO
    )
    average_win = winning_pnl / Decimal(total_wins) if total_wins else None
    average_loss = sum(losing_trades, ZERO) / Decimal(len(losing_trades)) if losing_trades else None
    fold_pnls = [Decimal(fold["validation_metrics"]["net_pnl"]) for fold in folds]
    profitable_fold_count = sum(1 for pnl in fold_pnls if pnl > ZERO)
    return {
        "schema_version": 1,
        "instrument_id": request.strategy.instrument_id,
        "interval": request.strategy.interval.value,
        "fold_count": len(folds),
        "selection_objective": "MAX_TRAINING_DRAWDOWN_ADJUSTED_PNL",
        "out_of_sample_summary": {
            "net_pnl": str(total_net_pnl),
            "gross_pnl": str(total_gross_pnl),
            "total_costs": str(total_costs),
            "trade_count": total_trade_count,
            "win_count": total_wins,
            "loss_count": len(losing_trades),
            "breakeven_count": breakeven_trade_count,
            "win_rate": str(Decimal(total_wins) / Decimal(total_trade_count)) if total_trade_count else "0",
            "average_win": str(average_win) if average_win is not None else None,
            "average_loss": str(average_loss) if average_loss is not None else None,
            "profit_factor": str(profit_factor) if profit_factor is not None else None,
            "profitable_fold_count": profitable_fold_count,
            "profitable_fold_rate": str(Decimal(profitable_fold_count) / Decimal(len(fold_pnls))) if fold_pnls else "0",
            "best_fold_net_pnl": str(max(fold_pnls)) if fold_pnls else "0",
            "worst_fold_net_pnl": str(min(fold_pnls)) if fold_pnls else "0",
            "max_fold_drawdown": str(max(fold_drawdowns)) if fold_drawdowns else "0",
            "capital_per_fold": str(request.starting_capital),
            "capital_resets_each_fold": True,
        },
        "folds": folds,
        "out_of_sample_trades": out_of_sample_trades,
        "methodology": {
            "training_bars": request.training_bars,
            "testing_bars": request.testing_bars,
            "step_bars": step,
            "parameter_set_count": len(request.parameter_sets),
            "training_and_validation_overlap": False,
            "indicator_warmup": "each training and validation window is evaluated independently; indicators warm up only on that window",
            "selection": "parameters are selected using training data only by maximizing net P&L minus starting capital multiplied by fractional training max drawdown; ties prefer higher net P&L, lower drawdown, then more trades; validation data is never used for selection",
            "higher_timeframe": (
                "completed higher-timeframe bars only"
                if request.strategy.confirmation_candles is not None else "disabled"
            ),
            "execution": "next candle open with configured costs; backtest only",
        },
    }
