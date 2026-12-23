# Historical backtesting foundation

## Scope

The first deterministic backtest uses a configurable EMA-crossover strategy over canonical candles stored in PostgreSQL. It is research tooling only: it does not create broker orders, connect to a broker, or imply that a strategy is profitable.

## API

`POST /api/v1/backtests/run` (also exposed through the Spring Boot gateway) loads candles from PostgreSQL for the requested instrument, interval and half-open time range `[start, end)`, then runs the simulation.

Example request:

```json
{
  "instrument_id": "NSE:NIFTY:INDEX",
  "interval": "5m",
  "start": "2026-01-01T03:45:00Z",
  "end": "2026-01-31T10:00:00Z",
  "starting_capital": "100000",
  "strategy": {
    "fast_period": 9,
    "slow_period": 21,
    "allow_short": false,
    "quantity": 1,
    "stop_loss_pct": "0.01",
    "take_profit_pct": "0.02"
  },
  "costs": {
    "brokerage_per_order": "20",
    "exchange_transaction_rate": "0",
    "sebi_turnover_rate": "0",
    "stt_sell_rate": "0",
    "stamp_buy_rate": "0",
    "gst_rate": "0",
    "slippage_bps": "2"
  }
}
```

All cost rates are configurable decimal fractions, not percentage points. Defaults are zero so the engine never silently assumes a broker tariff or statutory schedule. Configure date-appropriate charges and the relevant instrument/segment rules before interpreting a result. Brokerage is applied per order; turnover-based charges are applied to each order, GST to brokerage plus exchange and SEBI charges, STT to sell-side turnover and stamp duty to buy-side turnover.

## Execution model and limitations

- Indicators are computed from completed candles only.
- A crossover identified at candle close is filled at the next candle open with adverse configurable slippage.
- Positions are single-instrument and single-position; pyramiding is not supported.
- Quantity is fixed for the whole test. Contract lot sizes and option premium/Greeks are not yet modelled.
- Stop/target checks begin on the bar after entry because OHLC bars cannot reveal the sequence of intrabar prices. If both stop and target are touched in one bar, stop loss is assumed first.
- An open position is liquidated at the final candle close.
- Missing candles, exchange holidays, session boundaries and contract expiry handling require upstream data-quality/calendar work.
- Results include gross/net P&L, costs, trade ledger, win rate, profit factor, average win/loss, realized-equity drawdown and equity curve. Drawdown is based on realized equity, not intrabar mark-to-market equity.

This is a transparent baseline, not a production-grade execution simulator. Validate with high-quality exchange-aligned data and independently checked fee schedules before relying on results.
