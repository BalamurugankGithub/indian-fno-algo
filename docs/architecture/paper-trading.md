# Paper trading foundation

## Scope

Paper trading is a simulated ledger backed by PostgreSQL. It is not connected to a broker, does not use live funds and cannot place live orders. Initial support is restricted to registered, active long-option contracts (CE and PE) whose underlying is enabled in the configured universe.

## Lifecycle

1. Create a paper account with starting capital and risk/cost settings.
2. Submit a long-option entry. The order is persisted as `PENDING`.
3. Submit canonical market candles to the account's paper market-data processor. Intraday candles are accepted only on weekdays when the full bar fits inside the regular 09:15–15:30 Asia/Kolkata session; daily candles are exempt from clock-boundary checks because providers may timestamp them at the exchange-date boundary, but weekend-dated daily candles are still rejected. This guard includes the official NSE F&O weekday holiday dates for 2026–2027. It does not cover BSE holidays, other calendar years, or special-session timings. Pending orders fill at the next processed candle's open with adverse configured slippage.
4. Before entry fill, the engine calculates whole-lot risk sizing using account risk limits, realized daily P&L, aggregate open risk, premium capital requirement, configured costs and slippage. If the requested lots exceed the permitted lots, the order is rejected rather than silently resized.
5. Existing positions are checked against stop and target levels on each subsequent candle. If both are touched in one candle, stop loss takes precedence. A gap below the stop fills from the worse candle open; a gap above the target does not receive favourable price improvement and fills at the target.
6. Manual exits are queued and filled at the next processed candle open. Closed positions and fills are written to the immutable trade ledger.

## API

- `POST /api/v1/paper/accounts`
- `POST /api/v1/paper/orders/entry`
- `POST /api/v1/paper/orders/exit`
- `POST /api/v1/paper/market-data/process`
- `POST /api/v1/paper/accounts/{account_id}/quote-execution` (explicit per-account opt-in; disabled by default)
- `POST /api/v1/paper/market-data/process-quote`
- `GET /api/v1/paper/accounts/{account_id}`
- `GET /api/v1/paper/accounts/{account_id}/orders`
- `GET /api/v1/paper/accounts/{account_id}/positions?open_only=true`

Entry requests require account ID, unique client order ID, registered contract ID, whole lots, stop and target. The engine obtains lot size and contract metadata from the contract registry; clients cannot supply or override it.

## Persistence and safety

- Account, orders, positions, trades and per-contract candle watermarks are persisted in PostgreSQL.
- Account row locking serializes order fills and risk checks for that account.
- Unique client order IDs make submission retries idempotent.
- Strict candle watermarks reject duplicate and out-of-order bars.
- Quote processing uses a separate per-account/contract receipt-time watermark to reject duplicate and out-of-order snapshots.
- Quote execution is disabled for every account by default and requires an explicit account-level opt-in; every enable/disable change is recorded in `paper_quote_execution_audit`. The live feed worker has an additional global environment gate, `DHAN_PAPER_QUOTE_EXECUTION_AUTO_START`, which is also false by default. Quote fills are restricted to weekdays from 09:15 to 15:30 Asia/Kolkata; NSE F&O weekday holidays for 2026–2027 are rejected by the quote processor. BSE holidays and other calendar years are not covered; Muhurat special-session execution remains unsupported. Buys cross the ask; sells cross the bid; fresh displayed depth must cover the full quantity. Slippage is adverse and fill prices are rounded to the contract tick size. Insufficient displayed size leaves an order pending; partial fills are not simulated.
- Entry risk validation is repeated at fill time, not only at submission time.
- Risk budgets include daily realized losses and aggregate open risk. Requested lots are rejected if they exceed the permitted size.
- One open position per account/contract is enforced by a database unique index.
- Candle processing and its ledger updates share a database transaction; a failure rolls the whole operation back.

## Assumptions and limitations

- Only long options are supported. Futures and short options require margin models and are rejected.
- The caller is responsible for feeding complete, correctly ordered, canonical candles. Dhan live market data now has a separate bounded quote stream and the paper ledger can process a supplied fresh quote for an explicitly opted-in account. The live feed can drive the paper ledger through an optional background worker only when `DHAN_PAPER_QUOTE_EXECUTION_AUTO_START=true` and the account-level opt-in is enabled. Both gates are off by default. Candle-driven paper replay remains available as a separate execution path.
- Paper orders in the candle/replay path are market-style simulated orders. No live quote-based partial fills, queue position, exchange latency or market impact model is implemented yet.
- Brokerage defaults to ₹20 per order and slippage to 5 basis points; statutory rates default to zero because they must be configured from the applicable current schedule. Configure them before interpreting P&L. The values are simulation assumptions, not broker quotes.
- Daily risk uses realized paper trade P&L grouped by India market date. Open risk is estimated to the stored stop level; gaps can cause larger losses.
- This is not a performance guarantee. Live broker execution remains disabled and is not exposed by these APIs.
