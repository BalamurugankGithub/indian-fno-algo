import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import psycopg
import pytest

from app.contracts.market_data import Candle, CandleInterval
from app.contracts.market_tick import MarketTick
from app.contracts.paper_trading import PaperAccountCreate, PaperEntryOrderRequest, PaperExitOrderRequest, PaperRiskPreviewRequest
from app.contracts.strategy_signals import StrategySignalRequest
from app.strategies.ema_crossover import generate_ema_crossover_signals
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
        connection.execute("DELETE FROM paper_position_expiry_reviews WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_trades WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_positions WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_orders WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_market_watermarks WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_quote_watermarks WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_quote_execution_audit WHERE account_id = %s", (ACCOUNT_ID,))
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
        connection.execute("DELETE FROM paper_position_expiry_reviews WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_trades WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_positions WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_orders WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_market_watermarks WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_quote_watermarks WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_quote_execution_audit WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM paper_accounts WHERE account_id = %s", (ACCOUNT_ID,))
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", (CONTRACT_ID,))


def candle(at_minute: int, *, low="99", high="101", open_price="100", close_price="100", interval="5m") -> Candle:
    return Candle(
        instrument_id=CONTRACT_ID,
        interval=interval,
        timestamp=datetime(2027, 1, 4, 3, 45, tzinfo=timezone.utc) + timedelta(minutes=at_minute * 5),
        open=Decimal(open_price),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close_price),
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


def test_complete_manual_entry_and_exit_lifecycle_reconciles_paper_ledger(repository):
    enabled = get_enabled_underlyings()

    # A user-approved entry is queued, then filled only when the exact contract
    # candle is processed. The newly opened position is not stopped on its entry bar.
    entry = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="lifecycle-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    assert entry["status"] == "PENDING"

    entry_fill = repository.process_candle(ACCOUNT_ID, candle(0), enabled)
    assert entry["order_id"] in entry_fill["filled_order_ids"]
    assert entry_fill["rejected_orders"] == []
    positions = repository.list_positions(ACCOUNT_ID)
    assert len(positions) == 1
    position = positions[0]
    assert position["status"] == "OPEN"
    assert position["quantity"] == 25

    # A separately approved manual exit is queued; it does not fill until a
    # later candle for the same registered option contract is replayed.
    exit_order = repository.submit_exit(PaperExitOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="lifecycle-exit",
        position_id=str(position["position_id"]),
    ))
    assert exit_order["status"] == "PENDING"
    assert repository.list_positions(ACCOUNT_ID)[0]["status"] == "OPEN"

    exit_fill = repository.process_candle(
        ACCOUNT_ID,
        candle(1, low="108", high="112", open_price="110", close_price="111"),
        enabled,
    )
    assert exit_order["order_id"] in exit_fill["filled_order_ids"]
    assert exit_fill["rejected_orders"] == []
    assert exit_fill["automatic_exit_order_ids"] == []

    assert repository.list_positions(ACCOUNT_ID) == []
    closed_positions = repository.list_positions(ACCOUNT_ID, open_only=False)
    assert len(closed_positions) == 1
    assert closed_positions[0]["status"] == "CLOSED"

    orders = repository.list_orders(ACCOUNT_ID)
    lifecycle_orders = {
        order["client_order_id"]: order
        for order in orders
        if order["client_order_id"] in {"lifecycle-entry", "lifecycle-exit"}
    }
    assert lifecycle_orders["lifecycle-entry"]["status"] == "FILLED"
    assert lifecycle_orders["lifecycle-exit"]["status"] == "FILLED"
    assert lifecycle_orders["lifecycle-entry"]["fill_timestamp"] < lifecycle_orders["lifecycle-exit"]["fill_timestamp"]

    assert Decimal(closed_positions[0]["realized_pnl"]) > Decimal("0")
    with psycopg.connect(DATABASE_URL) as connection:
        trades = connection.execute(
            """
            SELECT side, realized_pnl FROM paper_trades
            WHERE account_id = %s AND position_id = %s::uuid
            ORDER BY traded_at
            """,
            (ACCOUNT_ID, str(position["position_id"])),
        ).fetchall()
    assert [trade[0] for trade in trades] == ["BUY", "SELL"]
    assert trades[1][1] is not None
    summary = repository.account_summary(ACCOUNT_ID)
    assert summary["open_positions"] == 0
    assert summary["total_orders"] == 2
    assert Decimal(summary["available_cash"]) > Decimal("0")


def test_ema_signal_to_paper_entry_exit_reconciles_costs_and_cash(repository):
    enabled = get_enabled_underlyings()
    prices = ["10", "9", "8", "9", "11", "12", "11", "8", "7"]
    underlying_candles = [
        Candle(
            instrument_id="NSE:NIFTY:INDEX",
            interval="5m",
            timestamp=candle(index).timestamp,
            open=Decimal(price),
            high=Decimal(price) + Decimal("1"),
            low=Decimal(price) - Decimal("1"),
            close=Decimal(price),
            volume=1000,
            source="SIMULATED",
        )
        for index, price in enumerate(prices)
    ]
    signals = generate_ema_crossover_signals(StrategySignalRequest(
        instrument_id="NSE:NIFTY:INDEX",
        interval="5m",
        candles=underlying_candles,
        fast_period=2,
        slow_period=3,
    ))["signals"]
    entry_signal = next(signal for signal in signals if signal["action"] == "ENTER_LONG")
    exit_signal = next(signal for signal in signals if signal["action"] == "EXIT_LONG")
    entry_time = entry_signal["earliest_execution_timestamp"]
    exit_time = exit_signal["earliest_execution_timestamp"]
    assert entry_time is not None and exit_time is not None and exit_time > entry_time

    entry_index = next(i for i in range(len(prices)) if candle(i).timestamp == entry_time)
    exit_index = next(i for i in range(len(prices)) if candle(i).timestamp == exit_time)
    entry = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="ema-paper-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
        execution_timestamp=entry_time,
        execution_interval="5m",
    ), enabled)
    assert entry["status"] == "PENDING"

    entry_result = repository.process_candle(ACCOUNT_ID, candle(entry_index), enabled)
    assert entry["order_id"] in entry_result["filled_order_ids"]
    position = repository.list_positions(ACCOUNT_ID)[0]
    assert position["opened_at"] == entry_time

    exit_order = repository.submit_exit(PaperExitOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="ema-paper-exit",
        position_id=str(position["position_id"]),
        execution_timestamp=exit_time,
        execution_interval="5m",
    ))
    assert exit_order["status"] == "PENDING"
    exit_result = repository.process_candle(
        ACCOUNT_ID,
        candle(exit_index, low="109", high="111", open_price="110", close_price="110"),
        enabled,
    )
    assert exit_order["order_id"] in exit_result["filled_order_ids"]
    assert repository.list_positions(ACCOUNT_ID) == []

    closed = repository.list_positions(ACCOUNT_ID, open_only=False)
    assert len(closed) == 1 and closed[0]["status"] == "CLOSED"
    assert closed[0]["closed_at"] == exit_time
    assert Decimal(closed[0]["realized_pnl"]) > 0

    with psycopg.connect(DATABASE_URL) as connection:
        trades = connection.execute(
            """
            SELECT side, fill_price, costs, realized_pnl
            FROM paper_trades
            WHERE account_id = %s AND position_id = %s::uuid
            ORDER BY traded_at
            """,
            (ACCOUNT_ID, str(position["position_id"])),
        ).fetchall()
    assert [trade[0] for trade in trades] == ["BUY", "SELL"]
    buy, sell = trades
    expected_net = (
        (sell[1] - buy[1]) * position["quantity"] - buy[2] - sell[2]
    )
    assert sell[3] == expected_net == Decimal(closed[0]["realized_pnl"])

    summary = repository.account_summary(ACCOUNT_ID)
    expected_cash = (
        Decimal(summary["starting_capital"])
        - buy[1] * position["quantity"] - buy[2]
        + sell[1] * position["quantity"] - sell[2]
    )
    assert Decimal(summary["available_cash"]) == expected_cash
    assert summary["open_positions"] == 0
    assert summary["total_orders"] == 2


def test_distinct_client_order_cannot_queue_duplicate_pending_entry_for_contract(repository):
    enabled = get_enabled_underlyings()
    first = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="pending-entry-first",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    assert first["status"] == "PENDING"

    with pytest.raises(ValueError, match="pending paper entry already exists"):
        repository.submit_entry(PaperEntryOrderRequest(
            account_id=ACCOUNT_ID,
            client_order_id="pending-entry-second",
            contract_id=CONTRACT_ID,
            lots=1,
            stop_loss_price=Decimal("90"),
            target_price=Decimal("120"),
        ), enabled)

    pending_buys = [
        order for order in repository.list_orders(ACCOUNT_ID)
        if order["side"] == "BUY" and order["status"] == "PENDING"
    ]
    assert len(pending_buys) == 1



def test_scheduled_entry_waits_for_exact_eligible_contract_candle(repository):
    enabled = get_enabled_underlyings()
    eligible = candle(1).timestamp
    order = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="scheduled-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
        execution_timestamp=eligible,
        execution_interval="5m",
    ), enabled)

    before = repository.process_candle(ACCOUNT_ID, candle(0), enabled)
    assert order["order_id"] not in before["filled_order_ids"]
    assert repository.list_orders(ACCOUNT_ID)[0]["status"] == "PENDING"

    exact = repository.process_candle(ACCOUNT_ID, candle(1), enabled)
    assert order["order_id"] in exact["filled_order_ids"]
    assert repository.list_positions(ACCOUNT_ID)[0]["opened_at"] == eligible


def test_scheduled_entry_is_rejected_if_exact_eligible_candle_was_missed(repository):
    enabled = get_enabled_underlyings()
    order = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="missed-scheduled-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
        execution_timestamp=candle(1).timestamp,
        execution_interval="5m",
    ), enabled)

    result = repository.process_candle(ACCOUNT_ID, candle(2), enabled)
    assert order["order_id"] not in result["filled_order_ids"]
    assert result["rejected_orders"] == [{
        "order_id": order["order_id"],
        "reason": "MISSED_ELIGIBLE_CANDLE",
    }]
    assert repository.list_positions(ACCOUNT_ID) == []


def test_scheduled_exit_before_or_at_position_open_is_rejected(repository):
    enabled = get_enabled_underlyings()
    repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="scheduled-exit-time-guard-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    repository.process_candle(ACCOUNT_ID, candle(1), enabled)
    position = repository.list_positions(ACCOUNT_ID)[0]

    for execution_timestamp in (candle(0).timestamp, position["opened_at"]):
        with pytest.raises(ValueError, match="must be later than the position open timestamp"):
            repository.submit_exit(PaperExitOrderRequest(
                account_id=ACCOUNT_ID,
                client_order_id=f"invalid-exit-{execution_timestamp.isoformat()}",
                position_id=str(position["position_id"]),
                execution_timestamp=execution_timestamp,
                execution_interval="5m",
            ))

    assert not [
        order for order in repository.list_orders(ACCOUNT_ID)
        if order["side"] == "SELL" and order["status"] == "PENDING"
    ]


def test_scheduled_manual_exit_waits_for_exact_eligible_contract_candle(repository):
    enabled = get_enabled_underlyings()
    repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="scheduled-exit-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    repository.process_candle(ACCOUNT_ID, candle(0), enabled)
    position = repository.list_positions(ACCOUNT_ID)[0]
    eligible = candle(2).timestamp
    exit_order = repository.submit_exit(PaperExitOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="scheduled-exit",
        position_id=str(position["position_id"]),
        execution_timestamp=eligible,
        execution_interval="5m",
    ))

    before = repository.process_candle(ACCOUNT_ID, candle(1), enabled)
    assert exit_order["order_id"] not in before["filled_order_ids"]
    assert repository.list_positions(ACCOUNT_ID)[0]["status"] == "OPEN"

    exact = repository.process_candle(ACCOUNT_ID, candle(2), enabled)
    assert exit_order["order_id"] in exact["filled_order_ids"]
    assert repository.list_positions(ACCOUNT_ID) == []



def test_scheduled_entry_ignores_same_timestamp_candle_from_wrong_interval(repository):
    enabled = get_enabled_underlyings()
    eligible = candle(1).timestamp
    order = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="scheduled-entry-interval",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
        execution_timestamp=eligible,
        execution_interval="5m",
    ), enabled)

    wrong_interval = candle(1, interval="1m")
    result = repository.process_candle(ACCOUNT_ID, wrong_interval, enabled)
    assert order["order_id"] not in result["filled_order_ids"]
    assert repository.list_orders(ACCOUNT_ID)[0]["status"] == "PENDING"
    assert repository.list_positions(ACCOUNT_ID) == []

    exact_interval = repository.process_candle(ACCOUNT_ID, candle(1, interval="5m"), enabled)
    assert order["order_id"] in exact_interval["filled_order_ids"]



def test_inactive_contract_is_rejected_by_paper_preview_and_entry(repository):
    enabled = get_enabled_underlyings()
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("UPDATE instruments SET is_active = FALSE WHERE instrument_id = %s", (CONTRACT_ID,))

    preview = PaperRiskPreviewRequest(
        account_id=ACCOUNT_ID,
        contract_id=CONTRACT_ID,
        lots=1,
        entry_price=Decimal("100"),
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    )
    with pytest.raises(ValueError, match="inactive"):
        repository.preview_entry(preview, enabled)

    entry = PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="inactive-contract-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    )
    with pytest.raises(ValueError, match="inactive"):
        repository.submit_entry(entry, enabled)


def test_inactive_contract_cannot_process_paper_candles(repository):
    enabled = get_enabled_underlyings()
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("UPDATE instruments SET is_active = FALSE WHERE instrument_id = %s", (CONTRACT_ID,))

    with pytest.raises(ValueError, match="active registered contract"):
        repository.process_candle(ACCOUNT_ID, candle(0), enabled)


def test_expired_but_not_yet_deactivated_contract_cannot_be_used_for_new_paper_entry(repository):
    enabled = get_enabled_underlyings()
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            "UPDATE instruments SET expiry_date = %s WHERE instrument_id = %s",
            (date(2026, 1, 1), CONTRACT_ID),
        )

    request = PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="expired-contract-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    )
    with pytest.raises(ValueError, match="Unknown or inactive"):
        repository.submit_entry(request, enabled)


def test_expired_open_paper_position_is_flagged_without_auto_settlement(repository):
    enabled = get_enabled_underlyings()
    entry = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="expiry-review-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    fill = repository.process_candle(ACCOUNT_ID, candle(0), enabled)
    assert entry["order_id"] in fill["filled_order_ids"]
    position = repository.list_positions(ACCOUNT_ID)[0]

    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            "UPDATE instruments SET expiry_date = %s WHERE instrument_id = %s",
            (date(2026, 1, 1), CONTRACT_ID),
        )

    first = repository.flag_expired_open_positions(
        as_of_date=date(2026, 1, 2), enabled_underlyings={"NIFTY"}
    )
    assert first["flagged_count"] == 1
    assert first["reviews"][0]["position_id"] == position["position_id"]

    second = repository.flag_expired_open_positions(
        as_of_date=date(2026, 1, 3), enabled_underlyings={"NIFTY"}
    )
    assert second["flagged_count"] == 0

    reviews = repository.list_expiry_reviews(account_id=ACCOUNT_ID)
    assert len(reviews) == 1
    assert reviews[0]["status"] == "OPEN_REVIEW"
    assert reviews[0]["position_status"] == "OPEN"
    assert repository.list_positions(ACCOUNT_ID)[0]["status"] == "OPEN"
    assert repository.account_summary(ACCOUNT_ID)["open_positions"] == 1



def quote_tick(received_at, *, bid="100.00", ask="100.05", last_price="100",
               bid_quantity=100, ask_quantity=100) -> MarketTick:
    return MarketTick(
        instrument_id=CONTRACT_ID,
        timestamp=received_at - timedelta(hours=1),
        received_at=received_at,
        last_price=Decimal(last_price),
        bid_price=Decimal(bid),
        ask_price=Decimal(ask),
        bid_quantity=bid_quantity,
        ask_quantity=ask_quantity,
    )


def test_quote_entry_requires_account_opt_in_and_fills_at_ask(repository):
    enabled = get_enabled_underlyings()
    order = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="quote-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    received_at = datetime(2027, 1, 4, 3, 45, tzinfo=timezone.utc)
    assert repository.account_summary(ACCOUNT_ID)["live_quote_enabled"] is False
    assert repository.list_quote_enabled_account_ids() == []

    with pytest.raises(ValueError, match="not explicitly enabled"):
        repository.process_quote(
            ACCOUNT_ID, quote_tick(received_at), enabled, observed_at=received_at
        )

    setting = repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    assert setting["live_quote_enabled"] is True
    assert repository.account_summary(ACCOUNT_ID)["live_quote_enabled"] is True
    assert repository.list_quote_enabled_account_ids() == [ACCOUNT_ID]
    result = repository.process_quote(
        ACCOUNT_ID, quote_tick(received_at), enabled, observed_at=received_at
    )

    assert order["order_id"] in result["filled_order_ids"]
    position = repository.list_positions(ACCOUNT_ID)[0]
    # Ask 100.05 + 5 bps, rounded adversely up to the 0.05 tick.
    assert position["entry_price"] == Decimal("100.15")
    assert position["opened_at"] == received_at
    assert result["execution_mode"] == "PAPER_ONLY"


def test_quote_entry_waits_when_displayed_ask_size_is_insufficient(repository):
    enabled = get_enabled_underlyings()
    order = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="quote-entry-small-depth",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    received_at = datetime(2027, 1, 4, 3, 45, tzinfo=timezone.utc)

    result = repository.process_quote(
        ACCOUNT_ID,
        quote_tick(received_at, ask_quantity=10),
        enabled,
        observed_at=received_at,
    )

    assert result["filled_order_ids"] == []
    assert result["waiting_orders"] == [{
        "order_id": order["order_id"],
        "reason": "INSUFFICIENT_DISPLAYED_LIQUIDITY",
    }]
    assert repository.list_orders(ACCOUNT_ID)[0]["status"] == "PENDING"
    assert repository.list_positions(ACCOUNT_ID) == []


def test_quote_stop_loss_uses_executable_bid_and_quote_watermark(repository):
    enabled = get_enabled_underlyings()
    order = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="quote-stop-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    received_at = datetime(2027, 1, 4, 3, 45, tzinfo=timezone.utc)
    entry = repository.process_quote(
        ACCOUNT_ID, quote_tick(received_at), enabled, observed_at=received_at
    )
    assert order["order_id"] in entry["filled_order_ids"]

    next_received = received_at + timedelta(seconds=1)
    stop = repository.process_quote(
        ACCOUNT_ID,
        quote_tick(next_received, bid="89.90", ask="90.00"),
        enabled,
        observed_at=next_received,
    )
    assert len(stop["automatic_exit_order_ids"]) == 1
    assert repository.list_positions(ACCOUNT_ID) == []
    with pytest.raises(ValueError, match="Duplicate or out-of-order"):
        repository.process_quote(
            ACCOUNT_ID,
            quote_tick(next_received, bid="89.90", ask="90.00"),
            enabled,
            observed_at=next_received,
        )


def test_quote_manual_exit_fills_at_bid(repository):
    enabled = get_enabled_underlyings()
    entry_order = repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="quote-manual-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    received_at = datetime(2027, 1, 4, 3, 45, tzinfo=timezone.utc)
    repository.process_quote(
        ACCOUNT_ID, quote_tick(received_at), enabled, observed_at=received_at
    )
    position = repository.list_positions(ACCOUNT_ID)[0]
    exit_order = repository.submit_exit(PaperExitOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="quote-manual-exit",
        position_id=str(position["position_id"]),
    ))

    next_received = received_at + timedelta(seconds=1)
    result = repository.process_quote(
        ACCOUNT_ID,
        quote_tick(next_received, bid="105.00", ask="105.05"),
        enabled,
        observed_at=next_received,
    )

    assert exit_order["order_id"] in result["filled_order_ids"]
    assert repository.list_positions(ACCOUNT_ID) == []
    closed = repository.list_positions(ACCOUNT_ID, open_only=False)[0]
    assert closed["exit_price"] == Decimal("104.90")



def test_quote_processor_rejects_stale_receipt_time(repository):
    enabled = get_enabled_underlyings()
    repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    now = datetime(2027, 1, 4, 3, 45, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="Quote is stale"):
        repository.process_quote(
            ACCOUNT_ID,
            quote_tick(now - timedelta(seconds=3)),
            enabled,
            observed_at=now,
        )



def test_quote_target_waits_until_slipped_bid_can_fill_at_target(repository):
    enabled = get_enabled_underlyings()
    repository.submit_entry(PaperEntryOrderRequest(
        account_id=ACCOUNT_ID,
        client_order_id="quote-target-entry",
        contract_id=CONTRACT_ID,
        lots=1,
        stop_loss_price=Decimal("90"),
        target_price=Decimal("120"),
    ), enabled)
    repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    received_at = datetime(2027, 1, 4, 3, 45, tzinfo=timezone.utc)
    repository.process_quote(
        ACCOUNT_ID, quote_tick(received_at), enabled, observed_at=received_at
    )

    near_target_time = received_at + timedelta(seconds=1)
    near_target = repository.process_quote(
        ACCOUNT_ID,
        quote_tick(near_target_time, bid="120.00", ask="120.05", last_price="120.00"),
        enabled,
        observed_at=near_target_time,
    )
    assert near_target["automatic_exit_order_ids"] == []
    assert near_target["waiting_orders"][0]["reason"] == "TARGET_NOT_EXECUTABLE_AFTER_SLIPPAGE"
    assert len(repository.list_positions(ACCOUNT_ID)) == 1

    target_time = near_target_time + timedelta(seconds=1)
    target = repository.process_quote(
        ACCOUNT_ID,
        quote_tick(target_time, bid="120.10", ask="120.15", last_price="120.10"),
        enabled,
        observed_at=target_time,
    )
    assert len(target["automatic_exit_order_ids"]) == 1
    assert repository.list_positions(ACCOUNT_ID) == []
    closed = repository.list_positions(ACCOUNT_ID, open_only=False)[0]
    assert closed["exit_price"] >= Decimal("120")



@pytest.mark.parametrize(
    "received_at",
    [
        datetime(2027, 1, 4, 3, 14, 59, tzinfo=timezone.utc),  # 09:14:59 IST
        datetime(2027, 1, 4, 10, 0, 0, tzinfo=timezone.utc),  # 15:30:00 IST
        datetime(2027, 1, 9, 4, 0, 0, tzinfo=timezone.utc),   # Saturday
    ],
)
def test_quote_processor_rejects_quotes_outside_regular_nse_session(repository, received_at):
    enabled = get_enabled_underlyings()
    repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    with pytest.raises(ValueError, match="outside the regular NSE trading session"):
        repository.process_quote(
            ACCOUNT_ID,
            quote_tick(received_at),
            enabled,
            observed_at=received_at,
        )



def test_quote_execution_opt_in_changes_are_audited(repository):
    repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    repository.set_quote_execution_enabled(ACCOUNT_ID, False)

    with psycopg.connect(DATABASE_URL) as connection:
        rows = connection.execute(
            """
            SELECT live_quote_enabled
            FROM paper_quote_execution_audit
            WHERE account_id = %s
            """,
            (ACCOUNT_ID,),
        ).fetchall()

    assert len(rows) == 2
    assert sorted(row[0] for row in rows) == [False, True]
    assert repository.account_summary(ACCOUNT_ID)["live_quote_enabled"] is False


def test_paper_candle_processing_rejects_weekend_intraday_candles(repository):
    weekend = candle(0).model_copy(update={
        "timestamp": datetime(2027, 1, 3, 3, 45, tzinfo=timezone.utc),
    })
    with pytest.raises(ValueError, match="weekends are not trading days"):
        repository.process_candle(ACCOUNT_ID, weekend, get_enabled_underlyings())


@pytest.mark.parametrize(
    "timestamp",
    [
        datetime(2027, 1, 4, 3, 40, tzinfo=timezone.utc),  # 09:10 IST, before open
        datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc),  # 15:30 IST, session end
    ],
)
def test_paper_candle_processing_rejects_intraday_candles_outside_session(repository, timestamp):
    invalid = candle(0).model_copy(update={"timestamp": timestamp})
    with pytest.raises(ValueError, match="outside the regular trading session"):
        repository.process_candle(ACCOUNT_ID, invalid, get_enabled_underlyings())


def test_daily_paper_candle_is_not_rejected_by_intraday_clock_guard(repository):
    daily = candle(0).model_copy(update={
        "interval": CandleInterval.ONE_DAY,
        "timestamp": datetime(2027, 1, 4, 0, 0, tzinfo=timezone.utc),
    })
    result = repository.process_candle(ACCOUNT_ID, daily, get_enabled_underlyings())
    assert result["filled_order_ids"] == []


def test_daily_paper_candle_still_rejects_weekends(repository):
    daily_weekend = candle(0).model_copy(update={
        "interval": CandleInterval.ONE_DAY,
        "timestamp": datetime(2027, 1, 3, 0, 0, tzinfo=timezone.utc),
    })
    with pytest.raises(ValueError, match="weekends are not trading days"):
        repository.process_candle(ACCOUNT_ID, daily_weekend, get_enabled_underlyings())


def test_paper_candle_processing_rejects_bars_that_finish_after_market_close(repository):
    # 15:27 IST start + 5 minutes ends after the 15:30 close.
    invalid = candle(0).model_copy(update={
        "timestamp": datetime(2027, 1, 4, 9, 57, tzinfo=timezone.utc),
    })
    with pytest.raises(ValueError, match="outside the regular trading session"):
        repository.process_candle(ACCOUNT_ID, invalid, get_enabled_underlyings())


def test_paper_candle_processing_rejects_official_nse_fo_holidays(repository):
    holiday_candle = candle(0).model_copy(update={
        "timestamp": datetime(2027, 1, 26, 3, 45, tzinfo=timezone.utc),
    })
    with pytest.raises(ValueError, match="NSE F&O market is closed"):
        repository.process_candle(ACCOUNT_ID, holiday_candle, get_enabled_underlyings())


@pytest.mark.parametrize(
    "received_at, expected_reason",
    [
        (datetime(2027, 1, 26, 3, 45, tzinfo=timezone.utc), "NSE F&O market is closed"),
        (datetime(2027, 10, 29, 3, 45, tzinfo=timezone.utc), "Muhurat special session is not supported"),
    ],
)
def test_quote_processor_rejects_nse_fo_holidays_and_unsupported_special_sessions(
    repository, received_at, expected_reason
):
    enabled = get_enabled_underlyings()
    repository.set_quote_execution_enabled(ACCOUNT_ID, True)
    with pytest.raises(ValueError, match=expected_reason):
        repository.process_quote(
            ACCOUNT_ID,
            quote_tick(received_at),
            enabled,
            observed_at=received_at,
        )
