from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.jobs import dhan_master_refresh


def test_next_dhan_master_refresh_uses_india_timezone():
    before = datetime(2026, 12, 25, 0, 10, tzinfo=timezone.utc)  # 05:40 IST
    assert dhan_master_refresh.next_run_at(before) == datetime(
        2026, 12, 25, 5, 45, tzinfo=dhan_master_refresh.INDIA
    )


def test_next_dhan_master_refresh_rolls_to_next_day():
    after = datetime(2026, 12, 25, 0, 15, tzinfo=timezone.utc)  # 05:45 IST
    assert dhan_master_refresh.next_run_at(after) == datetime(
        2026, 12, 26, 5, 45, tzinfo=dhan_master_refresh.INDIA
    )


def test_dhan_master_refresh_stages_unverified_source_and_reports_duplicate(monkeypatch):
    report = SimpleNamespace(errors=[], rejected_rows=0, records=[object()], source_sha256=None)
    monkeypatch.setattr(
        dhan_master_refresh,
        "fetch_dhan_instrument_master",
        lambda: ("csv-data", "https://images.dhan.co/api-data/api-scrip-master.csv", "a" * 64),
    )
    monkeypatch.setattr(dhan_master_refresh, "parse_provider_instrument_master", lambda content: report)

    class FakeRepository:
        def save_import(self, **kwargs):
            assert kwargs["provider_id"] == "DHAN"
            assert kwargs["imported_by"] == "scheduled-dhan-master-refresh"
            assert kwargs["report"].source_sha256 == "a" * 64
            return {"duplicate_source": True, "status": "REVIEWED"}

    monkeypatch.setattr(dhan_master_refresh, "ProviderInstrumentMasterRepository", FakeRepository)
    result = dhan_master_refresh.run_dhan_master_refresh_once()

    assert result["status"] == "UNCHANGED"
    assert result["staged_new_import"] is False
    assert result["trust_status"] == "UNVERIFIED_SOURCE"
    assert result["source_signature_verified"] is False
    assert result["verification_performed"] is False


def test_dhan_master_refresh_rejects_invalid_download(monkeypatch):
    report = SimpleNamespace(errors=["bad CSV"], rejected_rows=1, records=[], source_sha256=None)
    monkeypatch.setattr(
        dhan_master_refresh,
        "fetch_dhan_instrument_master",
        lambda: ("bad-csv", "https://images.dhan.co/api-data/api-scrip-master.csv", "b" * 64),
    )
    monkeypatch.setattr(dhan_master_refresh, "parse_provider_instrument_master", lambda content: report)

    with pytest.raises(ValueError, match="failed normalized validation"):
        dhan_master_refresh.run_dhan_master_refresh_once()
