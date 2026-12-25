from fastapi.testclient import TestClient

from app import main


client = TestClient(main.app)


def test_expiry_maintenance_is_deny_by_default(monkeypatch):
    monkeypatch.delenv("CONTRACT_LIFECYCLE_TOKEN", raising=False)
    response = client.post("/api/v1/contracts/maintenance/deactivate-expired")
    assert response.status_code == 503


def test_expiry_maintenance_requires_valid_token(monkeypatch):
    monkeypatch.setenv("CONTRACT_LIFECYCLE_TOKEN", "expected-secret")
    response = client.post(
        "/api/v1/contracts/maintenance/deactivate-expired",
        headers={"X-Lifecycle-Token": "wrong-secret"},
    )
    assert response.status_code == 403


def test_expiry_maintenance_uses_enabled_underlyings_and_retains_history(monkeypatch):
    monkeypatch.setenv("CONTRACT_LIFECYCLE_TOKEN", "expected-secret")

    class FakeRepository:
        def deactivate_expired_contracts(self, *, as_of_date, enabled_underlyings):
            assert as_of_date is not None
            assert enabled_underlyings == {"NIFTY", "BANKNIFTY"}
            return {
                "as_of_date": as_of_date.isoformat(),
                "deactivated_count": 2,
                "instrument_ids": ["expired-nifty", "expired-banknifty"],
            }

    class FakePaperRepository:
        def flag_expired_open_positions(self, *, as_of_date, enabled_underlyings):
            assert as_of_date is not None
            assert enabled_underlyings == {"NIFTY", "BANKNIFTY"}
            return {"flagged_count": 0, "reviews": []}

    monkeypatch.setattr(main, "PostgresCandleRepository", FakeRepository)
    monkeypatch.setattr(main, "PaperTradingRepository", FakePaperRepository)
    response = client.post(
        "/api/v1/contracts/maintenance/deactivate-expired",
        headers={"X-Lifecycle-Token": "expected-secret"},
    )

    assert response.status_code == 200
    assert response.json()["contracts"]["deactivated_count"] == 2
    assert response.json()["historical_data_retained"] is True
    assert response.json()["positions_auto_settled"] is False
