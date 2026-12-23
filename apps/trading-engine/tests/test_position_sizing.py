from decimal import Decimal

import pytest

from app.contracts.risk import PositionSizingRequest
from app.risk.position_sizing import calculate_position_size


def option_contract():
    return {
        "instrument_id": "NSE:NIFTY:TEST:25000:CE",
        "exchange": "NSE",
        "segment": "DERIVATIVES",
        "instrument_type": "OPTION",
        "trading_symbol": "SYNTHETIC_NIFTY_CE",
        "underlying_symbol": "NIFTY",
        "expiry_date": "2027-01-28",
        "strike_price": "25000",
        "option_type": "CE",
        "lot_size": 65,
        "tick_size": "0.05",
        "is_active": True,
    }


def test_long_option_size_respects_risk_and_premium_budget():
    request = PositionSizingRequest(
        contract=option_contract(), direction="BUY",
        entry_price=Decimal("100"), stop_loss_price=Decimal("80"),
        target_price=Decimal("140"), available_capital=Decimal("1000000"),
        risk_percent=Decimal("1"), max_capital_usage_percent=Decimal("50"),
    )
    result = calculate_position_size(request)
    assert result["allowed"] is True
    assert result["lots"] == 7
    assert result["quantity"] == 455
    assert Decimal(result["estimated_loss_at_stop"]) <= Decimal("10000")
    assert Decimal(result["estimated_capital_required"]) <= Decimal("500000")


def test_slippage_and_costs_reduce_allowed_lots():
    base = dict(
        contract=option_contract(), direction="BUY",
        entry_price="100", stop_loss_price="80", target_price="140",
        available_capital="1000000", risk_percent="1",
    )
    baseline = calculate_position_size(PositionSizingRequest(**base))
    conservative = calculate_position_size(PositionSizingRequest(
        **base, slippage_per_unit="2", estimated_round_trip_cost_per_lot="100"
    ))
    assert conservative["lots"] < baseline["lots"]


def test_futures_require_external_margin_value():
    contract = option_contract() | {
        "instrument_id": "NSE:NIFTY:TEST:FUT",
        "instrument_type": "FUTURE",
        "trading_symbol": "SYNTHETIC_NIFTY_FUT",
        "expiry_date": "2027-01-28",
        "strike_price": None,
        "option_type": None,
    }
    with pytest.raises(ValueError, match="margin_required_per_lot"):
        PositionSizingRequest(
            contract=contract, direction="BUY", entry_price="25000",
            stop_loss_price="24900", target_price="25200",
            available_capital="100000",
        )


def test_short_option_requires_external_margin_value():
    with pytest.raises(ValueError, match="margin_required_per_lot"):
        PositionSizingRequest(
            contract=option_contract(), direction="SELL",
            entry_price="100", stop_loss_price="120", target_price="60",
            available_capital="100000",
        )


def test_invalid_stop_direction_is_rejected():
    with pytest.raises(ValueError, match="below entry_price"):
        PositionSizingRequest(
            contract=option_contract(), direction="BUY",
            entry_price="100", stop_loss_price="110", target_price="130",
            available_capital="100000",
        )


def test_daily_loss_limit_blocks_new_risk():
    request = PositionSizingRequest(
        contract=option_contract(), direction="BUY",
        entry_price="100", stop_loss_price="80", target_price="140",
        available_capital="1000000", risk_percent="1",
        daily_realized_loss="30000", max_daily_loss_percent="3",
    )
    result = calculate_position_size(request)
    assert result["allowed"] is False
    assert result["lots"] == 0
    assert result["reason"] == "DAILY_LOSS_LIMIT_REACHED"


def test_aggregate_open_risk_reduces_new_position_size():
    request = PositionSizingRequest(
        contract=option_contract(), direction="BUY",
        entry_price="100", stop_loss_price="80", target_price="140",
        available_capital="1000000", risk_percent="1",
        current_open_risk="30000", max_total_open_risk_percent="3",
    )
    result = calculate_position_size(request)
    assert result["allowed"] is False
    assert result["reason"] == "TOTAL_OPEN_RISK_LIMIT_REACHED"
