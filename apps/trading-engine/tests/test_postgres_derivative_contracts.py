import os
from datetime import date, datetime, timezone
from decimal import Decimal

import psycopg
import pytest

from app.contracts.market_data import Candle, Instrument
from app.storage.postgres_candles import PostgresCandleRepository
from app.universe import get_enabled_underlyings

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL integration database is not configured")
CONTRACT_ID = "NSE:NIFTY:2027-01-28:25000:CE"


@pytest.fixture
def repository():
    repo = PostgresCandleRepository(DATABASE_URL)
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM instrument_lifecycle_audit WHERE instrument_id = %s", (CONTRACT_ID,))
        connection.execute("DELETE FROM candles WHERE instrument_id = %s", (CONTRACT_ID,))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", (CONTRACT_ID,))
    yield repo
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM instrument_lifecycle_audit WHERE instrument_id = %s", (CONTRACT_ID,))
        connection.execute("DELETE FROM candles WHERE instrument_id = %s", (CONTRACT_ID,))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", (CONTRACT_ID,))


def test_registered_option_contract_accepts_candle_import(repository):
    contract = Instrument(
        instrument_id=CONTRACT_ID, exchange="NSE", segment="DERIVATIVES",
        instrument_type="OPTION", trading_symbol="NIFTY27JAN25000CE",
        underlying_symbol="NIFTY", expiry_date="2027-01-28",
        strike_price=Decimal("25000"), option_type="CE", lot_size=65,
        tick_size=Decimal("0.05"), is_active=True,
    )
    assert repository.save_contracts([contract]) == 1
    candle = Candle(
        instrument_id=CONTRACT_ID, interval="5m",
        timestamp=datetime(2026, 12, 23, 3, 45, tzinfo=timezone.utc),
        open=Decimal("100"), high=Decimal("105"), low=Decimal("99"),
        close=Decimal("103"), volume=100, source="SIMULATED",
    )
    result = repository.save_candles([candle], get_enabled_underlyings())
    assert result == {"inserted_rows": 1, "skipped_existing_rows": 0}
    assert CONTRACT_ID in repository.get_active_instrument_ids(get_enabled_underlyings())
    assert repository.list_contracts(
        underlying="NIFTY", option_type="CE", strike_price=Decimal("25000")
    )[0]["instrument_id"] == CONTRACT_ID


def test_expiry_maintenance_deactivates_only_after_expiry_and_preserves_history(repository):
    contract = Instrument(
        instrument_id=CONTRACT_ID, exchange="NSE", segment="DERIVATIVES",
        instrument_type="OPTION", trading_symbol="NIFTY27JAN25000CE",
        underlying_symbol="NIFTY", expiry_date="2027-01-28",
        strike_price=Decimal("25000"), option_type="CE", lot_size=65,
        tick_size=Decimal("0.05"), is_active=True,
    )
    repository.save_contracts([contract])
    candle = Candle(
        instrument_id=CONTRACT_ID, interval="5m",
        timestamp=datetime(2027, 1, 28, 3, 45, tzinfo=timezone.utc),
        open=Decimal("100"), high=Decimal("105"), low=Decimal("99"),
        close=Decimal("103"), volume=100, source="SIMULATED",
    )
    repository.save_candles([candle], get_enabled_underlyings())

    same_day = repository.deactivate_expired_contracts(
        as_of_date=date(2027, 1, 28), enabled_underlyings={"NIFTY"}
    )
    assert same_day["deactivated_count"] == 0
    assert CONTRACT_ID in repository.get_active_instrument_ids(get_enabled_underlyings())

    next_day = repository.deactivate_expired_contracts(
        as_of_date=date(2027, 1, 29), enabled_underlyings={"NIFTY"}
    )
    assert next_day["deactivated_count"] == 1
    assert next_day["instrument_ids"] == [CONTRACT_ID]
    assert CONTRACT_ID not in repository.get_active_instrument_ids(get_enabled_underlyings())
    assert CONTRACT_ID in repository.get_registered_instrument_ids(get_enabled_underlyings())

    history = repository.get_candles(
        instrument_id=CONTRACT_ID, interval="5m",
        start=datetime(2027, 1, 28, 3, 40, tzinfo=timezone.utc),
        end=datetime(2027, 1, 28, 3, 50, tzinfo=timezone.utc),
    )
    assert len(history) == 1
    assert history[0].close == Decimal("103")

    repeated = repository.deactivate_expired_contracts(
        as_of_date=date(2027, 1, 30), enabled_underlyings={"NIFTY"}
    )
    assert repeated["deactivated_count"] == 0
    with psycopg.connect(DATABASE_URL) as connection:
        audit_count = connection.execute(
            "SELECT COUNT(*) FROM instrument_lifecycle_audit WHERE instrument_id = %s",
            (CONTRACT_ID,),
        ).fetchone()[0]
    assert audit_count == 1


def test_contract_master_cannot_reactivate_already_expired_contract(repository):
    expired = Instrument(
        instrument_id=CONTRACT_ID, exchange="NSE", segment="DERIVATIVES",
        instrument_type="OPTION", trading_symbol="NIFTY26JAN25000CE",
        underlying_symbol="NIFTY", expiry_date="2026-01-29",
        strike_price=Decimal("25000"), option_type="CE", lot_size=65,
        tick_size=Decimal("0.05"), is_active=True,
    )
    repository.save_contracts([expired])

    with psycopg.connect(DATABASE_URL) as connection:
        active = connection.execute(
            "SELECT is_active FROM instruments WHERE instrument_id = %s",
            (CONTRACT_ID,),
        ).fetchone()[0]
    assert active is False
    assert CONTRACT_ID not in repository.get_active_instrument_ids(get_enabled_underlyings())
    assert CONTRACT_ID in repository.get_registered_instrument_ids(get_enabled_underlyings())
