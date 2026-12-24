import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import psycopg
import pytest

from app.contracts.market_data import Candle
from app.contracts.paper_trading import PaperAccountCreate, PaperEntryOrderRequest, PaperExitOrderRequest
from app.storage.paper_trading import PaperTradingRepository
from app.universe import get_enabled_underlyings

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL integration database is not configured")

CONTRACT_ID = "NSE:NIFTY:2027-01-28:25000:CE"
ACCOUNT_ID = "paper-test-account"


@pytest.fixture
def repository():
    repo = PaperTradingRepository(DATABASE_URL)
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM paper_trades WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_positions WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_orders WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_market_watermarks WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_accounts WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", (CONTRACT_ID,))
        connection.execute(
            """
            INSERT INTO instruments (
                instrument_id, exchange, segment, instrument_type, trading_symbol,
                underlying_symbol, expiry_date, strike_price, option_type,
                lot_size, tick_size, is_active
            ) VALUES (%s, 'NSE', 'DERIVATIVES', 'OPTION', 'SYNTH_NIFTY_CE',
                      'NIFTY', %s, 25000, 'CE', 25, 0.05, TRUE)
            """,
            (CONTRACT_ID, date(2027, 1, 28)),
        )
    repo.create_account(PaperAccountCreate(
        account_id=ACCOUNT_ID,
        starting_capital=Decimal("1000000"),
        brokerage_per_order=Decimal("20"),
        slippage_bps=Decimal("5"),
    ))
    yield repo
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM paper_trades WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_positions WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_orders WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_market_watermarks WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_accounts WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", (CONTRACT_ID,))


def candle(at_minute: int, *, low="99", high="101", open_price="100") -> Candle:
    return Candle(
        instrument_id=CONTRACT_ID,
        interval="5m",
        timestamp=datetime(2027, 1, 4, 3, 45, tzinfo=timezone.utc) + timedelta(minutes=at_minute * 5),
        open=Decimal(open_price),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal("100"),
        volume=1000,
        source="SIMULATED",
    )


def test_paper_entry_fills_then_stop_loss_closes_position(repository):
    enabled = get_enabled_underlyings()
    submitted = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="entry-1",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    assert submitted["status"] == "PENDING"

    first = repository.process_candle(ACCOUNT_ID, candle(0), enabled)
    assert submitted["order_id"] in first["filled_order_ids"]
    positions = repository.list_positions(ACCOUNT_ID)
    assert len(positions) == 1
    assert positions[0]["quantity"] == 25

    second = repository.process_candle(ACCOUNT_ID, candle(1, low="89"), enabled)
    assert len(second["automatic_exit_order_ids"]) == 1
    assert repository.list_positions(ACCOUNT_ID) == []
    summary = repository.account_summary(ACCOUNT_ID)
    assert summary["total_orders"] == 2
    assert Decimal(summary["available_cash"]) < Decimal(summary["starting_capital"])


def test_duplicate_candle_is_rejected_and_client_order_is_idempotent(repository):
    enabled = get_enabled_underlyings()
    request = PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="entry-idempotent",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    )
    first = repository.submit_entry(request, enabled)
    replay = repository.submit_entry(request, enabled)
    assert replay["order_id"] == first["order_id"]
    assert replay["idempotent_replay"] is True

    repository.process_candle(ACCOUNT_ID, candle(0), enabled)
    with pytest.raises(ValueError, match="Duplicate or out-of-order"):
        repository.process_candle(ACCOUNT_ID, candle(0), enabled)


def test_duplicate_pending_exit_for_position_reuses_existing_order(repository):
    enabled = get_enabled_underlyings()
    entry = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="exit-guard-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    repository.process_candle(ACCOUNT_ID, candle(0), enabled)
    position = repository.list_positions(ACCOUNT_ID)[0]

    first = repository.submit_exit(PaperExitOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="exit-guard-first",
        position_id=str(position["position_id"]),
    ))
    second = repository.submit_exit(PaperExitOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="exit-guard-second",
        position_id=str(position["position_id"]),
    ))

    assert first["status"] == "PENDING"
    assert second["order_id"] == first["order_id"]
    assert second["idempotent_replay"] is True
    pending_sells = [
        order for order in repository.list_orders(ACCOUNT_ID)
        if order["side"] == "SELL" and order["status"] == "PENDING"
    ]
    assert len(pending_sells) == 1
