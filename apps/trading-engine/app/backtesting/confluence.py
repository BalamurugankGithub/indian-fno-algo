"""Cost-aware next-bar backtest for confluence strategy signals."""
from decimal import Decimal

from app.backtesting.engine import _drawdown, _fill_price, _order_costs
from app.contracts.backtesting import ConfluenceBacktestRequest
from app.strategies.confluence import generate_confluence_signals

ZERO = Decimal("0")


def run_confluence_backtest(request: ConfluenceBacktestRequest) -> dict:
    strategy_request = request.strategy
    candles = strategy_request.candles
    signals = generate_confluence_signals(strategy_request)["signals"]
    quantity = request.quantity
    costs = request.costs
    cash = request.starting_capital
    position = None
    pending_action = None
    trades: list[dict] = []
    equity_curve: list[dict] = []

    def close_position(index: int, raw_price: Decimal, reason: str) -> None:
        nonlocal cash, position
        exit_price = _fill_price(raw_price, "SELL", costs.slippage_bps)
        entry_price = position["entry_price"]
        gross = (exit_price - entry_price) * quantity
        exit_cost = _order_costs(exit_price, quantity, "SELL", costs)
        total_costs = position["entry_cost"] + exit_cost
        net = gross - total_costs
        # Return sale proceeds to cash; the entry premium was paid when opening.
        cash += exit_price * quantity - exit_cost
        trades.append({
            "direction": "LONG",
            "entry_signal_timestamp": position["entry_signal_timestamp"],
            "entry_timestamp": position["entry_timestamp"],
            "exit_signal_timestamp": position.get("exit_signal_timestamp"),
            "exit_timestamp": candles[index].timestamp,
            "entry_price": str(entry_price),
            "exit_price": str(exit_price),
            "quantity": quantity,
            "gross_pnl": str(gross),
            "total_costs": str(total_costs),
            "net_pnl": str(net),
            "exit_reason": reason,
        })
        position = None

    for index, candle in enumerate(candles):
        if pending_action is not None:
            action, reason, signal_timestamp = pending_action
            if action == "ENTER_LONG" and position is None:
                entry_price = _fill_price(candle.open, "BUY", costs.slippage_bps)
                entry_cost = _order_costs(entry_price, quantity, "BUY", costs)
                required_cash = entry_price * quantity + entry_cost
                if cash < required_cash:
                    raise ValueError(
                        "insufficient available capital for option premium and entry costs"
                    )
                cash -= required_cash
                position = {
                    "entry_price": entry_price,
                    "entry_cost": entry_cost,
                    "entry_signal_timestamp": signal_timestamp,
                    "entry_timestamp": candle.timestamp,
                }
            elif action == "EXIT_LONG" and position is not None:
                position["exit_signal_timestamp"] = signal_timestamp
                close_position(index, candle.open, reason)
            pending_action = None

        signal = signals[index]
        if index + 1 < len(candles) and signal["action"] in {"ENTER_LONG", "EXIT_LONG"}:
            pending_action = (
                signal["action"],
                signal["reason"],
                signal["signal_timestamp"],
            )

        # Cash excludes the premium while the long option is open. Mark the
        # position at market value to calculate account equity without double-counting.
        market_value = candle.close * quantity if position is not None else ZERO
        equity_curve.append({
            "timestamp": candle.timestamp,
            "equity": str(cash + market_value),
        })

    if position is not None:
        close_position(len(candles) - 1, candles[-1].close, "END_OF_DATA")
        equity_curve[-1]["equity"] = str(cash)

    wins = [Decimal(trade["net_pnl"]) for trade in trades if Decimal(trade["net_pnl"]) > ZERO]
    losses = [Decimal(trade["net_pnl"]) for trade in trades if Decimal(trade["net_pnl"]) < ZERO]
    gross_pnl = sum((Decimal(trade["gross_pnl"]) for trade in trades), ZERO)
    net_pnl = sum((Decimal(trade["net_pnl"]) for trade in trades), ZERO)
    total_costs = sum((Decimal(trade["total_costs"]) for trade in trades), ZERO)
    gross_losses = abs(sum(losses, ZERO))
    profit_factor = (
        sum(wins, ZERO) / gross_losses
        if gross_losses else (None if not wins else Decimal("Infinity"))
    )

    return {
        "schema_version": 1,
        "instrument_id": strategy_request.instrument_id,
        "interval": strategy_request.interval.value,
        "strategy": {
            "name": "EMA_RSI_VWAP_ATR_CONFLUENCE",
            "configuration": {
                "fast_period": strategy_request.fast_period,
                "slow_period": strategy_request.slow_period,
                "rsi_period": strategy_request.rsi_period,
                "atr_period": strategy_request.atr_period,
                "entry_rsi_min": str(strategy_request.entry_rsi_min),
                "entry_rsi_max": str(strategy_request.entry_rsi_max),
                "exit_rsi_below": str(strategy_request.exit_rsi_below),
                "require_vwap_confirmation": strategy_request.require_vwap_confirmation,
                "confirmation_interval": (
                    strategy_request.confirmation_interval.value
                    if strategy_request.confirmation_interval else None
                ),
                "stop_atr_multiple": str(strategy_request.stop_atr_multiple),
                "target_atr_multiple": str(strategy_request.target_atr_multiple),
            },
        },
        "summary": {
            "starting_capital": str(request.starting_capital),
            "ending_equity": str(cash),
            "gross_pnl": str(gross_pnl),
            "net_pnl": str(net_pnl),
            "total_costs": str(total_costs),
            "trade_count": len(trades),
            "win_rate": str(Decimal(len(wins)) / Decimal(len(trades))) if trades else "0",
            "average_win": str(sum(wins, ZERO) / len(wins)) if wins else None,
            "average_loss": str(sum(losses, ZERO) / len(losses)) if losses else None,
            "profit_factor": str(profit_factor) if profit_factor is not None else None,
            "max_drawdown": str(_drawdown(equity_curve)),
        },
        "trades": trades,
        "equity_curve": equity_curve,
        "execution_assumptions": {
            "signal_timing": "completed candle close",
            "fill_timing": "next candle open",
            "quantity_basis": "caller-supplied units",
            "capital": "long option premium and entry costs are reserved from available cash; unaffordable entries reject the backtest",
            "equity_valuation": "available cash plus open long-option market value; final position liquidated at final candle close",
            "slippage_bps": str(costs.slippage_bps),
            "brokerage_and_taxes": "configured cost model applied to each side",
            "stop_and_target": "confluence signals use close-confirmed reference levels; no intrabar stop fill is assumed",
            "end_of_data": "open position liquidated at final candle close",
            "execution_mode": "BACKTEST_ONLY",
        },
    }
