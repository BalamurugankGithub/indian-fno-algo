# Indian F&O Algo

A broker-independent algorithmic trading platform for Indian exchange-traded derivatives, built with a modular Java + Python architecture.

## Initial scope
The first milestone establishes a local development environment and foundations for historical backtesting and paper trading. Live order execution is intentionally disabled in the initial scaffold.

## Architecture
- **Frontend:** React, TypeScript, Vite
- **Application backend:** Java 21, Spring Boot
- **Quantitative engine:** Python, FastAPI
- **Persistence:** PostgreSQL
- **Local infrastructure:** Docker Compose
- **Integration:** versioned JSON contracts between Java and Python

Spring Boot owns API/application workflows, orchestration, and centralized risk validation. Python owns indicators, strategy calculations, signal generation, and backtesting. Broker-specific functionality is isolated behind adapters; strategy code consumes canonical market-data contracts only.

## Initial instrument universe
The enabled starting universe is **NIFTY and BANKNIFTY (NSE)**. **SENSEX (BSE)** is represented in configuration but disabled for future expansion. The universe is configuration-driven; adding an underlying should not require strategy rewrites. See [instrument-universe.md](docs/architecture/instrument-universe.md).

Candidate broker integrations are Dhan, Groww, Lemonn and INDmoney. Their API availability, F&O coverage, historical data, streaming permissions and automated-order terms are not assumed and must be verified before an adapter is implemented.

## Safety-first roadmap
1. Local scaffold and infrastructure
2. Canonical market-data contracts, configurable instrument universe and persistence foundation
3. Java–Python API gateway integration
4. Historical market-data ingestion and quality validation
5. Technical indicators (EMA, RSI, session VWAP, ATR)
6. Strategy modules
7. Realistic backtesting with brokerage, statutory charges, slippage, and execution assumptions
8. Dashboard and paper trading
9. Broker adapter integration after official capability and eligibility checks
10. Live execution only after explicit configuration and extensive testing

## Getting started
See [docs/development/local-setup.md](docs/development/local-setup.md). Copy `.env.example` to `.env` and never commit real credentials or broker API secrets.

## Disclaimer
This software is for development, research, backtesting, and paper-trading purposes. It does not guarantee profits or provide investment advice. Validate data quality, assumptions, risk controls, and broker/exchange requirements before any real-money use.


## Historical market-data CSV validation

The Python quant engine now exposes a validation-only endpoint for canonical
candle CSV files:

`POST /api/v1/market-data/import/validate` with `Content-Type: text/csv`.
See [the CSV ingestion guide](docs/architecture/csv-market-data-ingestion.md)
and the synthetic sample at
`apps/trading-engine/samples/market-data/nifty-5m-simulated.csv`.

The Python service validates and transactionally persists accepted candles in PostgreSQL. Spring Boot now provides a gateway for CSV validation/import, candle retrieval and enabled-underlying lookup. Live order execution is not implemented.


## Historical backtesting

The first backtesting release supports configurable EMA crossovers over PostgreSQL candle history through `POST /api/v1/backtests/run` (also exposed by Spring Boot). Signals are filled at the next candle open with configurable slippage and cost assumptions. See [the backtesting guide](docs/architecture/historical-backtesting.md). Costs default to zero and must be configured using the applicable broker and statutory schedule. This simulator is research-only; it does not place orders.

## Technical indicators

The Python engine provides configurable EMA, Wilder RSI, India-session VWAP and Wilder ATR calculations through `POST /api/v1/indicators/calculate`. The Spring Boot API gateway exposes the same route. See [the indicator guide](docs/architecture/technical-indicators.md). Indicator warm-up values are null; indicators are not trading signals.


## Derivative contract master

The canonical contract-master workflow validates Dhan-sourced derivative
metadata before persisting it. The retired NSE raw contract-master and Bhavcopy
import APIs are not part of the application. Use `POST /api/v1/contracts/import/validate`
to preview a CSV and `POST /api/v1/contracts/import` to transactionally
upsert valid contracts. Query active exact contracts with
`GET /api/v1/contracts?underlying=NIFTY&instrument_type=OPTION&option_type=CE`.
See [the derivative contract guide](docs/architecture/derivative-contract-master.md).

Derivative candle imports are accepted only after a matching active contract
has been registered. Contract symbols, expiries, strike grids, lot sizes and
tick sizes must come from an authorized source; test fixtures are synthetic.
The current EMA backtester remains index-only until contract-aware lot sizing,
costs and risk controls are implemented.


## F&O risk-based position sizing

The trading engine exposes `POST /api/v1/risk/position-size` to calculate
whole-lot quantities under per-trade risk, daily loss, aggregate open-risk and
capital-usage limits. Long options reserve premium; futures and short options
require an externally sourced per-lot margin value. The calculation does not
place orders and is not yet connected to broker account positions. See
[the F&O risk management guide](docs/architecture/fno-risk-management.md).

## Paper trading

A PostgreSQL-backed paper account, pending-order lifecycle, candle-driven simulated fills, risk checks, stop/target exits and persistent order/position/trade ledger are available through the `/api/v1/paper` endpoints. Initial scope is registered long-option contracts only; no live broker execution is exposed. See [paper trading](docs/architecture/paper-trading.md).

## Strategy signal generation

A versioned EMA-crossover signal endpoint is available at `POST /api/v1/strategies/ema-crossover/signals`. It emits close-confirmed ENTER_LONG, EXIT_LONG and HOLD signals with the next eligible candle timestamp. Signal generation is independent of order placement and does not submit trades. See [strategy signals](docs/architecture/strategy-signals.md).

## Derivative contract backtesting

The research engine supports lot-sized historical backtests for registered long-option contracts (CE and PE) using imported contract candles. The legacy EMA endpoint is `POST /api/v1/backtests/derivatives/run`; the configurable confluence endpoint is `POST /api/v1/backtests/derivatives/confluence/run`. Both derive quantity from registered lot size. Confluence backtests reserve option premium and entry costs from available capital, reject unaffordable entries, validate intraday candles against the regular 09:15–15:30 Asia/Kolkata session, and enforce the registered expiry-date boundary. No expiry settlement, futures/short-option execution or live orders are supported. See [derivative backtesting](docs/architecture/derivative-backtesting.md).



## Provider-independent market-data replay

A common `MarketDataProvider` interface and PostgreSQL historical replay adapter are available. `POST /api/v1/market-data/replay/paper` replays stored canonical candles through an existing paper account; it is historical replay only and cannot place live orders. A live broker adapter will be added only after official API access and market-data permissions are verified. See [the provider pipeline guide](docs/architecture/market-data-provider-pipeline.md).


## Dhan market-data adapter readiness

Dhan's v2 WebSocket market-data runtime is implemented but disabled by default. Enabling it requires an active Data API subscription, credentials, explicit environment flags and operator-verified instrument mappings. The feed subscribes in Full mode for top-of-book bid/ask prices and quantities; live connectivity has not yet been tested with the account holder's subscription. Quote snapshots are kept separate from the candle-ingestion queue. Quote-based paper ledger processing is available through an explicit per-account opt-in API. An optional background consumer requires the separate `DHAN_PAPER_QUOTE_EXECUTION_AUTO_START=true` flag as well as an enabled Dhan feed and an opted-in paper account. Live broker orders remain disabled. See [Dhan adapter readiness](docs/architecture/dhan-market-data-adapter.md).


## Expired derivative contract lifecycle

Derivative contracts are eligible through their registered expiry date and are
excluded from new paper entries, active contract selection, candle imports and
verified provider-token resolution from the following India-local calendar day.
The lifecycle maintenance operation deactivates expired NIFTY/BANKNIFTY futures
and options without deleting canonical rows or historical candles; every
deactivation is written to `instrument_lifecycle_audit`.

The protected manual endpoint is
`POST /api/v1/contracts/maintenance/deactivate-expired` and requires
`X-Lifecycle-Token`, configured through `CONTRACT_LIFECYCLE_TOKEN`.
An optional background scheduler can run this operation at startup and daily
at 06:00 Asia/Kolkata. It is disabled by default; set
`CONTRACT_LIFECYCLE_AUTO_MAINTENANCE_ENABLED=true` in `.env` to enable it.
The scheduler uses a PostgreSQL advisory lock so multiple engine instances do
not concurrently process the same maintenance run.

Expiry maintenance does not settle or close existing paper positions. Position
expiry settlement requires a separately validated settlement-price workflow.


## Scheduled Dhan instrument reference refresh

The optional Dhan public instrument-master refresh downloads the official
compact CSV at startup and daily at 05:45 Asia/Kolkata when
`DHAN_MASTER_AUTO_REFRESH_ENABLED=true`. It uses the public reference-data
endpoint and does not require a Dhan Data API subscription or live-feed
credentials. Identical SHA-256 content reuses the existing staged import.
Changed content is stored as `PENDING_REVIEW` / `UNVERIFIED_SOURCE`;
the scheduler never reconciles, verifies, or activates provider mappings.
Refresh failures are logged and retried at the next scheduled run.


Open paper positions that remain after their option contract expiry are now
added to an operator review queue at the daily lifecycle run. Review them with
`GET /api/v1/paper/expiry-reviews` (optionally filter by `account_id`).
The queue is idempotent and does not close positions, calculate settlement
value, change cash/P&L, or submit an order. A verified expiry settlement-price
workflow is still required before any position can be resolved.


## Multi-indicator confluence signals

A configurable long-only confluence strategy is available through
`POST /api/v1/strategies/confluence/signals` (also forwarded by the Java
gateway). It combines fast/slow EMA trend, an RSI entry band, optional
session-VWAP confirmation, and ATR-based reference stop/target levels with a
close-confirmed trailing stop. Periods, RSI thresholds, VWAP requirement and
ATR multiples are request-configurable.

Signals are research outputs only. Reference levels are based on the signal
close and must be recalculated against an actual next-candle fill before any
paper order. The endpoint does not submit or simulate orders.


The confluence request also accepts optional higher-timeframe candles and an
`confirmation_interval` (for example, 5-minute strategy candles confirmed by
15-minute trend). A higher-timeframe candle is used only after its close is no
later than the current strategy candle close, preventing incomplete-bar
look-ahead. Both confirmation fields must be supplied together, and the
confirmation interval must be strictly higher than the strategy interval.


## Confluence strategy backtesting

`POST /api/v1/backtests/confluence/run` accepts the same confluence strategy
configuration and ordered candle series, plus starting capital, quantity and a
brokerage/tax/slippage cost model. Signals confirmed at a candle close are
filled only at the next candle open. Trades, gross/net P&L, total costs, win
rate, profit factor, max drawdown and equity curve are returned. A final-bar
signal without a following candle is not filled; any open position is
liquidated at the final candle close. This is a deterministic backtest, not
paper or live order execution.


For registered NIFTY/BANKNIFTY option contracts, the lot-sized variant is
`POST /api/v1/backtests/derivatives/confluence/run`. It requires a canonical
`contract_id`, a matching confluence strategy candle series, and a lot count.
Quantity is derived from the canonical instrument registry
(`lots × lot_size`); the request cannot override lot size. Historical candles
must not extend beyond the registered expiry date. No expiry settlement is
simulated.


## Deterministic option contract selection

`POST /api/v1/contracts/select-option` selects an active canonical NIFTY or
BANKNIFTY option using caller-supplied spot price, CE/PE side, optional exact
expiry, ATM/ITM/OTM moneyness, and a maximum strike-distance percentage. When
expiry is omitted, the selector chooses the nearest expiry that has an eligible
strike, then the closest eligible strike. The selected contract's lot size and
other metadata come from the canonical registry.

This is a deterministic contract filter, not a liquidity- or Greeks-based
recommendation. It does not fetch live spot prices; the response explicitly
states those limitations.


The dashboard now includes a confluence strategy workbench for stored NIFTY and
BANKNIFTY candles, with optional higher-timeframe confirmation and a cost-aware
signal backtest. A separate option selector displays canonical ATM/ITM/OTM
contracts from the registered instrument universe. The paper monitor also
surfaces open expired-position review items; it does not settle them.


## Confluence walk-forward validation

`POST /api/v1/backtests/confluence/walk-forward` accepts a historical candle
series, non-overlapping training/validation window sizes, and a bounded grid of
confluence parameter sets. Each fold scores candidates using training-only
drawdown-adjusted P&L: training net P&L minus starting capital multiplied by
fractional maximum drawdown. Ties are resolved by higher training net P&L,
lower drawdown, then more trades. The selected parameters are frozen before
the following validation window is evaluated. Validation windows do not overlap, and
each fold is independently capitalized; the report keeps training metrics
separate from out-of-sample metrics. This is a rolling research evaluation,
not an optimizer guarantee or a live trading mode.


The dashboard confluence workbench also exposes walk-forward validation:
choose training and validation bar counts, then compare up to five bounded
EMA/RSI/ATR parameter candidates. It displays per-fold selected parameters and out-of-sample results;
capital resets independently for each validation fold.


## Current research validation boundaries

The confluence walk-forward endpoint evaluates bounded parameter sets on rolling training windows and reports separate out-of-sample validation folds. Each fold starts with independent capital; validation windows do not overlap. This is a research diagnostic, not a guarantee of future performance. Configure brokerage, statutory charges and slippage using the applicable broker/exchange schedule; the cost model does not assume a universal fee schedule.

Intraday derivative candle validation enforces weekday and full-bar 09:15–15:30 Asia/Kolkata boundaries; daily bars are exempt from clock checks. The NSE F&O 2026–2027 weekday holiday calendar is applied to live tick aggregation, paper candles, quote-driven paper fills and derivative backtests; BSE and other years are not covered, and special-session timings, liquidity, bid/ask spreads, market impact and expiry settlement are not inferred or simulated. All current strategy and backtesting endpoints remain research-only; paper/live broker order execution is not enabled by these changes.

## Release readiness

See [the release-readiness checklist](docs/development/release-readiness.md) for the implemented milestone, external market-data dependencies, and the safety gates that must be completed before any live-trading work.
