from fastapi import FastAPI

app = FastAPI(
    title="Indian F&O Quant Engine",
    version="0.1.0",
    description="Quantitative calculations and backtesting API. No live order execution.",
)

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP", "service": "trading-engine", "mode": "development"}
