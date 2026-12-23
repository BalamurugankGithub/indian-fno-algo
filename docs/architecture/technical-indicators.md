# Technical indicator engine

The Python quant engine exposes reusable, deterministic technical indicators. These calculations operate on canonical OHLCV candles and do not access broker APIs or place orders.

## Implemented indicators

- **EMA:** configurable periods; defaults are 9, 20, 50 and 200. The first valid EMA is seeded with the simple average of the first complete period, then uses multiplier 2/(period+1).
- **RSI:** configurable period, default 14. Uses Wilder smoothing; the first result requires period price changes. A flat window returns 50, a gain-only window returns 100, and a loss-only window returns 0.
- **VWAP:** session-based, uses typical price (high + low + close) / 3 weighted by volume. Resets on the India exchange session date (Asia/Kolkata). Zero-volume candles do not add weight.
- **ATR:** configurable period, default 14. Uses true range and Wilder smoothing; the first ATR is the simple average of the first complete period of true ranges.

Calculations use Python Decimal values to avoid introducing binary floating-point rounding into price calculations. Results remain aligned one-for-one with input candles. Warm-up periods return null.

## API

POST /api/v1/indicators/calculate

Example request:

```json
{
  "instrument_id": "NSE:NIFTY:INDEX",
  "interval": "5m",
  "candles": [],
  "ema_periods": [9, 20, 50, 200],
  "rsi_period": 14,
  "atr_period": 14
}
```

The candles array must contain canonical candle objects for one instrument and interval, ordered strictly oldest first. The API accepts up to 100,000 candles per request. Indicator periods must be between 1 and 500.

The response includes a row for every input candle with timestamp, close, EMA values keyed by period, RSI, session VWAP and ATR. No value is fabricated during indicator warm-up.

## Important assumptions

- VWAP session boundaries are calendar dates in Asia/Kolkata; future multi-exchange support should provide an exchange session calendar for holidays and special sessions.
- The caller must provide complete, correctly ordered candle history. Missing bars are not silently synthesized.
- Indicators are descriptive calculations, not trade signals or profitability guarantees. Backtesting must separately model costs, slippage and execution.
