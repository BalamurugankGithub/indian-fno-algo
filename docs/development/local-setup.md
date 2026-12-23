# Local development

## Requirements
- Docker Desktop with Docker Compose
- Git
- Optional outside containers: Java 21, Maven 3.9+, Python 3.12+, Node.js 22+

## Start
1. Clone the repository.
2. Copy `.env.example` to `.env` and change the local database password.
3. Run `docker compose up --build` from the repository root. On a fresh PostgreSQL volume, all SQL files in `infrastructure/postgres/init` (including the paper-trading migration) are applied automatically. If you already have a database volume from an earlier phase, apply `003_paper_trading.sql` manually with `psql` before using paper endpoints.
4. Dashboard: http://localhost:5173
5. Backend health: http://localhost:8080/api/v1/health
6. Python engine health: http://localhost:8000/health
7. Stop with `docker compose down`. Add `-v` only when intentionally deleting local database data.

Use synthetic or properly licensed historical data early on. Never commit broker credentials. This scaffold does not place live orders.
