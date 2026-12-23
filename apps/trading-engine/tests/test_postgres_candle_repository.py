import os
from datetime import datetime, timezone
from decimal import Decimal

import psycopg
import pytest

from app.contracts.market_data import Candle
from app.storage.postgres_candles import PostgresCandleRepository
from app.universe import get_enabled_underlyings


DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL integration database is not configured")


@pytest.fixture
def repository():
    repo = PostgresCandleRepository(DATABASE_URL)
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM candles WHERE instrument_id = %s", ("NSE:NIFTY:INDEX",))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", ("NSE:NIFTY:INDEX",))
    yield repo
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM candles WHERE instrument_id = %s", ("NSE:NIFTY:INDEX",))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", ("NSE:NIFTY:INDEX",))


def sample_candle() -> Candle:
    return Candle(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        timestamp=datetime(2026, 12, 23, 3, 45, tzinfo=timezone.utc),
        open=Decimal("25000"),
        high=Decimal("25020"),
        low=Decimal("24990"),
        close=Decimal("25010"),
        volume=1000,
        source="SIMULATED",
    )


def test_import_is_idempotent_and_existing_candles_are_skipped(repository):
    candles = [sample_candle()]
    first = repository.save_candles(candles, get_enabled_underlyings())
    second = repository.save_candles(candles, get_enabled_underlyings())

    assert first == {"inserted_rows": 1, "skipped_existing_rows": 0}
    assert second == {"inserted_rows": 0, "skipped_existing_rows": 1}


def test_query_returns_candles_in_ascending_order(repository):
    first = sample_candle()
    second = first.model_copy(update={
        "timestamp": datetime(2026, 12, 23, 3, 50, tzinfo=timezone.utc),
        "open": Decimal("25010"),
        "high": Decimal("25035"),
        "low": Decimal("25005"),
        "close": Decimal("25030"),
    })
    repository.save_candles([second, first], get_enabled_underlyings())

    result = repository.get_candles(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        start=datetime(2026, 12, 23, 3, 40, tzinfo=timezone.utc),
        end=datetime(2026, 12, 23, 4, 0, tzinfo=timezone.utc),
    )

    assert [item.timestamp for item in result] == [first.timestamp, second.timestamp]
