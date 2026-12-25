"""Close-confirmed multi-indicator confluence signals; no order execution."""
from datetime import timedelta

from app.contracts.market_data import CandleInterval
from app.contracts.strategy_signals import ConfluenceStrategyRequest
from app.indicators.technical import (
    average_true_range,
    exponential_moving_average,
    relative_strength_index,
    session_volume_weighted_average_price,
)


def generate_confluence_signals(request: ConfluenceStrategyRequest) -> dict:
    candles = request.candles
    closes = [candle.close for candle in candles]
    fast = exponential_moving_average(closes, request.fast_period)
    slow = exponential_moving_average(closes, request.slow_period)
    rsi = relative_strength_index(closes, request.rsi_period)
    vwap = session_volume_weighted_average_price(candles)
    atr = average_true_range(candles, request.atr_period)

    confirmation_candles = request.confirmation_candles
    confirmation_fast = None
    confirmation_slow = None
    confirmation_interval_minutes = {
        CandleInterval.ONE_MINUTE: 1,
        CandleInterval.THREE_MINUTES: 3,
        CandleInterval.FIVE_MINUTES: 5,
        CandleInterval.FIFTEEN_MINUTES: 15,
        CandleInterval.THIRTY_MINUTES: 30,
        CandleInterval.ONE_HOUR: 60,
        CandleInterval.ONE_DAY: 1440,
    }
    base_duration = timedelta(minutes=confirmation_interval_minutes[request.interval])
    confirmation_duration = None
    confirmation_index = -1
    if confirmation_candles is not None:
        confirmation_fast = exponential_moving_average(
            [candle.close for candle in confirmation_candles], request.fast_period
        )
        confirmation_slow = exponential_moving_average(
            [candle.close for candle in confirmation_candles], request.slow_period
        )
        confirmation_duration = timedelta(
            minutes=confirmation_interval_minutes[request.confirmation_interval]
        )

    in_position = False
    stop_loss = None
    target = None
    signals: list[dict] = []

    for index, candle in enumerate(candles):
        base_close_time = candle.timestamp + base_duration
        if confirmation_candles is not None:
            while (
                confirmation_index + 1 < len(confirmation_candles)
                and confirmation_candles[confirmation_index + 1].timestamp + confirmation_duration
                <= base_close_time
            ):
                confirmation_index += 1

        current_confirmation_fast = (
            confirmation_fast[confirmation_index]
            if confirmation_candles is not None and confirmation_index >= 0
            else None
        )
        current_confirmation_slow = (
            confirmation_slow[confirmation_index]
            if confirmation_candles is not None and confirmation_index >= 0
            else None
        )
        confirmation_timestamp = (
            confirmation_candles[confirmation_index].timestamp
            if confirmation_candles is not None and confirmation_index >= 0
            else None
        )
        confirmation_ready = confirmation_candles is None or (
            current_confirmation_fast is not None
            and current_confirmation_slow is not None
        )
        confirmation_bullish = confirmation_candles is None or (
            confirmation_ready and current_confirmation_fast > current_confirmation_slow
        )

        action = "HOLD"
        reason = "INDICATOR_WARMUP"
        reference_stop_loss = stop_loss
        reference_target = target
        current_fast = fast[index]
        current_slow = slow[index]
        current_rsi = rsi[index]
        current_vwap = vwap[index]
        current_atr = atr[index]

        ready = all(value is not None for value in (
            current_fast, current_slow, current_rsi, current_atr
        )) and current_atr > 0 and (current_vwap is not None or not request.require_vwap_confirmation)

        if ready and not confirmation_ready:
            reason = "HIGHER_TIMEFRAME_WARMUP"
        elif ready:
            bullish_trend = current_fast > current_slow
            momentum_confirmed = (
                request.entry_rsi_min <= current_rsi <= request.entry_rsi_max
            )
            above_vwap = current_vwap is not None and candle.close > current_vwap
            vwap_confirmed = above_vwap or not request.require_vwap_confirmation

            if not in_position:
                if bullish_trend and confirmation_bullish and momentum_confirmed and vwap_confirmed:
                    proposed_stop = candle.close - current_atr * request.stop_atr_multiple
                    if proposed_stop <= 0:
                        reason = "ATR_STOP_LEVEL_NON_POSITIVE"
                    else:
                        action = "ENTER_LONG"
                        reason = "EMA_RSI_VWAP_CONFLUENCE" if request.require_vwap_confirmation else "EMA_RSI_CONFLUENCE"
                        stop_loss = proposed_stop
                        target = candle.close + current_atr * request.target_atr_multiple
                        reference_stop_loss = stop_loss
                        reference_target = target
                        in_position = True
                elif not bullish_trend:
                    reason = "EMA_TREND_NOT_BULLISH"
                elif not confirmation_bullish:
                    reason = "HIGHER_TIMEFRAME_TREND_NOT_BULLISH"
                elif not momentum_confirmed:
                    reason = "RSI_OUTSIDE_ENTRY_BAND"
                else:
                    reason = "PRICE_NOT_ABOVE_VWAP"
            else:
                # A close-confirmed trailing stop can only move upward.
                candidate_stop = candle.close - current_atr * request.stop_atr_multiple
                if stop_loss is not None:
                    stop_loss = max(stop_loss, candidate_stop)
                reference_stop_loss = stop_loss
                reference_target = target

                if stop_loss is not None and candle.close <= stop_loss:
                    action, reason = "EXIT_LONG", "ATR_TRAILING_STOP_CLOSE"
                elif target is not None and candle.close >= target:
                    action, reason = "EXIT_LONG", "ATR_TARGET_CLOSE"
                elif not bullish_trend:
                    action, reason = "EXIT_LONG", "EMA_TREND_LOST"
                elif not confirmation_bullish:
                    action, reason = "EXIT_LONG", "HIGHER_TIMEFRAME_TREND_LOST"
                elif current_rsi < request.exit_rsi_below:
                    action, reason = "EXIT_LONG", "RSI_MOMENTUM_LOST"
                elif request.require_vwap_confirmation and not above_vwap:
                    action, reason = "EXIT_LONG", "PRICE_LOST_VWAP"
                else:
                    reason = "CONFLUENCE_REMAINS_VALID"

                if action == "EXIT_LONG":
                    in_position = False
                    stop_loss = None
                    target = None

        next_timestamp = candles[index + 1].timestamp if index + 1 < len(candles) else None
        signals.append({
            "instrument_id": request.instrument_id,
            "interval": request.interval.value,
            "signal_timestamp": candle.timestamp,
            "earliest_execution_timestamp": next_timestamp,
            "action": action,
            "reason": reason,
            "fast_ema": str(current_fast) if current_fast is not None else None,
            "slow_ema": str(current_slow) if current_slow is not None else None,
            "rsi": str(current_rsi) if current_rsi is not None else None,
            "confirmation_candle_timestamp": confirmation_timestamp,
            "confirmation_fast_ema": str(current_confirmation_fast) if current_confirmation_fast is not None else None,
            "confirmation_slow_ema": str(current_confirmation_slow) if current_confirmation_slow is not None else None,
            "confirmation_trend": "BULLISH" if confirmation_bullish else ("BEARISH" if confirmation_ready else None),
            "vwap": str(current_vwap) if current_vwap is not None else None,
            "atr": str(current_atr) if current_atr is not None else None,
            "reference_stop_loss": str(reference_stop_loss) if reference_stop_loss is not None else None,
            "reference_target": str(reference_target) if reference_target is not None else None,
            "position_after_signal": "LONG" if in_position else "FLAT",
            "execution_status": "NEXT_CANDLE_AVAILABLE" if next_timestamp else "NO_NEXT_CANDLE_IN_INPUT",
        })

    return {
        "schema_version": 1,
        "strategy": {
            "name": "EMA_RSI_VWAP_ATR_CONFLUENCE",
            "version": 1,
            "fast_period": request.fast_period,
            "slow_period": request.slow_period,
            "rsi_period": request.rsi_period,
            "atr_period": request.atr_period,
            "entry_rsi_min": str(request.entry_rsi_min),
            "entry_rsi_max": str(request.entry_rsi_max),
            "exit_rsi_below": str(request.exit_rsi_below),
            "require_vwap_confirmation": request.require_vwap_confirmation,
            "stop_atr_multiple": str(request.stop_atr_multiple),
            "target_atr_multiple": str(request.target_atr_multiple),
            "confirmation_interval": request.confirmation_interval.value if request.confirmation_interval else None,
            "multi_timeframe_confirmation": confirmation_candles is not None,
            "direction": "LONG_ONLY",
        },
        "instrument_id": request.instrument_id,
        "interval": request.interval.value,
        "count": len(signals),
        "signals": signals,
        "execution_policy": (
            "Signals are confirmed at candle close and may only be considered at the next candle open. "
            "ATR stop/target values are reference levels based on the signal close; recalculate against "
            "the actual fill price before any paper order. Higher-timeframe confirmation uses only candles "
            "whose close is no later than the current strategy candle close. This endpoint does not submit or simulate orders."
        ),
    }
