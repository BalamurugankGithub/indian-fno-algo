# Architecture overview

- React dashboard: operator-facing views and configuration.
- Spring Boot modular monolith: REST API, workflows, orchestration, order lifecycle, and centralized risk checks.
- Python quant engine: indicators, strategy calculations, signal generation, and backtesting.
- PostgreSQL: durable storage for instruments, market data, strategy configuration, and trade records.
- Broker adapter boundary: isolate provider-specific APIs. The core remains broker-independent.

## Principles
1. Begin with a modular monolith; avoid distributed infrastructure without a measured need.
2. Keep Java/Python communication behind versioned JSON contracts.
3. Treat generated signals as proposals, never executable orders.
4. Centralize risk validation in the backend.
5. Keep live execution disabled until historical validation and paper trading are complete.
6. Model brokerage, statutory charges, slippage, and realistic fills in backtests.
7. Strategies consume canonical instrument IDs and normalized candles, never broker-specific payloads or tokens.

## Candidate integrations
Dhan, Groww, Lemonn and INDmoney are candidate providers based on the user's current apps. API access, F&O support, market-data permissions and automated-order terms must be verified from official provider documentation before implementation. No provider is assumed to support all required capabilities.

See [market-data-contracts.md](market-data-contracts.md) for the canonical instrument and candle model.
