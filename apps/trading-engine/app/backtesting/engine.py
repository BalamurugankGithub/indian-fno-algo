from decimal import Decimal
from typing import Any

from app.contracts.backtesting import BacktestRequest
from app.contracts.market_data import Candle
from app.indicators.technical import exponential_moving_average

ZERO = Decimal("0")
BPS = Decimal("10000")


def _fill_price(raw_price: Decimal, side: str, slippage_bps: Decimal) -> Decimal:
    adjustment = slippage_bps / BPS
    return raw_price * (Decimal("1") + adjustment if side == "BUY" else Decimal("1") - adjustment)


def _order_costs(price: Decimal, quantity: int, side: str, costs: Any) -> Decimal:
    turnover = price * quantity
    brokerage = costs.brokerage_per_order
    exchange = turnover * costs.exchange_transaction_rate
    sebi = turnover * costs.sebi_turnover_rate
    stt = turnover * costs.stt_sell_rate if side == "SELL" else ZERO
    stamp = turnover * costs.stamp_buy_rate if side == "BUY" else ZERO
    gst = (brokerage + exchange + sebi) * costs.gst_rate
    return brokerage + exchange + sebi + stt + stamp + gst


def _drawdown(equity_curve: list[dict]) -> Decimal:
    peak = ZERO
    maximum = ZERO
    for point in equity_curve:
        equity = Decimal(point["equity"])
        peak = max(peak, equity)
        if peak > ZERO:
            maximum = max(maximum, (peak - equity) / peak)
    return maximum


def run_ema_crossover_backtest(candles: list[Candle], request: BacktestRequest) -> dict:
    """Deterministic bar-based simulator; signals fill no earlier than the next bar open."""
    if len(candles) < request.strategy.slow_period + 1:
        raise ValueError("insufficient candles: provide at least slow_period + 1 bars")
    previous_timestamp = None
    for candle in candles:
        if candle.instrument_id != request.instrument_id or candle.interval != request.interval:
            raise ValueError("all candles must match the requested instrument and interval")
        if previous_timestamp is not None and candle.timestamp <= previous_timestamp:
            raise ValueError("candles must be strictly ordered oldest first")
        previous_timestamp = candle.timestamp

    closes = [c.close for c in candles]
    fast = exponential_moving_average(closes, request.strategy.fast_period)
    slow = exponential_moving_average(closes, request.strategy.slow_period)
    cfg, costs = request.strategy, request.costs
    cash = request.starting_capital
    position = None
    pending_action = None
    trades: list[dict] = []
    equity_curve: list[dict] = [{"timestamp": candles[0].timestamp, "equity": str(cash)}]

    def close_position(index: int, raw_price: Decimal, reason: str):
        nonlocal cash, position
        direction = position["direction"]
        exit_side = "SELL" if direction == "LONG" else "BUY"
        exit_price = _fill_price(raw_price, exit_side, costs.slippage_bps)
        entry_price = position["entry_price"]
        qty = cfg.quantity
        gross = (exit_price - entry_price) * qty * (Decimal("1") if direction == "LONG" else Decimal("-1"))
        exit_cost = _order_costs(exit_price, qty, exit_side, costs)
        net = gross - position["entry_cost"] - exit_cost
        cash += gross - exit_cost
        trades.append({
            "direction": direction,
            "entry_timestamp": position["entry_timestamp"],
            "exit_timestamp": candles[index].timestamp,
            "entry_price": str(entry_price),
            "exit_price": str(exit_price),
            "quantity": qty,
            "gross_pnl": str(gross),
            "total_costs": str(position["entry_cost"] + exit_cost),
            "net_pnl": str(net),
            "exit_reason": reason,
        })
        position = None

    for index, candle in enumerate(candles):
        just_opened = False
        if pending_action == "EXIT" and position is not None:
            close_position(index, candle.open, "EMA_CROSS")
        elif pending_action in {"LONG", "SHORT"} and position is None:
            direction = pending_action
            entry_side = "BUY" if direction == "LONG" else "SELL"
            entry_price = _fill_price(candle.open, entry_side, costs.slippage_bps)
            entry_cost = _order_costs(entry_price, cfg.quantity, entry_side, costs)
            cash -= entry_cost
            position = {
                "direction": direction,
                "entry_price": entry_price,
                "entry_timestamp": candle.timestamp,
                "entry_cost": entry_cost,
            }
            just_opened = True
        pending_action = None

        # A bar's high/low cannot safely be used to stop a position opened at that
        # same bar's open without intrabar data. Begin stop checks on the next bar.
        if position is not None and not just_opened:
            if position["direction"] == "LONG":
                stop = position["entry_price"] * (Decimal("1") - cfg.stop_loss_pct) if cfg.stop_loss_pct else None
                target = position["entry_price"] * (Decimal("1") + cfg.take_profit_pct) if cfg.take_profit_pct else None
                stop_hit = stop is not None and candle.low <= stop
                target_hit = target is not None and candle.high >= target
                if stop_hit:
                    close_position(index, stop, "STOP_LOSS")
                elif target_hit:
                    close_position(index, target, "TAKE_PROFIT")
            else:
                stop = position["entry_price"] * (Decimal("1") + cfg.stop_loss_pct) if cfg.stop_loss_pct else None
                target = position["entry_price"] * (Decimal("1") - cfg.take_profit_pct) if cfg.take_profit_pct else None
                stop_hit = stop is not None and candle.high >= stop
                target_hit = target is not None and candle.low <= target
                if stop_hit:
                    close_position(index, stop, "STOP_LOSS")
                elif target_hit:
                    close_position(index, target, "TAKE_PROFIT")

        # A crossover observed at this candle's close is acted on at the next open.
        if index + 1 < len(candles) and fast[index] is not None and slow[index] is not None:
            if fast[index - 1] is not None and slow[index - 1] is not None:
                crossed_up = fast[index - 1] <= slow[index - 1] and fast[index] > slow[index]
                crossed_down = fast[index - 1] >= slow[index - 1] and fast[index] < slow[index]
                if position is None and crossed_up:
                    pending_action = "LONG"
                elif position is None and crossed_down and cfg.allow_short:
                    pending_action = "SHORT"
                elif position is not None:
                    should_exit = (
                        position["direction"] == "LONG" and crossed_down
                    ) or (
                        position["direction"] == "SHORT" and crossed_up
                    )
                    if should_exit:
                        pending_action = "EXIT"

        # Mark equity to market at each completed candle close so drawdown
        # includes unrealized losses, not only losses realized on exit.
        unrealized = ZERO
        if position is not None:
            direction_sign = Decimal("1") if position["direction"] == "LONG" else Decimal("-1")
            unrealized = (candle.close - position["entry_price"]) * cfg.quantity * direction_sign
        equity_curve.append({"timestamp": candle.timestamp, "equity": str(cash + unrealized)})

    if position is not None:
        close_position(len(candles) - 1, candles[-1].close, "END_OF_DATA")
        # Replace the final mark-to-market point with the actual liquidation equity.
        equity_curve[-1]["equity"] = str(cash)

    wins = [Decimal(t["net_pnl"]) for t in trades if Decimal(t["net_pnl"]) > ZERO]
    losses = [Decimal(t["net_pnl"]) for t in trades if Decimal(t["net_pnl"]) < ZERO]
    gross_pnl = sum((Decimal(t["gross_pnl"]) for t in trades), ZERO)
    net_pnl = sum((Decimal(t["net_pnl"]) for t in trades), ZERO)
    total_costs = sum((Decimal(t["total_costs"]) for t in trades), ZERO)
    gross_losses = abs(sum(losses, ZERO))
    profit_factor = (sum(wins, ZERO) / gross_losses) if gross_losses else (None if not wins else Decimal("Infinity"))
    return {
        "schema_version": 1,
        "instrument_id": request.instrument_id,
        "interval": request.interval.value,
        "strategy": {"name": "EMA_CROSSOVER", "fast_period": cfg.fast_period, "slow_period": cfg.slow_period,
                     "allow_short": cfg.allow_short, "quantity": cfg.quantity},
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
            "slippage_bps": str(costs.slippage_bps),
            "same_bar_stop_checks": "disabled for newly opened positions",
            "stop_and_target_same_bar": "stop loss takes precedence",
            "end_of_data": "open position liquidated at final candle close",
        },
    }
