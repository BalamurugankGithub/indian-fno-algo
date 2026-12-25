# Release readiness

## Current milestone

The repository is ready for local development, historical-data research, backtesting and paper trading. It is **not approved or configured for live broker order execution**.

Implemented foundations:

- React/TypeScript dashboard, Java 21 Spring Boot application backend, Python 3.12/FastAPI trading engine and PostgreSQL.
- Docker Compose local stack with automatic database initialization on a fresh volume.
- Canonical market-data contracts, CSV candle import/validation and provider instrument mapping workflows.
- EMA and confluence strategy research, derivative backtesting with trading costs/slippage, and walk-forward validation with training-only risk-adjusted candidate selection.
- Paper accounts, risk previews, candle-based fills, quote-driven paper fills, manual/automatic exits, expiry review and realized performance reporting.
- Shared weekday/session validation across live tick aggregation, paper execution and derivative backtests, with official NSE F&O weekday holiday dates for 2026–2027.
- CI covers Python/PostgreSQL tests, Java tests, frontend production build, Docker image builds, a full Compose startup/HTTP smoke test, and validation plus PostgreSQL import of the simulated NIFTY candle CSV.

## Safety state

- Broker order placement is not implemented or invoked.
- Dhan market-data and paper-quote workers are disabled by default.
- `DHAN_DATA_API_SUBSCRIBED`, `DHAN_MARKET_DATA_ENABLED`, `DHAN_MARKET_FEED_AUTO_START` and `DHAN_PAPER_QUOTE_EXECUTION_AUTO_START` must remain false until the corresponding provider subscription, credentials and operational checks are confirmed.
- Paper quote execution only updates the internal paper ledger; it does not send broker orders.
- The 2027 Diwali Muhurat date is rejected because special-session timings are not implemented.

## External dependencies before realistic F&O validation

1. **Market-data entitlement:** activate and verify an official market-data subscription with the chosen provider. The Dhan adapter is implemented but cannot be verified against a real account without valid subscription and credentials.
2. **Historical option data:** import genuine, properly licensed NIFTY and BANKNIFTY option candles with accurate timestamps, contract metadata, volume and (where available) bid/ask information. Simulated sample candles are only for pipeline validation, not strategy evaluation.
3. **Calendar maintenance:** the bundled holiday calendar covers NSE F&O weekday closures for 2026–2027 only. BSE calendars, other years, unscheduled closures and special-session execution require updates before those dates/segments are used.
4. **Broker-specific permissions:** verify each broker's official API access, F&O coverage, data entitlements, order permissions and terms before implementing any order adapter.

## Required gates before any live-trading work

- Validate imported data quality, contract mappings, expiry dates, lot sizes and tick sizes against official sources.
- Re-run backtests and walk-forward validation on licensed historical data that was not used to design the strategy.
- Complete paper trading over representative market conditions and review costs, slippage, liquidity assumptions, drawdown and operational failures.
- Review risk limits, kill-switch behavior, order lifecycle, partial fills, exchange outages, holiday calendars and recovery procedures.
- Obtain explicit authorization before designing or enabling a live order adapter. Keep all live-order functionality disabled until those gates are complete.

## Current decision

**Research and paper trading only**

Continue improving the data pipeline, backtesting realism and paper-trading controls. Do not treat passing CI or successful container startup as evidence that a strategy is profitable or that live trading is safe.
