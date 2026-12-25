"""Conservative quote-based paper fill pricing.

This module is deliberately pure: it does not access accounts, persistence,
broker APIs, or order endpoints. The repository layer can use its decisions
when it adds a quote-driven paper-order lifecycle.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from typing import Literal

from app.contracts.market_tick import MarketTick


BPS = Decimal("10000")


@dataclass(frozen=True)
class QuoteFillDecision:
    status: Literal["FILLED", "WAITING"]
    reason: str | None
    side: Literal["BUY", "SELL"]
    requested_quantity: int
    available_quantity: int
    fill_price: Decimal | None
    quote_received_at: datetime | None


def evaluate_quote_fill(
    tick: MarketTick,
    *,
    side: Literal["BUY", "SELL"],
    quantity: int,
    tick_size: Decimal,
    slippage_bps: Decimal,
    now: datetime,
    max_age: timedelta = timedelta(seconds=2),
    max_future_skew: timedelta = timedelta(seconds=1),
) -> QuoteFillDecision:
    """Evaluate an all-or-none fill against the current executable top of book.

    BUY orders cross the ask and SELL orders cross the bid. Displayed quantity
    must cover the whole order; this model never invents partial fills. Adverse
    slippage is applied before rounding to the contract tick size.
    """
    if side not in {"BUY", "SELL"}:
        raise ValueError("side must be BUY or SELL")
    if quantity < 1:
        raise ValueError("quantity must be positive")
    if tick_size <= 0:
        raise ValueError("tick_size must be positive")
    if slippage_bps < 0 or slippage_bps > Decimal("1000"):
        raise ValueError("slippage_bps must be between 0 and 1000")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must include a timezone")
    if max_age <= timedelta(0) or max_future_skew < timedelta(0):
        raise ValueError("quote age and future-skew limits are invalid")

    observed_now = now.astimezone(timezone.utc)
    received_at = tick.received_at
    if received_at is None:
        return QuoteFillDecision(
            "WAITING", "MISSING_RECEIPT_TIMESTAMP", side, quantity, 0, None, None
        )
    received_at = received_at.astimezone(timezone.utc)
    age = observed_now - received_at
    if age > max_age:
        return QuoteFillDecision(
            "WAITING", "STALE_QUOTE", side, quantity, 0, None, received_at
        )
    if age < -max_future_skew:
        return QuoteFillDecision(
            "WAITING", "FUTURE_DATED_QUOTE", side, quantity, 0, None, received_at
        )

    if (
        tick.bid_price is None or tick.ask_price is None
        or tick.bid_quantity is None or tick.ask_quantity is None
    ):
        return QuoteFillDecision(
            "WAITING", "MISSING_TWO_SIDED_DEPTH", side, quantity, 0, None, received_at
        )
    if (
        tick.bid_price > tick.ask_price
        or tick.bid_quantity <= 0
        or tick.ask_quantity <= 0
    ):
        return QuoteFillDecision(
            "WAITING", "INVALID_TOP_OF_BOOK", side, quantity, 0, None, received_at
        )

    raw_price = tick.ask_price if side == "BUY" else tick.bid_price
    available = tick.ask_quantity if side == "BUY" else tick.bid_quantity
    if available < quantity:
        return QuoteFillDecision(
            "WAITING", "INSUFFICIENT_DISPLAYED_LIQUIDITY",
            side, quantity, available, None, received_at
        )

    adjustment = slippage_bps / BPS
    slipped = raw_price * (
        Decimal("1") + adjustment if side == "BUY"
        else Decimal("1") - adjustment
    )
    rounding = ROUND_CEILING if side == "BUY" else ROUND_FLOOR
    fill_price = (slipped / tick_size).to_integral_value(rounding=rounding) * tick_size
    if fill_price <= 0:
        return QuoteFillDecision(
            "WAITING", "NON_POSITIVE_EXECUTION_PRICE",
            side, quantity, available, None, received_at
        )

    return QuoteFillDecision(
        "FILLED", None, side, quantity, available, fill_price, received_at
    )
