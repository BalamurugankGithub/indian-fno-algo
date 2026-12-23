from fastapi import FastAPI

from app.universe import get_enabled_underlyings

app = FastAPI(
    title="Indian F&O Quant Engine",
    version="0.2.0",
    description="Quantitative calculations and backtesting API. No live order execution.",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP", "service": "trading-engine", "mode": "development"}


@app.get("/api/v1/universe/underlyings")
def list_underlyings() -> dict:
    """Return the configured, enabled trading underlyings."""
    return {
        "schema_version": 1,
        "underlyings": [item.model_dump(mode="json") for item in get_enabled_underlyings()],
    }
