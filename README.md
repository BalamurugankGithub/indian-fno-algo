# Indian F&O Algo

A broker-independent algorithmic trading platform for Indian NSE derivatives, built with a modular Java + Python architecture.

## Initial scope

The first milestone establishes a local development environment and foundations for historical backtesting and paper trading. Live order execution is intentionally disabled in the initial scaffold.

## Architecture

- **Frontend:** React, TypeScript, Vite
- **Application backend:** Java 21, Spring Boot
- **Quantitative engine:** Python, FastAPI
- **Persistence:** PostgreSQL
- **Local infrastructure:** Docker Compose
- **Integration:** versioned JSON contracts between Java and Python

Spring Boot owns API/application workflows, orchestration, and centralized risk validation. Python owns indicators, strategy calculations, signal generation, and backtesting. Broker-specific functionality will be isolated behind an adapter interface; no broker has been selected.

## Planned repository layout

```text
apps/
  backend/          Spring Boot application
  frontend/         React dashboard
  trading-engine/   Python quantitative engine
packages/
  trading-contracts/ Versioned cross-language API contracts
infrastructure/
  postgres/
  docker/
docs/
  architecture/
  strategies/
tests/
  integration/
```

## Safety-first roadmap

1. Local scaffold and infrastructure
2. Java–Python contract and integration
3. Historical market-data ingestion
4. Strategy and indicator modules
5. Realistic backtesting with brokerage, statutory charges, slippage, and execution assumptions
6. Dashboard and paper trading
7. Broker adapter integration after validation
8. Live execution only after explicit configuration and extensive testing

## Getting started

See [docs/local-development.md](docs/local-development.md). Copy `.env.example` to `.env` and never commit real credentials or broker API secrets.

## Disclaimer

This software is for development, research, backtesting, and paper-trading purposes. It does not guarantee profits or provide investment advice. Validate data quality, assumptions, risk controls, and broker/exchange requirements before any real-money use.
