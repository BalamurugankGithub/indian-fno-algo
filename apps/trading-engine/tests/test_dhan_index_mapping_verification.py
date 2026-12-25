from contextlib import nullcontext
from datetime import datetime, timezone

import pytest

from app.storage.provider_instrument_master import ProviderInstrumentMasterRepository


class FakeCursor:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, staged_symbol="NIFTY 50", staged_underlying="NIFTY"):
        self.staged_symbol = staged_symbol
        self.staged_underlying = staged_underlying
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def transaction(self):
        return nullcontext()

    def execute(self, query, params=()):
        self.statements.append((query, params))
        if "FROM provider_instrument_master_imports" in query:
            return FakeCursor({
                "import_id": "11111111-1111-1111-1111-111111111111",
                "provider_id": "DHAN",
                "source_uri": "https://images.dhan.co/api-data/api-scrip-master-detailed.csv",
                "source_sha256": "a" * 64,
                "imported_at": datetime.now(timezone.utc),
                "status": "PENDING_REVIEW",
            })
        if "FROM provider_instrument_master_rows" in query:
            return FakeCursor({
                "row_number": 2,
                "exchange_segment": "IDX_I",
                "provider_security_id": "13",
                "trading_symbol": self.staged_symbol,
                "underlying_symbol": self.staged_underlying,
            })
        if "FROM instruments" in query:
            return FakeCursor({
                "exchange": "NSE",
                "segment": "EQUITY",
                "instrument_type": "INDEX",
                "is_active": True,
            })
        if "FROM provider_instrument_mappings" in query:
            return FakeCursor(None)
        if "INSERT INTO provider_instrument_mappings" in query:
            return FakeCursor({
                "provider_id": "DHAN",
                "instrument_id": "NSE:NIFTY:INDEX",
                "exchange_segment": "IDX_I",
                "provider_security_id": "13",
                "is_active": True,
                "verified_at": datetime.now(timezone.utc),
            })
        return FakeCursor(None)


def test_verify_index_mapping_requires_official_index_row_and_audits(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr("app.storage.provider_instrument_master.psycopg.connect", lambda *args, **kwargs: connection)
    result = ProviderInstrumentMasterRepository("postgresql://unused").verify_index_mappings(
        import_id="11111111-1111-1111-1111-111111111111",
        selections=[{"row_number": 2, "instrument_id": "NSE:NIFTY:INDEX"}],
        reviewed_by="operator",
        rationale="Matched the official Dhan index token to NIFTY 50",
        acknowledge_unsigned_source=True,
        enabled_underlyings={"NIFTY", "BANKNIFTY"},
    )

    assert result["status"] == "VERIFIED"
    assert result["approved_rows"][0]["provider_security_id"] == "13"
    assert result["verification_method"] == "OPERATOR_REVIEW"
    assert any("provider_instrument_mapping_audit" in query for query, _ in connection.statements)


def test_verify_index_mapping_rejects_a_symbol_mismatch_before_writing(monkeypatch):
    connection = FakeConnection(staged_symbol="SENSEX", staged_underlying="SENSEX")
    monkeypatch.setattr("app.storage.provider_instrument_master.psycopg.connect", lambda *args, **kwargs: connection)
    with pytest.raises(ValueError, match="does not identify canonical index"):
        ProviderInstrumentMasterRepository("postgresql://unused").verify_index_mappings(
            import_id="11111111-1111-1111-1111-111111111111",
            selections=[{"row_number": 2, "instrument_id": "NSE:NIFTY:INDEX"}],
            reviewed_by="operator",
            rationale="Reviewing index security ID mapping",
            acknowledge_unsigned_source=True,
            enabled_underlyings={"NIFTY", "BANKNIFTY"},
        )
    assert not any("INSERT INTO provider_instrument_mappings" in query for query, _ in connection.statements)
