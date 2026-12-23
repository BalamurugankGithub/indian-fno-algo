from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_underlying_api_returns_enabled_symbols_only():
    response = client.get("/api/v1/universe/underlyings")
    assert response.status_code == 200
    payload = response.json()
    assert payload["schema_version"] == 1
    assert {item["symbol"] for item in payload["underlyings"]} == {"NIFTY", "BANKNIFTY"}
