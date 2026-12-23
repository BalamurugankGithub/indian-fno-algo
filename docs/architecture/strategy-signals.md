# Strategy signal generation

## API

`POST /api/v1/strategies/ema-crossover/signals` accepts a canonical, ordered candle series, instrument ID, interval and EMA periods. It returns one signal row per input candle.

The first strategy is a long-only EMA crossover:
- `ENTER_LONG` when the fast EMA crosses above the slow EMA while flat.
- `EXIT_LONG` when the fast EMA crosses below the slow EMA while long.
- `HOLD` otherwise, including indicator warm-up.

Signals are confirmed using the completed candle close. The response includes the next candle timestamp as the earliest possible execution time. The final input candle has no next execution timestamp, so a signal on that row cannot be executed using the supplied series alone.

## Safety and boundaries

This endpoint produces deterministic research signals only. It does not size positions, reserve risk, create orders, access a broker or execute trades. Position sizing and order eligibility remain separate controls. The signal output includes strategy name/version, reason, EMA values, resulting position state and execution availability for auditability.

The initial strategy is long-only. Short entries, multi-leg option strategies, option-chain selection and broker execution are intentionally excluded.
