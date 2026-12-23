from fastapi import FastAPI, HTTPException, Request

from app.ingestion.csv_candles import parse_candle_csv
from app.universe import get_enabled_underlyings, load_universe

app = FastAPI(
    title="Indian F&O Quant Engine",
    version="0.3.0",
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


@app.post("/api/v1/market-data/import/validate")
async def validate_market_data_csv(request: Request) -> dict:
    """Validate a canonical candle CSV upload without persisting or trading."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"text/csv", "text/plain", "application/csv"}:
        raise HTTPException(status_code=415, detail="Send the CSV body with Content-Type: text/csv")

    try:
        csv_content = (await request.body()).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded") from exc

    universe = load_universe()
    allowed_ids = {
        f"{item.exchange}:{item.symbol}:INDEX"
        for item in universe.underlyings
        if item.enabled
    }
    report = parse_candle_csv(csv_content, allowed_ids)
    return report.model_dump(mode="json")
