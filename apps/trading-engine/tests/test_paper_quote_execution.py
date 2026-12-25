from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.contracts.market_tick import MarketTick
from app.paper_quote_execution import evaluate_quote_fill


NOW = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def quote(*, received_at=NOW, trade_seconds=-3600, bid="99.97", ask="100.03",
          bid_quantity=50, ask_quantity=60):
    return MarketTick(
        instrument_id="NSE:NIFTY:2027-01-28:25000:CE",
        timestamp=NOW + timedelta(seconds=trade_seconds),
        received_at=received_at,
        last_price="100",
        bid_price=bid,
        ask_price=ask,
        bid_quantity=bid_quantity,
        ask_quantity=ask_quantity,
    )


def evaluate(tick, side, quantity=25):
    return evaluate_quote_fill(
        tick,
        side=side,
        quantity=quantity,
        tick_size=Decimal("0.05"),
        slippage_bps=Decimal("5"),
        now=NOW,
    )


def test_buy_crosses_ask_applies_adverse_slippage_and_rounds_up_to_tick():
    decision = evaluate(quote(), "BUY")
    assert decision.status == "FILLED"
    assert decision.fill_price == Decimal("100.10")
    assert decision.available_quantity == 60


def test_sell_crosses_bid_applies_adverse_slippage_and_rounds_down_to_tick():
    decision = evaluate(quote(), "SELL")
    assert decision.status == "FILLED"
    assert decision.fill_price == Decimal("99.90")
    assert decision.available_quantity == 50


def test_old_last_trade_time_does_not_invalidate_fresh_received_quote():
    decision = evaluate(quote(trade_seconds=-3600), "BUY")
    assert decision.status == "FILLED"
    assert decision.quote_received_at == NOW


@pytest.mark.parametrize(
    ("tick", "reason"),
    [
        (quote(received_at=NOW - timedelta(seconds=3)), "STALE_QUOTE"),
        (quote(received_at=NOW + timedelta(seconds=2)), "FUTURE_DATED_QUOTE"),
        (quote(ask_quantity=10), "INSUFFICIENT_DISPLAYED_LIQUIDITY"),
        (MarketTick(
            instrument_id="NSE:NIFTY:2027-01-28:25000:CE",
            timestamp=NOW,
            received_at=NOW,
            last_price="100",
        ), "MISSING_TWO_SIDED_DEPTH"),
    ],
)
def test_unusable_or_insufficient_quotes_never_fill(tick, reason):
    decision = evaluate(tick, "BUY")
    assert decision.status == "WAITING"
    assert decision.reason == reason
    assert decision.fill_price is None


def test_missing_receipt_time_never_fills():
    tick_without_receipt = quote().model_copy(update={"received_at": None})
    decision = evaluate(tick_without_receipt, "BUY")
    assert decision.status == "WAITING"
    assert decision.reason == "MISSING_RECEIPT_TIMESTAMP"


@pytest.mark.parametrize(
    ("side", "quantity", "tick_size", "slippage"),
    [
        ("HOLD", 25, Decimal("0.05"), Decimal("5")),
        ("BUY", 0, Decimal("0.05"), Decimal("5")),
        ("BUY", 25, Decimal("0"), Decimal("5")),
        ("BUY", 25, Decimal("0.05"), Decimal("1001")),
    ],
)
def test_invalid_execution_parameters_are_rejected(side, quantity, tick_size, slippage):
    with pytest.raises(ValueError):
        evaluate_quote_fill(
            quote(),
            side=side,
            quantity=quantity,
            tick_size=tick_size,
            slippage_bps=slippage,
            now=NOW,
        )
