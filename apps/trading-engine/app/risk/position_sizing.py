from decimal import Decimal, ROUND_FLOOR

from app.contracts.risk import PositionSizingRequest

ZERO = Decimal("0")
HUNDRED = Decimal("100")


def _floor_lots(budget: Decimal, per_lot: Decimal) -> int:
    if per_lot <= ZERO:
        return 0
    return int((budget / per_lot).to_integral_value(rounding=ROUND_FLOOR))


def calculate_position_size(request: PositionSizingRequest) -> dict:
    """Size whole exchange lots under both stop-loss risk and capital constraints.

    Long options reserve premium paid. Futures and short options require an
    externally sourced margin-per-lot value; this module does not estimate SPAN
    or broker margin. Estimated costs and slippage are added conservatively.
    """
    lot_size = request.contract.lot_size
    assert lot_size is not None
    per_trade_budget = request.available_capital * request.risk_percent / HUNDRED
    daily_loss_limit = request.available_capital * request.max_daily_loss_percent / HUNDRED
    daily_remaining = max(ZERO, daily_loss_limit - request.daily_realized_loss)
    aggregate_open_risk_limit = request.available_capital * request.max_total_open_risk_percent / HUNDRED
    open_risk_remaining = max(ZERO, aggregate_open_risk_limit - request.current_open_risk)
    risk_budget = min(per_trade_budget, daily_remaining, open_risk_remaining)
    capital_budget = request.available_capital * request.max_capital_usage_percent / HUNDRED
    price_risk_per_unit = (
        request.entry_price - request.stop_loss_price
        if request.direction.value == "BUY"
        else request.stop_loss_price - request.entry_price
    )
    loss_per_lot = (
        (price_risk_per_unit + request.slippage_per_unit * Decimal("2")) * lot_size
        + request.estimated_round_trip_cost_per_lot
    )
    if request.contract.instrument_type.value == "OPTION" and request.direction.value == "BUY":
        capital_required_per_lot = request.entry_price * lot_size
        capital_basis = "option_premium"
    else:
        # Do not guess futures or short-option margin. Caller must provide an
        # up-to-date per-lot requirement from its authorized broker/margin source.
        capital_required_per_lot = request.margin_required_per_lot
        capital_basis = "external_margin"
    assert capital_required_per_lot is not None

    risk_lots = _floor_lots(risk_budget, loss_per_lot)
    capital_lots = _floor_lots(capital_budget, capital_required_per_lot)
    allowed_lots = min(risk_lots, capital_lots, request.max_lots)
    allowed = allowed_lots > 0
    return {
        "allowed": allowed,
        "reason": None if allowed else (
            "DAILY_LOSS_LIMIT_REACHED" if daily_remaining == ZERO
            else "TOTAL_OPEN_RISK_LIMIT_REACHED" if open_risk_remaining == ZERO
            else "RISK_BUDGET_TOO_SMALL" if risk_lots == 0
            else "CAPITAL_LIMIT_TOO_SMALL"
        ),
        "contract_id": request.contract.instrument_id,
        "direction": request.direction.value,
        "lot_size": lot_size,
        "lots": allowed_lots,
        "quantity": allowed_lots * lot_size,
        "risk_budget": str(risk_budget),
        "per_trade_risk_budget": str(per_trade_budget),
        "daily_loss_limit": str(daily_loss_limit),
        "daily_loss_remaining": str(daily_remaining),
        "aggregate_open_risk_limit": str(aggregate_open_risk_limit),
        "open_risk_remaining": str(open_risk_remaining),
        "capital_budget": str(capital_budget),
        "estimated_loss_at_stop": str(loss_per_lot * allowed_lots),
        "estimated_capital_required": str(capital_required_per_lot * allowed_lots),
        "risk_limited_lots": risk_lots,
        "capital_limited_lots": capital_lots,
        "loss_per_lot": str(loss_per_lot),
        "capital_required_per_lot": str(capital_required_per_lot),
        "capital_requirement_basis": capital_basis,
        "assumptions": [
            "whole exchange lots only",
            "stop-loss execution is not guaranteed at the stop price",
            "slippage input is applied adversely on entry and exit",
            "costs are user-supplied estimates and may differ from actual charges",
            "margin must be refreshed from an authorized source for futures and short options",
            "this calculation does not place or authorize an order",
        ],
    }
