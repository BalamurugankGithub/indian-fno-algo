# Derivative contract backtesting

## API

`POST /api/v1/backtests/derivatives/run` is also exposed by the Spring Boot gateway. It accepts one registered option contract ID, a candle interval and half-open historical range, starting capital, whole lots, EMA periods, optional stop/target percentages and the existing configurable cost model.

Example:

```json
{
  "contract_id": "NSE:NIFTY:2027-01-28:25000:CE",
  "interval": "5m",
  "start": "2027-01-01T03:45:00Z",
  "end": "2027-01-28T10:00:00Z",
  "starting_capital": "500000",
  "lots": 2,
  "fast_period": 9,
  "slow_period": 21,
  "stop_loss_pct": "0.20",
  "take_profit_pct": "0.40",
  "costs": {
    "brokerage_per_order": "20",
    "exchange_transaction_rate": "0",
    "sebi_turnover_rate": "0",
    "stt_sell_rate": "0",
    "stamp_buy_rate": "0",
    "gst_rate": "0",
    "slippage_bps": "5"
  }
}
```

The example contract ID is illustrative only; the request must reference a contract actually registered from an authoritative contract master. Lot size, option type, expiry, strike and trading symbol are read from PostgreSQL, not accepted from the caller.

## Current execution scope

- Initial support is long options only: buy to open, sell to close. CE and PE contracts are both supported as individual premium-price series. No strike or expiry selection is inferred.
- The requested lot count is multiplied by the registered lot size. The resulting unit quantity is used for premium turnover, P&L and order charges.
- EMA signals use completed contract candles. Entry and crossover exit orders fill at the next candle open with adverse configurable slippage.
- Stop and target checks begin on the candle after entry. If both are touched in one candle, stop loss takes precedence.
- Open positions are liquidated at the final available candle close.
- The request range must not extend beyond the registered contract expiry day. The engine does not model exchange expiry settlement, exercise, assignment, automatic square-off or expiry-day settlement prices.
- The simulator uses the same configurable cost model as the index backtester. Zero rates are defaults, not a claim that trading is free. Populate the date- and segment-appropriate brokerage, exchange charges, SEBI fees, STT, stamp duty, GST and slippage assumptions before interpreting results.
- Backtests require registered active contracts with enabled underlyings and actual imported contract candles. Synthetic fixtures exist only in tests.

## Explicit exclusions

This phase does not support short options, futures margin funding, multi-leg strategies, option-chain selection, Greeks, volatility modelling, expiry settlement, exercise/assignment, broker-specific margin or live order placement. Futures are rejected until a margin-aware capital and P&L model is added.

This is research tooling, not a performance guarantee or a live trading system.


## Intraday session validation

Both the EMA and confluence derivative backtest endpoints validate each intraday bar's full time interval in Asia/Kolkata: bars must fall on weekdays, start no earlier than 09:15, and finish no later than 15:30. Daily bars are exempt from clock-boundary checks because provider timestamp conventions differ, but weekend-dated daily bars are rejected. Exchange holidays and special sessions are not modelled; a date-specific exchange calendar remains a separate dependency.
