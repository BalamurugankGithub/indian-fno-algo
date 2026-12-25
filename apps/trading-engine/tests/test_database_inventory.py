from app.storage import database_inventory


def test_database_inventory_is_read_only_and_returns_size_metrics(monkeypatch):
    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query, params=None):
            normalized = " ".join(query.split())
            if "pg_database_size" in normalized:
                return FakeCursor({
                    "database_name": "indian_fno",
                    "size_bytes": 4096,
                    "size_pretty": "4096 bytes",
                })
            if "COUNT(*)" in normalized:
                return FakeCursor({"table_count": 3})
            assert "pg_total_relation_size(relid)" in normalized
            assert params == (25,)
            return FakeCursor([{
                "schema_name": "public",
                "table_name": "candles",
                "estimated_live_rows": 100,
                "estimated_dead_rows": 2,
                "total_size_bytes": 2048,
                "total_size_pretty": "2 kB",
                "heap_size_bytes": 1024,
                "index_size_bytes": 1024,
            }])

    class FakeCursor:
        def __init__(self, value):
            self.value = value

        def fetchone(self):
            return self.value

        def fetchall(self):
            return self.value

    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setattr(database_inventory.psycopg, "connect", lambda *a, **k: FakeConnection())

    result = database_inventory.get_database_inventory()

    assert result["database"]["database_name"] == "indian_fno"
    assert result["table_count"] == 3
    assert result["tables"][0]["table_name"] == "candles"
    assert result["row_counts_are_estimates"] is True
    assert result["read_only"] is True
    assert result["cleanup_enabled"] is False


def test_database_inventory_rejects_unbounded_table_limit():
    import pytest

    with pytest.raises(ValueError):
        database_inventory.get_database_inventory(top_tables=1000)
