from uuid import UUID

from fastapi.testclient import TestClient

from app.main import app
from app.storage.provider_instrument_master import ProviderInstrumentMasterRepository

client = TestClient(app)
HEADER = (
    "exchange_segment,provider_security_id,trading_symbol,underlying_symbol,"
    "expiry_date,strike_price,option_type,lot_size,tick_size\n"
)
VALID = HEADER + "NSE_FNO,12345,NIFTY27JAN25000CE,NIFTY,2027-01-28,25000,CE,65,0.05\n"
HEADERS = {
    "Content-Type": "text/csv",
    "X-Provider-Id": "DHAN",
    "X-Source-Label": "Dhan instrument master",
    "X-Imported-By": "operator",
}


def test_provider_master_import_stages_unverified_evidence(monkeypatch):
    captured = {}

    def save_import(self, **kwargs):
        captured.update(kwargs)
        return {
            "import_id": UUID("00000000-0000-0000-0000-000000000001"),
            "provider_id": kwargs["provider_id"],
            "source_label": kwargs["source_label"],
            "source_uri": kwargs["source_uri"],
            "source_sha256": kwargs["report"].source_sha256,
            "status": "PENDING_REVIEW",
            "total_rows": kwargs["report"].total_rows,
            "accepted_rows": kwargs["report"].accepted_rows,
            "rejected_rows": 0,
        }

    monkeypatch.setattr(ProviderInstrumentMasterRepository, "save_import", save_import)
    response = client.post(
        "/api/v1/provider-instrument-masters/import",
        content=VALID,
        headers={**HEADERS, "X-Source-Uri": "https://example.invalid/master.csv"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "PENDING_REVIEW"
    assert body["trust_status"] == "UNVERIFIED_SOURCE"
    assert body["verification_performed"] is False
    assert body["accepted_rows"] == 1
    assert captured["provider_id"] == "DHAN"
    assert captured["report"].records[0].provider_security_id == "12345"


def test_provider_master_import_requires_audit_metadata():
    response = client.post(
        "/api/v1/provider-instrument-masters/import",
        content=VALID,
        headers={"Content-Type": "text/csv"},
    )
    assert response.status_code == 422


def test_provider_master_import_rejects_invalid_rows_without_staging(monkeypatch):
    def must_not_save(*args, **kwargs):
        raise AssertionError("invalid master must not be persisted")

    monkeypatch.setattr(ProviderInstrumentMasterRepository, "save_import", must_not_save)
    invalid = VALID + "NSE_FNO,12345,DUPLICATE,NIFTY,2027-01-28,25100,CE,65,0.05\n"
    response = client.post(
        "/api/v1/provider-instrument-masters/import",
        content=invalid,
        headers=HEADERS,
    )
    assert response.status_code == 422
    assert response.json()["detail"]["validation"]["rejected_rows"] == 1


def test_provider_master_import_rejects_oversized_upload(monkeypatch):
    response = client.post(
        "/api/v1/provider-instrument-masters/import",
        content=" " * (20 * 1024 * 1024 + 1),
        headers=HEADERS,
    )
    assert response.status_code == 413


def test_provider_master_lookup_returns_unverified_status(monkeypatch):
    def get_import(self, import_id):
        assert str(import_id) == "00000000-0000-0000-0000-000000000001"
        return {
            "import_id": import_id,
            "provider_id": "DHAN",
            "status": "PENDING_REVIEW",
            "source_sha256": "a" * 64,
        }

    monkeypatch.setattr(ProviderInstrumentMasterRepository, "get_import", get_import)
    response = client.get(
        "/api/v1/provider-instrument-masters/00000000-0000-0000-0000-000000000001"
    )
    assert response.status_code == 200
    assert response.json()["trust_status"] == "UNVERIFIED_SOURCE"
    assert response.json()["verification_performed"] is False


def test_verification_is_disabled_without_server_side_review_secret(monkeypatch):
    monkeypatch.delenv("INSTRUMENT_MASTER_REVIEW_TOKEN", raising=False)
    response = client.post(
        "/api/v1/provider-instrument-masters/00000000-0000-0000-0000-000000000001/verify",
        json={
            "row_numbers": [2],
            "rationale": "Reviewed against official master",
            "acknowledge_unsigned_source": True,
        },
        headers={"X-Reviewed-By": "operator", "X-Review-Token": "anything"},
    )
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


def test_verification_rejects_invalid_operator_token(monkeypatch):
    monkeypatch.setenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "server-side-secret")
    response = client.post(
        "/api/v1/provider-instrument-masters/00000000-0000-0000-0000-000000000001/verify",
        json={
            "row_numbers": [2],
            "rationale": "Reviewed against official master",
            "acknowledge_unsigned_source": True,
        },
        headers={"X-Reviewed-By": "operator", "X-Review-Token": "wrong"},
    )
    assert response.status_code == 403


def test_verification_requires_explicit_unsigned_source_acknowledgement(monkeypatch):
    monkeypatch.setenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "server-side-secret")
    captured = {}

    def verify(self, **kwargs):
        captured.update(kwargs)
        raise ValueError("Explicit acknowledgement of the unsigned source is required")

    monkeypatch.setattr(ProviderInstrumentMasterRepository, "verify_reconciled_rows", verify)
    response = client.post(
        "/api/v1/provider-instrument-masters/00000000-0000-0000-0000-000000000001/verify",
        json={
            "row_numbers": [2],
            "rationale": "Reviewed against official master",
            "acknowledge_unsigned_source": False,
        },
        headers={"X-Reviewed-By": "reviewer-1", "X-Review-Token": "server-side-secret"},
    )
    assert response.status_code == 409
    assert captured["acknowledge_unsigned_source"] is False
    assert captured["reviewed_by"] == "reviewer-1"


def test_verification_endpoint_returns_approved_audit_result(monkeypatch):
    monkeypatch.setenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "server-side-secret")

    def verify(self, **kwargs):
        assert kwargs["row_numbers"] == [2]
        assert kwargs["reviewed_by"] == "reviewer-1"
        return {
            "status": "VERIFIED",
            "approved_rows": [{"row_number": 2, "instrument_id": "NSE:NIFTY:CONTRACT"}],
            "trust_status": "OFFICIAL_HTTPS_UNSIGNED",
            "verification_method": "OPERATOR_REVIEW",
            "verification_performed": True,
        }

    monkeypatch.setattr(ProviderInstrumentMasterRepository, "verify_reconciled_rows", verify)
    response = client.post(
        "/api/v1/provider-instrument-masters/00000000-0000-0000-0000-000000000001/verify",
        json={
            "row_numbers": [2],
            "rationale": "Checked expiry, strike, lot and tick",
            "acknowledge_unsigned_source": True,
        },
        headers={"X-Reviewed-By": "reviewer-1", "X-Review-Token": "server-side-secret"},
    )
    assert response.status_code == 200
    assert response.json()["trust_status"] == "OFFICIAL_HTTPS_UNSIGNED"
    assert response.json()["verification_method"] == "OPERATOR_REVIEW"
    assert response.json()["verification_performed"] is True


def test_mapping_revocation_is_disabled_without_review_secret(monkeypatch):
    monkeypatch.delenv("INSTRUMENT_MASTER_REVIEW_TOKEN", raising=False)
    response = client.post(
        "/api/v1/provider-instrument-masters/mappings/revoke",
        json={
            "provider_id": "DHAN",
            "instrument_id": "NSE:NIFTY:CONTRACT",
            "rationale": "Provider token is no longer valid",
        },
        headers={"X-Reviewed-By": "operator", "X-Review-Token": "anything"},
    )
    assert response.status_code == 503


def test_mapping_revocation_rejects_invalid_review_token(monkeypatch):
    monkeypatch.setenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "server-side-secret")
    response = client.post(
        "/api/v1/provider-instrument-masters/mappings/revoke",
        json={
            "provider_id": "DHAN",
            "instrument_id": "NSE:NIFTY:CONTRACT",
            "rationale": "Provider token is no longer valid",
        },
        headers={"X-Reviewed-By": "operator", "X-Review-Token": "wrong"},
    )
    assert response.status_code == 403


def test_mapping_revocation_returns_audited_result(monkeypatch):
    monkeypatch.setenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "server-side-secret")
    captured = {}

    def revoke(self, **kwargs):
        captured.update(kwargs)
        return {
            "status": "REVOKED",
            "provider_id": kwargs["provider_id"],
            "instrument_id": kwargs["instrument_id"],
            "reviewed_by": kwargs["reviewed_by"],
            "mapping": {"is_active": False, "verified_at": "2026-12-25T00:00:00Z"},
        }

    monkeypatch.setattr(ProviderInstrumentMasterRepository, "revoke_mapping", revoke)
    response = client.post(
        "/api/v1/provider-instrument-masters/mappings/revoke",
        json={
            "provider_id": "dhan",
            "instrument_id": "NSE:NIFTY:CONTRACT",
            "rationale": "Provider token is no longer valid",
        },
        headers={"X-Reviewed-By": "reviewer-1", "X-Review-Token": "server-side-secret"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "REVOKED"
    assert response.json()["mapping"]["is_active"] is False
    assert captured["provider_id"] == "DHAN"
    assert captured["reviewed_by"] == "reviewer-1"
