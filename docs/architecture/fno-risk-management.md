# F&O risk management foundation

## Position sizing API

`POST /api/v1/risk/position-size` (also exposed through Spring Boot) accepts a
canonical derivative contract, BUY/SELL direction, entry/stop/target prices,
available capital and risk settings. It returns whole-lot quantity only. It
never submits, queues or authorizes an order.

The sizing calculation applies the tightest of:
- per-trade risk budget (`available_capital × risk_percent`);
- remaining daily realized-loss allowance;
- remaining aggregate open-risk allowance;
- capital usage budget;
- caller-supplied maximum lot count.

Estimated loss per lot includes entry-to-stop price distance, adverse
user-supplied slippage on both sides and estimated round-trip costs. Long
options reserve premium paid as capital. Futures and short options require an
external `margin_required_per_lot` value; the platform does not invent SPAN,
exposure or broker margin.

## Risk limits and safeguards

- Per-trade risk defaults to 1% and is capped at 5% of available capital.
- Daily realized-loss limit defaults to 3% and is capped at 10%.
- Aggregate open-risk limit defaults to 3% and is capped at 10%.
- Capital usage defaults to 50% and cannot exceed 100%.
- Only active derivative contracts with valid lot sizes are accepted.
- Stops and targets must be on the correct side of entry for the requested
  direction.
- Quantities are rounded down to complete exchange lots. If no full lot fits,
  the result is `allowed=false` and quantity is zero.

## Important integration boundary

This is a deterministic sizing calculator, not yet an account-aware risk
service. Daily realized loss and current open risk are supplied by the caller;
they are not yet sourced from broker positions or an internal order ledger.
Margin and cost inputs must be obtained from an authorized, current source.
The API does not independently verify account funds, broker margin, market
status, price bands, freeze quantities, contract expiry, or order permissions.

Before paper/live integration, add a durable trade/order ledger, reconcile
positions and fills, calculate daily P&L from that ledger, refresh margin and
fee schedules, enforce idempotency and concurrency-safe risk reservations,
and test rejection paths. Live order execution remains disabled.
