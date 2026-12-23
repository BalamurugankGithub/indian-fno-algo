from app.contracts.strategy_signals import StrategySignalRequest
from app.indicators.technical import exponential_moving_average


def generate_ema_crossover_signals(request: StrategySignalRequest) -> dict:
    """Emit close-confirmed, long-only signals; execution is never performed here."""
    candles = request.candles
    fast = exponential_moving_average([c.close for c in candles], request.fast_period)
    slow = exponential_moving_average([c.close for c in candles], request.slow_period)
    in_position = False
    signals: list[dict] = []

    for index, candle in enumerate(candles):
        action = "HOLD"
        reason = "NO_CONFIRMED_CROSSOVER"
        if index > 0 and fast[index] is not None and slow[index] is not None:
            previous_fast, previous_slow = fast[index - 1], slow[index - 1]
            if previous_fast is not None and previous_slow is not None:
                crossed_up = previous_fast <= previous_slow and fast[index] > slow[index]
                crossed_down = previous_fast >= previous_slow and fast[index] < slow[index]
                if crossed_up and not in_position:
                    action, reason, in_position = "ENTER_LONG", "FAST_EMA_CROSSED_ABOVE_SLOW_EMA", True
                elif crossed_down and in_position:
                    action, reason, in_position = "EXIT_LONG", "FAST_EMA_CROSSED_BELOW_SLOW_EMA", False

        next_timestamp = candles[index + 1].timestamp if index + 1 < len(candles) else None
        signals.append({
            "instrument_id": request.instrument_id,
            "interval": request.interval.value,
            "signal_timestamp": candle.timestamp,
            "earliest_execution_timestamp": next_timestamp,
            "action": action,
            "reason": reason,
            "fast_ema": str(fast[index]) if fast[index] is not None else None,
            "slow_ema": str(slow[index]) if slow[index] is not None else None,
            "position_after_signal": "LONG" if in_position else "FLAT",
            "execution_status": "NEXT_CANDLE_AVAILABLE" if next_timestamp else "NO_NEXT_CANDLE_IN_INPUT",
        })

    return {
        "schema_version": 1,
        "strategy": {
            "name": "EMA_CROSSOVER",
            "version": 1,
            "fast_period": request.fast_period,
            "slow_period": request.slow_period,
            "direction": "LONG_ONLY",
        },
        "instrument_id": request.instrument_id,
        "interval": request.interval.value,
        "count": len(signals),
        "signals": signals,
        "execution_policy": "Signals are confirmed at candle close and may only be considered for execution at the next candle open. This endpoint does not submit or simulate orders.",
    }
