from datetime import datetime, timezone

from app.storage.provider_instrument_master import ProviderInstrumentMasterRepository


class Cursor:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class Connection:
    def __init__(self):
        self.import_row = {
            "import_id": "11111111-1111-1111-1111-111111111111",
            "provider_id": "DHAN",
            "source_label": "Official Dhan detailed master",
            "source_uri": "https://images.dhan.co/api-data/api-scrip-master-detailed.csv",
            "source_sha256": "a" * 64,
            "imported_at": datetime.now(timezone.utc),
            "status": "PENDING_REVIEW",
            "total_rows": 200000,
            "accepted_rows": 200000,
            "rejected_rows": 0,
        }

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=()):
        if "FROM provider_instrument_master_imports" in query:
            return Cursor(row=self.import_row, rows=[self.import_row])
        if "FROM provider_instrument_master_rows" in query:
            return Cursor(rows=[
                {
                    "row_number": 12,
                    "exchange_segment": "IDX_I",
                    "provider_security_id": "13",
                    "trading_symbol": "NIFTY 50",
                    "underlying_symbol": "NIFTY",
                },
                {
                    "row_number": 13,
                    "exchange_segment": "IDX_I",
                    "provider_security_id": "25",
                    "trading_symbol": "NIFTY BANK",
                    "underlying_symbol": "BANKNIFTY",
                },
                {
                    "row_number": 14,
                    "exchange_segment": "IDX_I",
                    "provider_security_id": "999",
                    "trading_symbol": "SOME OTHER INDEX",
                    "underlying_symbol": "OTHER",
                },
            ])
        raise AssertionError("Unexpected SQL query")


def test_list_imports_returns_recent_dhan_imports(monkeypatch):
    connection = Connection()
    monkeypatch.setattr("app.storage.provider_instrument_master.psycopg.connect", lambda *args, **kwargs: connection)
    result = ProviderInstrumentMasterRepository("postgresql://unused").list_imports("dhan", 5)
    assert len(result) == 1
    assert result[0]["provider_id"] == "DHAN"
    assert result[0]["status"] == "PENDING_REVIEW"


def test_list_index_candidates_filters_to_exact_enabled_aliases(monkeypatch):
    connection = Connection()
    monkeypatch.setattr("app.storage.provider_instrument_master.psycopg.connect", lambda *args, **kwargs: connection)
    result = ProviderInstrumentMasterRepository("postgresql://unused").list_index_candidates(
        "11111111-1111-1111-1111-111111111111",
        {"NIFTY", "BANKNIFTY"},
    )
    assert [row["candidate_instrument_id"] for row in result["index_candidates"]] == [
        "NSE:NIFTY:INDEX", "NSE:BANKNIFTY:INDEX"
    ]
    assert [row["row_number"] for row in result["index_candidates"]] == [12, 13]
