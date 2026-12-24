import os

import psycopg
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient

from app.main import app


DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL integration database is not configured")

client = TestClient(app)
HEADER = "instrument_id,interval,timestamp,open,high,low,close,volume,source\n"
VALID = "NSE:NIFTY:INDEX,5m,2026-12-23T09:15:00+05:30,25000,25020,24990,25010,1000,SIMULATED\n"


@pytest.fixture(autouse=True)
def clean_nifty_rows():
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM candles WHERE instrument_id = %s", ("NSE:NIFTY:INDEX",))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", ("NSE:NIFTY:INDEX",))
    yield
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM candles WHERE instrument_id = %s", ("NSE:NIFTY:INDEX",))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", ("NSE:NIFTY:INDEX",))


def test_import_endpoint_persists_and_skips_existing_rows():
    headers = {"Content-Type": "text/csv"}
    first = client.post("/api/v1/market-data/import", content=HEADER + VALID, headers=headers)
    second = client.post("/api/v1/market-data/import", content=HEADER + VALID, headers=headers)

    assert first.status_code == 200
    assert first.json()["inserted_rows"] == 1
    assert second.status_code == 200
    assert second.json()["inserted_rows"] == 0
    assert second.json()["skipped_existing_rows"] == 1


def test_import_endpoint_rejects_entire_file_if_any_row_is_invalid():
    invalid = "NSE:NIFTY:INDEX,5m,2026-12-23T09:20:00+05:30,25000,24900,24890,25010,1000,SIMULATED\n"
    response = client.post(
        "/api/v1/market-data/import",
        content=HEADER + VALID + invalid,
        headers={"Content-Type": "text/csv"},
    )

    assert response.status_code == 422
    with psycopg.connect(DATABASE_URL) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM candles WHERE instrument_id = %s",
            ("NSE:NIFTY:INDEX",),
        ).fetchone()[0]
    assert count == 0


def test_candle_query_endpoint_returns_persisted_data():
    imported = client.post(
        "/api/v1/market-data/import",
        content=HEADER + VALID,
        headers={"Content-Type": "text/csv"},
    )
    assert imported.status_code == 200

    response = client.get(
        "/api/v1/market-data/candles",
        params={
            "instrument_id": "NSE:NIFTY:INDEX",
            "interval": "5m",
            "start": "2026-12-23T03:40:00Z",
            "end": "2026-12-23T03:50:00Z",
        },
    )

    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert Decimal(response.json()["candles"][0]["close"]) == Decimal("25010")


def test_multi_candle_sample_import_and_retrieval_round_trip():
    csv_body = HEADER + (
        "NSE:NIFTY:INDEX,5m,2026-12-23T09:15:00+05:30,25000,25020,24990,25010,1000,SIMULATED\\n"
        "NSE:NIFTY:INDEX,5m,2026-12-23T09:20:00+05:30,25010,25035,25005,25030,1200,SIMULATED\\n"
        "NSE:NIFTY:INDEX,5m,2026-12-23T09:25:00+05:30,25030,25040,25015,25020,950,SIMULATED\\n"
    )
    imported = client.post(
        "/api/v1/market-data/import",
        content=csv_body,
        headers={"Content-Type": "text/csv"},
    )

    assert imported.status_code == 200
    assert imported.json()["accepted_rows"] == 3
    assert imported.json()["inserted_rows"] == 3
    assert imported.json()["skipped_existing_rows"] == 0

    response = client.get(
        "/api/v1/market-data/candles",
        params={
            "instrument_id": "NSE:NIFTY:INDEX",
            "interval": "5m",
            "start": "2026-12-23T03:40:00Z",
            "end": "2026-12-23T04:00:00Z",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 3
    assert [candle["timestamp"] for candle in payload["candles"]] == [
        "2026-12-23T03:45:00Z",
        "2026-12-23T03:50:00Z",
        "2026-12-23T03:55:00Z",
    ]
    assert [Decimal(candle["close"]) for candle in payload["candles"]] == [
        Decimal("25010"),
        Decimal("25030"),
        Decimal("25020"),
    ]
