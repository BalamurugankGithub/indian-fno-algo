# Architecture overview

- React dashboard: operator-facing views and configuration.
- Spring Boot modular monolith: REST API, workflows, orchestration, order lifecycle, and centralized risk checks.
- Python quant engine: indicators, strategy calculations, signal generation, and backtesting.
- PostgreSQL: durable storage for instruments, market data, strategy configuration, and trade records.
- Broker adapter boundary: isolate provider-specific APIs. Broker selection remains open.

## Principles
1. Begin with a modular monolith; avoid distributed infrastructure without a measured need.
2. Keep Java/Python communication behind versioned JSON contracts.
3. Treat generated signals as proposals, never executable orders.
4. Centralize risk validation in the backend.
5. Keep live execution disabled until historical validation and paper trading are complete.
6. Model brokerage, statutory charges, slippage, and realistic fills in backtests.
