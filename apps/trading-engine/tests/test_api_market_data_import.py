from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

CSV_HEADER = "instrument_id,interval,timestamp,open,high,low,close,volume,source\n"


def test_market_data_csv_validation_endpoint_accepts_enabled_nifty():
    csv_body = CSV_HEADER + (
        "NSE:NIFTY:INDEX,5m,2026-12-23T09:15:00+05:30,"
        "25000,25020,24990,25010,1000,SIMULATED\n"
    )
    response = client.post(
        "/api/v1/market-data/import/validate",
        content=csv_body,
        headers={"Content-Type": "text/csv"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["accepted_rows"] == 1
    assert payload["rejected_rows"] == 0
    assert payload["candles"][0]["timestamp"] == "2026-12-23T03:45:00Z"


def test_market_data_csv_validation_endpoint_rejects_disabled_sensex():
    csv_body = CSV_HEADER + (
        "BSE:SENSEX:INDEX,5m,2026-12-23T09:15:00+05:30,"
        "80000,80020,79990,80010,1000,SIMULATED\n"
    )
    response = client.post(
        "/api/v1/market-data/import/validate",
        content=csv_body,
        headers={"Content-Type": "text/csv"},
    )

    assert response.status_code == 200
    assert response.json()["rejected_rows"] == 1


def test_market_data_csv_validation_endpoint_requires_csv_content_type():
    response = client.post(
        "/api/v1/market-data/import/validate",
        content="not csv",
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 415


def test_market_data_csv_validation_rejects_unverifiable_broker_provenance():
    csv_body = CSV_HEADER + (
        "NSE:NIFTY:INDEX,5m,2026-12-23T09:15:00+05:30,"
        "25000,25020,24990,25010,1000,BROKER\\n"
    )
    response = client.post(
        "/api/v1/market-data/import/validate",
        content=csv_body,
        headers={"Content-Type": "text/csv"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["accepted_rows"] == 0
    assert payload["rejected_rows"] == 1
    assert "provenance cannot be asserted" in payload["errors"][0]["message"]
