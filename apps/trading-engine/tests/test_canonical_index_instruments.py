from contextlib import nullcontext

from app.storage.postgres_candles import PostgresCandleRepository
from app.universe import UnderlyingConfig


class FakeCursor:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self):
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def transaction(self):
        return nullcontext()

    def execute(self, query, params=()):
        self.statements.append((query, params))
        if "SELECT exchange, segment, instrument_type, is_active" in query:
            return FakeCursor((params[0].split(":")[0], "EQUITY", "INDEX", True))
        return FakeCursor()


def test_ensure_index_instruments_registers_only_enabled_canonical_indices(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr("app.storage.postgres_candles.psycopg.connect", lambda *args, **kwargs: connection)
    underlyings = [
        UnderlyingConfig(symbol="NIFTY", display_name="NIFTY 50", exchange="NSE"),
        UnderlyingConfig(symbol="BANKNIFTY", display_name="NIFTY BANK", exchange="NSE"),
    ]

    count = PostgresCandleRepository("postgresql://unused").ensure_index_instruments(underlyings)

    inserts = [(query, params) for query, params in connection.statements if "INSERT INTO instruments" in query]
    assert count == 2
    assert [params[0] for _, params in inserts] == [
        "NSE:NIFTY:INDEX", "NSE:BANKNIFTY:INDEX"
    ]
    assert all("'EQUITY', 'INDEX'" in query for query, _ in inserts)
