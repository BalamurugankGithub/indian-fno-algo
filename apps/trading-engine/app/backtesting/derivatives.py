from decimal import Decimal

from app.backtesting.engine import _drawdown, _fill_price, _order_costs
from app.contracts.derivative_backtesting import DerivativeBacktestRequest
from app.contracts.market_data import Candle, Instrument, InstrumentType
from app.market_session import validate_derivative_candle_session

ZERO = Decimal("0")


def run_long_option_backtest(
    candles: list[Candle],
    contract: Instrument,
    request: DerivativeBacktestRequest,
) -> dict:
    """Backtest long-option EMA crossovers using registered lot size and contract candles."""
    if contract.instrument_type != InstrumentType.OPTION:
        raise ValueError("Initial derivative backtesting supports OPTION contracts only")
    if contract.segment.value != "DERIVATIVES":
        raise ValueError("Backtesting requires a registered derivative contract")
    if contract.lot_size is None or contract.lot_size <= 0:
        raise ValueError("Registered contract must have a valid lot_size")
    if len(candles) < request.slow_period + 1:
        raise ValueError("insufficient candles: provide at least slow_period + 1 bars")

    previous = None
    for candle in candles:
        if candle.instrument_id != contract.instrument_id or candle.interval != request.interval:
            raise ValueError("all candles must match the registered contract and requested interval")
        if previous is not None and candle.timestamp <= previous:
            raise ValueError("candles must be strictly ordered oldest first")
        previous = candle.timestamp

    validate_derivative_candle_session(candles, request.interval, exchange=contract.exchange)
    closes = [c.close for c in candles]
    from app.indicators.technical import exponential_moving_average
    fast = exponential_moving_average(closes, request.fast_period)
    slow = exponential_moving_average(closes, request.slow_period)
    quantity = request.lots * contract.lot_size
    cash = request.starting_capital
    position = None
    pending_entry = False
    pending_exit = False
    trades: list[dict] = []
    equity_curve: list[dict] = [{"timestamp": candles[0].timestamp, "equity": str(cash)}]
    costs = request.costs

    def close_position(index: int, raw_price: Decimal, reason: str):
        nonlocal cash, position
        exit_price = _fill_price(raw_price, "SELL", costs.slippage_bps)
        entry_price = position["entry_price"]
        gross = (exit_price - entry_price) * quantity
        exit_cost = _order_costs(exit_price, quantity, "SELL", costs)
        net = gross - position["entry_cost"] - exit_cost
        cash += gross - exit_cost
        trades.append({
            "direction": "LONG_OPTION",
            "lots": request.lots,
            "quantity": quantity,
            "lot_size": contract.lot_size,
            "entry_timestamp": position["entry_timestamp"],
            "exit_timestamp": candles[index].timestamp,
            "entry_price": str(entry_price),
            "exit_price": str(exit_price),
            "gross_pnl": str(gross),
            "total_costs": str(position["entry_cost"] + exit_cost),
            "net_pnl": str(net),
            "exit_reason": reason,
        })
        equity_curve.append({"timestamp": candles[index].timestamp, "equity": str(cash)})
        position = None

    for index, candle in enumerate(candles):
        opened = False
        if pending_exit and position is not None:
            close_position(index, candle.open, "EMA_CROSS_CLOSE")
        pending_exit = False
        if pending_entry and position is None:
            entry_price = _fill_price(candle.open, "BUY", costs.slippage_bps)
            entry_cost = _order_costs(entry_price, quantity, "BUY", costs)
            cash -= entry_cost
            position = {
                "entry_price": entry_price,
                "entry_timestamp": candle.timestamp,
                "entry_cost": entry_cost,
            }
            opened = True
        pending_entry = False

        if position is not None and not opened:
            stop = position["entry_price"] * (Decimal("1") - request.stop_loss_pct) if request.stop_loss_pct else None
            target = position["entry_price"] * (Decimal("1") + request.take_profit_pct) if request.take_profit_pct else None
            stop_hit = stop is not None and candle.low <= stop
            target_hit = target is not None and candle.high >= target
            if stop_hit:
                close_position(index, stop, "STOP_LOSS")
            elif target_hit:
                close_position(index, target, "TAKE_PROFIT")

        if index + 1 < len(candles) and fast[index] is not None and slow[index] is not None:
            if fast[index - 1] is not None and slow[index - 1] is not None:
                crossed_up = fast[index - 1] <= slow[index - 1] and fast[index] > slow[index]
                crossed_down = fast[index - 1] >= slow[index - 1] and fast[index] < slow[index]
                if position is None and crossed_up:
                    pending_entry = True
                elif position is not None and crossed_down:
                    pending_exit = True

    if position is not None:
        close_position(len(candles) - 1, candles[-1].close, "END_OF_DATA")

    wins = [Decimal(t["net_pnl"]) for t in trades if Decimal(t["net_pnl"]) > ZERO]
    losses = [Decimal(t["net_pnl"]) for t in trades if Decimal(t["net_pnl"]) < ZERO]
    gross = sum((Decimal(t["gross_pnl"]) for t in trades), ZERO)
    net = sum((Decimal(t["net_pnl"]) for t in trades), ZERO)
    total_costs = sum((Decimal(t["total_costs"]) for t in trades), ZERO)
    gross_losses = abs(sum(losses, ZERO))
    profit_factor = sum(wins, ZERO) / gross_losses if gross_losses else (None if not wins else Decimal("Infinity"))

    return {
        "schema_version": 1,
        "contract": {
            "instrument_id": contract.instrument_id,
            "trading_symbol": contract.trading_symbol,
            "underlying_symbol": contract.underlying_symbol,
            "expiry_date": contract.expiry_date.isoformat() if contract.expiry_date else None,
            "strike_price": str(contract.strike_price) if contract.strike_price is not None else None,
            "option_type": contract.option_type.value if contract.option_type else None,
            "lot_size": contract.lot_size,
        },
        "interval": request.interval.value,
        "strategy": {"name": "EMA_CROSSOVER_LONG_OPTION", "fast_period": request.fast_period,
                     "slow_period": request.slow_period, "lots": request.lots, "quantity": quantity},
        "summary": {
            "starting_capital": str(request.starting_capital),
            "ending_equity": str(cash),
            "gross_pnl": str(gross),
            "net_pnl": str(net),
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
            "position": "long options only; buy to open and sell to close",
            "signal_timing": "completed candle close",
            "fill_timing": "next candle open",
            "slippage_bps": str(costs.slippage_bps),
            "same_bar_stop_checks": "disabled for newly opened positions",
            "stop_and_target_same_bar": "stop loss takes precedence",
            "end_of_data": "open position liquidated at final candle close",
            "expiry": "no expiry settlement model; caller must end the requested range no later than contract expiry",
        },
    }
