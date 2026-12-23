# Java–Python market-data integration

Spring Boot is the public application/API layer. The Python FastAPI service remains the owner of canonical market-data validation, instrument-universe checks and PostgreSQL candle persistence.

## Backend gateway routes

The Java backend forwards these routes to the Python engine without reimplementing market-data rules:

| Spring Boot route | Python route | Purpose |
|---|---|---|
| `POST /api/v1/market-data/import/validate` | Same path | Validate CSV without writing |
| `POST /api/v1/market-data/import` | Same path | Validate and transactionally persist CSV |
| `GET /api/v1/market-data/candles` | Same path | Retrieve candles by instrument, interval and time range |
| `GET /api/v1/universe/underlyings` | Same path | Read enabled underlyings |\n| `POST /api/v1/indicators/calculate` | Same path | Calculate EMA, RSI, session VWAP and ATR |

CSV routes accept `text/csv`. Candle retrieval requires `instrument_id`, `interval`, timezone-aware `start` and `end`; `limit` defaults to 50,000.

The gateway preserves the Python service's HTTP status and JSON response body, including validation errors. If the Python service cannot be reached, the backend returns HTTP 503 with `TRADING_ENGINE_UNAVAILABLE`.

## Configuration

Set `TRADING_ENGINE_URL` to the Python engine base URL. Docker Compose configures it as `http://trading-engine:8000`; local Spring Boot development defaults to `http://localhost:8000`.

The HTTP client uses a 3-second connection timeout and a 15-second read timeout.

## Safety boundary

These endpoints are for historical market-data workflows only. No broker adapter, order endpoint, strategy execution endpoint or live trading path is enabled by this integration. Centralized risk validation and paper-trading workflows remain separate future milestones.
