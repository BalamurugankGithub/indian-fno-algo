# Local development

## Requirements
- Docker Desktop with Docker Compose
- Git
- Optional outside containers: Java 21, Maven 3.9+, Python 3.12+, Node.js 22+

## Start
1. Clone the repository.
2. Copy `.env.example` to `.env` and change the local database password.
3. Run `docker compose up --build` from the repository root. On a fresh PostgreSQL volume, all numbered SQL files in `infrastructure/postgres/init` are applied automatically in order. PostgreSQL only runs these initialization scripts when its data directory is empty. If you already have a database volume, back it up and apply only the migrations that are not yet applied, in numeric order; do not blindly rerun older SQL files. For a disposable local database that you intentionally want to reset, run `docker compose down -v` before starting again.
4. Dashboard: http://localhost:5173
5. Backend health: http://localhost:8080/api/v1/health
6. Python engine health: http://localhost:8000/health
7. Stop with `docker compose down`. Add `-v` only when intentionally deleting local database data. The CI pipeline also starts the full stack and checks all three health endpoints.

Use synthetic or properly licensed historical data early on. Never commit broker credentials. This scaffold does not place live orders.


## Market-data provider readiness

The Dhan adapter is disabled by default. No subscription or credentials are required for local development. `GET /api/v1/providers/status` reports provider readiness without exposing secrets. Do not set `DHAN_DATA_API_SUBSCRIBED=true` until the account holder has actually activated the Dhan Data API subscription. The Dhan v2 WebSocket feed runner, normalized tick pipeline, candle aggregation and quote-driven paper worker are implemented behind explicit feature flags. They require an active Dhan Data API subscription and valid credentials to connect to a real account; they remain disabled by default. No Dhan order-placement API is integrated, and the platform does not place live broker orders.
