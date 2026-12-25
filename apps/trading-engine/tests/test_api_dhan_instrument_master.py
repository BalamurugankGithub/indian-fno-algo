from uuid import UUID

from fastapi.testclient import TestClient

from app.main import app
from app.storage.provider_instrument_master import ProviderInstrumentMasterRepository

client = TestClient(app)


def test_dhan_refresh_stages_official_master_without_verifying(monkeypatch):
    captured = {}

    def fetch_master():
        return (
            "exchange_segment,provider_security_id,trading_symbol,underlying_symbol,"
            "expiry_date,strike_price,option_type,lot_size,tick_size\n"
            "NSE_FNO,12345,NIFTY27JAN27000CE,,2027-01-28,27000,CE,65,0.05\n",
            "https://images.dhan.co/api-data/api-scrip-master.csv",
            "a" * 64,
        )

    def save_import(self, **kwargs):
        captured.update(kwargs)
        return {
            "import_id": UUID("00000000-0000-0000-0000-000000000002"),
            "provider_id": kwargs["provider_id"],
            "source_uri": kwargs["source_uri"],
            "status": "PENDING_REVIEW",
            "accepted_rows": kwargs["report"].accepted_rows,
        }

    monkeypatch.setattr("app.main.fetch_dhan_instrument_master", fetch_master)
    monkeypatch.setattr(ProviderInstrumentMasterRepository, "save_import", save_import)
    response = client.post(
        "/api/v1/provider-instrument-masters/dhan/refresh",
        headers={"X-Imported-By": "operator"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["provider_id"] == "DHAN"
    assert body["trust_status"] == "UNVERIFIED_SOURCE"
    assert body["source_transport"] == "HTTPS_OFFICIAL_HOST"
    assert body["source_signature_verified"] is False
    assert body["verification_performed"] is False
    assert captured["source_uri"] == "https://images.dhan.co/api-data/api-scrip-master.csv"


def test_dhan_refresh_requires_importer(monkeypatch):
    def must_not_fetch():
        raise AssertionError("must not fetch without audit identity")

    monkeypatch.setattr("app.main.fetch_dhan_instrument_master", must_not_fetch)
    response = client.post("/api/v1/provider-instrument-masters/dhan/refresh")
    assert response.status_code == 422


def test_dhan_refresh_reports_identical_source_without_new_review_import(monkeypatch):
    def fetch_master():
        return (
            "exchange_segment,provider_security_id,trading_symbol,underlying_symbol,"
            "expiry_date,strike_price,option_type,lot_size,tick_size\\n"
            "NSE_FNO,12345,NIFTY27JAN27000CE,NIFTY,2027-01-28,27000,CE,65,0.05\\n",
            "https://images.dhan.co/api-data/api-scrip-master.csv",
            "b" * 64,
        )

    def return_existing(self, **kwargs):
        return {
            "import_id": UUID("00000000-0000-0000-0000-000000000003"),
            "provider_id": "DHAN",
            "source_uri": kwargs["source_uri"],
            "status": "PENDING_REVIEW",
            "duplicate": True,
        }

    monkeypatch.setattr("app.main.fetch_dhan_instrument_master", fetch_master)
    monkeypatch.setattr(ProviderInstrumentMasterRepository, "save_import", return_existing)
    response = client.post(
        "/api/v1/provider-instrument-masters/dhan/refresh",
        headers={"X-Imported-By": "scheduler"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UNCHANGED"
    assert body["duplicate"] is True
    assert body["verification_performed"] is False
