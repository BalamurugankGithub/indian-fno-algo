import os
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from app.contracts.market_data import Candle, CandleInterval, Instrument, InstrumentType
from app.contracts.market_tick import MarketTick
from app.paper_quote_execution import evaluate_quote_fill
from app.contracts.paper_trading import (
    PaperAccountCreate,
    PaperEntryOrderRequest,
    PaperExitOrderRequest,
)
from app.contracts.risk import PositionSizingRequest, TradeDirection
from app.backtesting.engine import _fill_price, _order_costs
from app.risk.position_sizing import calculate_position_size
from app.universe import UnderlyingConfig

ZERO = Decimal("0")
IST = ZoneInfo("Asia/Kolkata")


def _validate_paper_candle_session(candle: Candle) -> None:
    """Reject intraday paper candles outside the regular India trading session.

    Daily candles are exempt because providers commonly timestamp them at the
    start of the exchange date rather than at the market close. Exchange
    holidays and special sessions are not inferred by this clock-only guard.
    """
    if candle.interval == CandleInterval.ONE_DAY:
        return
    local_timestamp = candle.timestamp.astimezone(IST)
    if local_timestamp.weekday() >= 5:
        raise ValueError("Paper candle is outside the regular trading session: weekends are not trading days")
    if not time(9, 15) <= local_timestamp.time().replace(tzinfo=None) < time(15, 30):
        raise ValueError("Paper candle is outside the regular trading session (09:15–15:30 Asia/Kolkata)")


def _calculate_realized_performance(starting_capital: Decimal, trades: list[dict]) -> dict:
    """Calculate account performance from completed (SELL) ledger rows only."""
    ordered = sorted(trades, key=lambda row: (row["traded_at"], str(row["trade_id"])))
    pnl_values = [Decimal(row["realized_pnl"]) for row in ordered]
    wins = [value for value in pnl_values if value > ZERO]
    losses = [value for value in pnl_values if value < ZERO]
    total = sum(pnl_values, ZERO)
    gross_profit = sum(wins, ZERO)
    gross_loss = -sum(losses, ZERO)
    equity = starting_capital
    peak = starting_capital
    max_drawdown = ZERO
    max_drawdown_percent = ZERO
    daily: dict[str, Decimal] = {}
    weekly: dict[str, Decimal] = {}
    for row, pnl in zip(ordered, pnl_values):
        timestamp = row["traded_at"]
        local = timestamp.astimezone(IST) if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc).astimezone(IST)
        day = local.date().isoformat()
        iso = local.isocalendar()
        week = f"{iso.year}-W{iso.week:02d}"
        daily[day] = daily.get(day, ZERO) + pnl
        weekly[week] = weekly.get(week, ZERO) + pnl
        equity += pnl
        peak = max(peak, equity)
        drawdown = peak - equity
        max_drawdown = max(max_drawdown, drawdown)
        if peak > ZERO:
            max_drawdown_percent = max(max_drawdown_percent, drawdown / peak * Decimal("100"))
    count = len(pnl_values)
    return {
        "closed_trades": count,
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "breakeven_trades": count - len(wins) - len(losses),
        "win_rate_percent": str((Decimal(len(wins)) / count * Decimal("100")) if count else ZERO),
        "total_realized_pnl": str(total),
        "gross_profit": str(gross_profit),
        "gross_loss": str(gross_loss),
        "profit_factor": str(gross_profit / gross_loss) if gross_loss else (None if not gross_profit else "INF"),
        "average_win": str(gross_profit / len(wins)) if wins else None,
        "average_loss": str(sum(losses, ZERO) / len(losses)) if losses else None,
        "max_drawdown": str(max_drawdown),
        "max_drawdown_percent": str(max_drawdown_percent),
        "ending_realized_equity": str(starting_capital + total),
        "daily_pnl": [{"date": key, "realized_pnl": str(value)} for key, value in sorted(daily.items())[-30:]],
        "weekly_pnl": [{"week": key, "realized_pnl": str(value)} for key, value in sorted(weekly.items())[-12:]],
    }


class PaperTradingRepository:
    """Transactional paper-only order, position and trade ledger."""

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.getenv("DATABASE_URL")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

    @staticmethod
    def _contract(connection, contract_id: str) -> Instrument | None:
        row = connection.execute(
            """
            SELECT instrument_id, exchange, segment, instrument_type,
                   trading_symbol, underlying_symbol, expiry_date,
                   strike_price, option_type, lot_size, tick_size, is_active
            FROM instruments
            WHERE instrument_id = %s AND segment = 'DERIVATIVES'
              AND (expiry_date IS NULL OR expiry_date >= %s)
            """,
            (contract_id, datetime.now(IST).date()),
        ).fetchone()
        return Instrument.model_validate(row) if row else None

    def flag_expired_open_positions(
        self, *, as_of_date, enabled_underlyings: set[str],
    ) -> dict:
        """Create idempotent operator reviews for open positions past expiry.

        This method deliberately does not change position status, cash, P&L,
        orders, or trades. Settlement requires a separately verified price.
        """
        symbols = sorted({symbol.strip().upper() for symbol in enabled_underlyings if symbol.strip()})
        if not symbols:
            return {"as_of_date": as_of_date.isoformat(), "flagged_count": 0, "reviews": []}
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('paper-position-expiry-review'))"
                )
                rows = connection.execute(
                    """
                    WITH expired_positions AS (
                        SELECT p.position_id, p.account_id, p.contract_id, i.expiry_date
                        FROM paper_positions AS p
                        JOIN instruments AS i ON i.instrument_id = p.contract_id
                        WHERE p.status = 'OPEN'
                          AND i.instrument_type = 'OPTION'
                          AND i.segment = 'DERIVATIVES'
                          AND i.expiry_date < %s
                          AND i.underlying_symbol = ANY(%s)
                        ORDER BY i.expiry_date, p.position_id
                        FOR UPDATE OF p
                    )
                    INSERT INTO paper_position_expiry_reviews (
                        position_id, account_id, contract_id, expiry_date
                    )
                    SELECT position_id, account_id, contract_id, expiry_date
                    FROM expired_positions
                    ON CONFLICT (position_id) DO NOTHING
                    RETURNING review_id, position_id, account_id, contract_id,
                              expiry_date, status, reason, created_at
                    """,
                    (as_of_date, symbols),
                ).fetchall()
        return {
            "as_of_date": as_of_date.isoformat(),
            "flagged_count": len(rows),
            "reviews": [dict(row) for row in rows],
        }

    def list_expiry_reviews(
        self, *, account_id: str | None = None, open_only: bool = True,
    ) -> list[dict]:
        clauses = ["1 = 1"]
        params: list = []
        if open_only:
            clauses.append("review.status = 'OPEN_REVIEW'")
        if account_id:
            clauses.append("review.account_id = %s")
            params.append(account_id)
        query = """
            SELECT review.review_id, review.position_id, review.account_id,
                   review.contract_id, review.expiry_date, review.status,
                   review.reason, review.created_at, review.resolved_at,
                   review.resolved_by, review.resolution_note,
                   position.status AS position_status
            FROM paper_position_expiry_reviews AS review
            JOIN paper_positions AS position
              ON position.position_id = review.position_id
            WHERE """ + " AND ".join(clauses) + """
            ORDER BY review.created_at DESC, review.review_id DESC
        """
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            return [dict(row) for row in connection.execute(query, params).fetchall()]

    def create_account(self, request: PaperAccountCreate) -> dict:
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            row = connection.execute(
                """
                INSERT INTO paper_accounts (
                    account_id, starting_capital, available_cash, risk_percent,
                    max_daily_loss_percent, max_total_open_risk_percent,
                    max_capital_usage_percent, brokerage_per_order,
                    exchange_transaction_rate, sebi_turnover_rate, stt_sell_rate,
                    stamp_buy_rate, gst_rate, slippage_bps
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (account_id) DO NOTHING
                RETURNING account_id, starting_capital, available_cash, live_quote_enabled
                """,
                (
                    request.account_id, request.starting_capital, request.starting_capital,
                    request.risk_percent, request.max_daily_loss_percent,
                    request.max_total_open_risk_percent, request.max_capital_usage_percent,
                    request.brokerage_per_order, request.exchange_transaction_rate,
                    request.sebi_turnover_rate, request.stt_sell_rate,
                    request.stamp_buy_rate, request.gst_rate, request.slippage_bps,
                ),
            ).fetchone()
            if row is None:
                row = connection.execute(
                    "SELECT account_id, starting_capital, available_cash, live_quote_enabled FROM paper_accounts WHERE account_id = %s",
                    (request.account_id,),
                ).fetchone()
                if Decimal(row["starting_capital"]) != request.starting_capital:
                    raise ValueError("account_id already exists with a different starting_capital")
        return {key: str(value) if isinstance(value, Decimal) else value for key, value in row.items()}

    def list_accounts(self) -> list[dict]:
        """Return paper-account summaries for the local paper-trading workspace."""
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            rows = connection.execute(
                """
                SELECT account_id, starting_capital, available_cash,
                       live_quote_enabled, created_at
                FROM paper_accounts
                ORDER BY created_at DESC, account_id
                """
            ).fetchall()
        return [
            {
                **row,
                "starting_capital": str(row["starting_capital"]),
                "available_cash": str(row["available_cash"]),
            }
            for row in rows
        ]

    def preview_entry(self, request, enabled_underlyings: list[UnderlyingConfig]) -> dict:
        """Read-only preflight using the same account limits and cost model as paper fills."""
        enabled = {item.symbol for item in enabled_underlyings}
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            account = connection.execute(
                "SELECT * FROM paper_accounts WHERE account_id = %s",
                (request.account_id,),
            ).fetchone()
            if not account:
                raise ValueError("Unknown paper account")
            contract = self._contract(connection, request.contract_id)
            if contract is None or not contract.is_active:
                raise ValueError("Unknown or inactive registered derivative contract")
            if contract.instrument_type != InstrumentType.OPTION:
                raise ValueError("Paper trading currently supports long option contracts only")
            if contract.underlying_symbol not in enabled:
                raise ValueError("Contract underlying is not enabled")
            open_position = connection.execute(
                "SELECT 1 FROM paper_positions WHERE account_id = %s AND contract_id = %s AND status = 'OPEN'",
                (request.account_id, request.contract_id),
            ).fetchone()
            if open_position:
                return {
                    "allowed": False, "reason": "POSITION_ALREADY_OPEN",
                    "account_id": request.account_id, "contract_id": request.contract_id,
                    "requested_lots": request.lots, "execution_mode": "PAPER_ONLY",
                    "note": "A paper position is already open for this contract.",
                }

            local_day = datetime.now(IST).date()
            daily = connection.execute(
                """
                SELECT COALESCE(SUM(realized_pnl), 0) AS pnl
                FROM paper_trades
                WHERE account_id = %s AND realized_pnl IS NOT NULL
                  AND (traded_at AT TIME ZONE 'Asia/Kolkata')::date = %s
                """,
                (request.account_id, local_day),
            ).fetchone()
            open_risk_row = connection.execute(
                "SELECT COALESCE(SUM(open_risk), 0) AS risk FROM paper_positions WHERE account_id = %s AND status = 'OPEN'",
                (request.account_id,),
            ).fetchone()

            estimated_entry = _fill_price(request.entry_price, "BUY", account["slippage_bps"])
            if request.stop_loss_price >= estimated_entry or request.target_price <= estimated_entry:
                return {
                    "allowed": False, "reason": "STOP_TARGET_NOT_VALID_AT_ESTIMATED_FILL",
                    "account_id": request.account_id, "contract_id": request.contract_id,
                    "requested_lots": request.lots,
                    "estimated_entry_price": str(estimated_entry),
                    "execution_mode": "PAPER_ONLY",
                    "note": "Stop and target must remain on the correct side of the estimated entry after slippage.",
                }
            cost_model = self._account_cost_model(account)
            estimated_cost_per_lot = (
                _order_costs(estimated_entry, contract.lot_size, "BUY", type("Costs", (), cost_model)())
                + _order_costs(request.stop_loss_price, contract.lot_size, "SELL", type("Costs", (), cost_model)())
            )
            slippage_per_unit = estimated_entry * account["slippage_bps"] / Decimal("10000")
            sizing = calculate_position_size(PositionSizingRequest(
                contract=contract,
                direction=TradeDirection.BUY,
                entry_price=estimated_entry,
                stop_loss_price=request.stop_loss_price,
                target_price=request.target_price,
                available_capital=account["starting_capital"],
                risk_percent=account["risk_percent"],
                max_capital_usage_percent=account["max_capital_usage_percent"],
                estimated_round_trip_cost_per_lot=estimated_cost_per_lot,
                slippage_per_unit=slippage_per_unit,
                daily_realized_loss=max(ZERO, -daily["pnl"]),
                max_daily_loss_percent=account["max_daily_loss_percent"],
                current_open_risk=open_risk_row["risk"],
                max_total_open_risk_percent=account["max_total_open_risk_percent"],
                max_lots=request.lots,
            ))
            reason = sizing["reason"]
            if sizing["allowed"] and sizing["lots"] < request.lots:
                reason = "REQUESTED_LOTS_EXCEED_RISK_LIMIT"
            quantity = request.lots * contract.lot_size
            estimated_debit = estimated_entry * quantity + _order_costs(
                estimated_entry, quantity, "BUY", type("Costs", (), cost_model)()
            )
            if sizing["allowed"] and sizing["lots"] >= request.lots and estimated_debit > account["available_cash"]:
                reason = "INSUFFICIENT_PAPER_CASH"
            allowed = sizing["allowed"] and sizing["lots"] >= request.lots and estimated_debit <= account["available_cash"]
            return {
                "allowed": allowed,
                "reason": None if allowed else (reason or "RISK_LIMIT_EXCEEDED"),
                "account_id": request.account_id,
                "contract_id": request.contract_id,
                "requested_lots": request.lots,
                "quantity": quantity,
                "estimated_entry_price": str(estimated_entry),
                "stop_loss_price": str(request.stop_loss_price),
                "target_price": str(request.target_price),
                "estimated_debit": str(estimated_debit),
                "available_cash": str(account["available_cash"]),
                "risk_check": sizing,
                "execution_mode": "PAPER_ONLY",
                "note": "Read-only estimate; actual next-candle fill rechecks all risk limits and may differ.",
            }

    def submit_entry(self, request: PaperEntryOrderRequest, enabled_underlyings: list[UnderlyingConfig]) -> dict:
        order_id = str(uuid4())
        enabled = {item.symbol for item in enabled_underlyings}
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            account = connection.execute(
                "SELECT account_id FROM paper_accounts WHERE account_id = %s FOR UPDATE",
                (request.account_id,),
            ).fetchone()
            if not account:
                raise ValueError("Unknown paper account")
            contract = self._contract(connection, request.contract_id)
            if contract is None or not contract.is_active:
                raise ValueError("Unknown or inactive registered derivative contract")
            if contract.instrument_type != InstrumentType.OPTION:
                raise ValueError("Paper trading currently supports long option contracts only")
            if contract.underlying_symbol not in enabled:
                raise ValueError("Contract underlying is not enabled")
            existing = connection.execute(
                "SELECT order_id, status FROM paper_orders WHERE account_id = %s AND client_order_id = %s",
                (request.account_id, request.client_order_id),
            ).fetchone()
            if existing:
                return {"order_id": str(existing["order_id"]), "status": existing["status"], "idempotent_replay": True}
            open_position = connection.execute(
                "SELECT 1 FROM paper_positions WHERE account_id = %s AND contract_id = %s AND status = 'OPEN'",
                (request.account_id, request.contract_id),
            ).fetchone()
            if open_position:
                raise ValueError("An open paper position already exists for this contract")
            pending_entry = connection.execute(
                """
                SELECT order_id FROM paper_orders
                WHERE account_id = %s AND contract_id = %s
                  AND side = 'BUY' AND status = 'PENDING'
                ORDER BY requested_at, order_id
                LIMIT 1
                """,
                (request.account_id, request.contract_id),
            ).fetchone()
            if pending_entry:
                raise ValueError("A pending paper entry already exists for this contract")
            if request.stop_loss_price >= request.target_price:
                raise ValueError("Long option stop must be below target")
            connection.execute(
                """
                INSERT INTO paper_orders (
                    order_id, account_id, client_order_id, contract_id, side,
                    lots, quantity, stop_loss_price, target_price, execution_timestamp, execution_interval, status
                ) VALUES (%s, %s, %s, %s, 'BUY', %s, %s, %s, %s, %s, %s, 'PENDING')
                """,
                (order_id, request.account_id, request.client_order_id, request.contract_id,
                 request.lots, request.lots * contract.lot_size,
                 request.stop_loss_price, request.target_price, request.execution_timestamp,
                 request.execution_interval.value if request.execution_interval else None),
            )
        return {"order_id": order_id, "status": "PENDING", "idempotent_replay": False}

    def submit_exit(self, request: PaperExitOrderRequest) -> dict:
        order_id = str(uuid4())
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            existing = connection.execute(
                "SELECT order_id, status FROM paper_orders WHERE account_id = %s AND client_order_id = %s",
                (request.account_id, request.client_order_id),
            ).fetchone()
            if existing:
                return {"order_id": str(existing["order_id"]), "status": existing["status"], "idempotent_replay": True}
            position = connection.execute(
                """
                SELECT position_id, contract_id, lots, quantity, opened_at
                FROM paper_positions
                WHERE position_id = %s::uuid AND account_id = %s AND status = 'OPEN'
                FOR UPDATE
                """,
                (request.position_id, request.account_id),
            ).fetchone()
            if not position:
                raise ValueError("Unknown or already closed paper position")
            if request.execution_timestamp is not None and request.execution_timestamp <= position["opened_at"]:
                raise ValueError("Scheduled paper exit must be later than the position open timestamp")
            # Locking the position serializes concurrent exit requests. Reuse an
            # existing pending SELL instead of queuing duplicate exits.
            pending_exit = connection.execute(
                """
                SELECT order_id, status FROM paper_orders
                WHERE account_id = %s AND position_id = %s::uuid
                  AND side = 'SELL' AND status = 'PENDING'
                ORDER BY requested_at, order_id
                LIMIT 1
                """,
                (request.account_id, request.position_id),
            ).fetchone()
            if pending_exit:
                return {
                    "order_id": str(pending_exit["order_id"]),
                    "status": pending_exit["status"],
                    "idempotent_replay": True,
                }
            connection.execute(
                """
                INSERT INTO paper_orders (
                    order_id, account_id, client_order_id, contract_id, position_id,
                    side, lots, quantity, execution_timestamp, execution_interval, status
                ) VALUES (%s, %s, %s, %s, %s::uuid, 'SELL', %s, %s, %s, %s, 'PENDING')
                """,
                (order_id, request.account_id, request.client_order_id,
                 position["contract_id"], request.position_id,
                 position["lots"], position["quantity"], request.execution_timestamp,
                 request.execution_interval.value if request.execution_interval else None),
            )
        return {"order_id": order_id, "status": "PENDING", "idempotent_replay": False}

    @staticmethod
    def _account_cost_model(account: dict) -> dict:
        return {
            "brokerage_per_order": account["brokerage_per_order"],
            "exchange_transaction_rate": account["exchange_transaction_rate"],
            "sebi_turnover_rate": account["sebi_turnover_rate"],
            "stt_sell_rate": account["stt_sell_rate"],
            "stamp_buy_rate": account["stamp_buy_rate"],
            "gst_rate": account["gst_rate"],
            "slippage_bps": account["slippage_bps"],
        }

    def process_candle(self, account_id: str, candle: Candle, enabled_underlyings: list[UnderlyingConfig]) -> dict:
        """Fill pending paper orders at this bar's open and evaluate existing stops/targets."""
        enabled = {item.symbol for item in enabled_underlyings}
        filled: list[str] = []
        rejected: list[dict] = []
        auto_exits: list[str] = []
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            account = connection.execute(
                "SELECT * FROM paper_accounts WHERE account_id = %s FOR UPDATE",
                (account_id,),
            ).fetchone()
            if not account:
                raise ValueError("Unknown paper account")
            contract = self._contract(connection, candle.instrument_id)
            if contract is None or not contract.is_active or contract.underlying_symbol not in enabled:
                raise ValueError("Candle must belong to an active registered contract with an enabled underlying")
            if contract.instrument_type != InstrumentType.OPTION:
                raise ValueError("Paper trading currently supports long option contracts only")
            _validate_paper_candle_session(candle)

            connection.execute(
                """
                INSERT INTO paper_market_watermarks (account_id, contract_id, interval, last_candle_time)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (account_id, contract_id, interval) DO NOTHING
                """,
                (account_id, candle.instrument_id, candle.interval.value, datetime.min.replace(tzinfo=timezone.utc)),
            )
            watermark = connection.execute(
                """
                SELECT last_candle_time FROM paper_market_watermarks
                WHERE account_id = %s AND contract_id = %s AND interval = %s
                FOR UPDATE
                """,
                (account_id, candle.instrument_id, candle.interval.value),
            ).fetchone()
            if candle.timestamp <= watermark["last_candle_time"]:
                raise ValueError("Duplicate or out-of-order paper candle; timestamps must increase strictly")
            connection.execute(
                """
                UPDATE paper_market_watermarks SET last_candle_time = %s
                WHERE account_id = %s AND contract_id = %s AND interval = %s
                """,
                (candle.timestamp, account_id, candle.instrument_id, candle.interval.value),
            )

            orders = connection.execute(
                """
                SELECT * FROM paper_orders
                WHERE account_id = %s AND contract_id = %s AND status = 'PENDING'
                ORDER BY requested_at, order_id FOR UPDATE
                """,
                (account_id, candle.instrument_id),
            ).fetchall()
            cost_model = self._account_cost_model(account)
            just_opened: set[str] = set()

            for order in orders:
                eligible_at = order.get("execution_timestamp")
                eligible_interval = order.get("execution_interval")
                if eligible_at is not None:
                    if candle.interval.value != eligible_interval:
                        continue
                    if candle.timestamp < eligible_at:
                        continue
                    if candle.timestamp > eligible_at:
                        reason = "MISSED_ELIGIBLE_CANDLE"
                        connection.execute(
                            "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = %s WHERE order_id = %s",
                            (reason, order["order_id"]),
                        )
                        rejected.append({"order_id": str(order["order_id"]), "reason": reason})
                        continue
                if order["side"] == "BUY":
                    existing_position = connection.execute(
                        "SELECT 1 FROM paper_positions WHERE account_id = %s AND contract_id = %s AND status = 'OPEN'",
                        (account_id, candle.instrument_id),
                    ).fetchone()
                    if existing_position:
                        connection.execute(
                            "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = 'POSITION_ALREADY_OPEN' WHERE order_id = %s",
                            (order["order_id"],),
                        )
                        rejected.append({"order_id": str(order["order_id"]), "reason": "POSITION_ALREADY_OPEN"})
                        continue

                    local_day = candle.timestamp.astimezone(IST).date()
                    daily = connection.execute(
                        """
                        SELECT COALESCE(SUM(realized_pnl), 0) AS pnl
                        FROM paper_trades
                        WHERE account_id = %s AND realized_pnl IS NOT NULL
                          AND (traded_at AT TIME ZONE 'Asia/Kolkata')::date = %s
                        """,
                        (account_id, local_day),
                    ).fetchone()
                    open_risk_row = connection.execute(
                        "SELECT COALESCE(SUM(open_risk), 0) AS risk FROM paper_positions WHERE account_id = %s AND status = 'OPEN'",
                        (account_id,),
                    ).fetchone()
                    entry_price = _fill_price(candle.open, "BUY", account["slippage_bps"])
                    if order["stop_loss_price"] >= entry_price or order["target_price"] <= entry_price:
                        reason = "STOP_TARGET_NOT_VALID_AT_FILL_PRICE"
                        connection.execute(
                            "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = %s WHERE order_id = %s",
                            (reason, order["order_id"]),
                        )
                        rejected.append({"order_id": str(order["order_id"]), "reason": reason})
                        continue
                    estimated_exit = order["stop_loss_price"]
                    estimated_cost_per_lot = (
                        _order_costs(entry_price, contract.lot_size, "BUY", type("Costs", (), cost_model)())
                        + _order_costs(estimated_exit, contract.lot_size, "SELL", type("Costs", (), cost_model)())
                    )
                    slippage_per_unit = entry_price * account["slippage_bps"] / Decimal("10000")
                    sizing = calculate_position_size(PositionSizingRequest(
                        contract=contract,
                        direction=TradeDirection.BUY,
                        entry_price=entry_price,
                        stop_loss_price=order["stop_loss_price"],
                        target_price=order["target_price"],
                        available_capital=account["starting_capital"],
                        risk_percent=account["risk_percent"],
                        max_capital_usage_percent=account["max_capital_usage_percent"],
                        estimated_round_trip_cost_per_lot=estimated_cost_per_lot,
                        slippage_per_unit=slippage_per_unit,
                        daily_realized_loss=max(ZERO, -daily["pnl"]),
                        max_daily_loss_percent=account["max_daily_loss_percent"],
                        current_open_risk=open_risk_row["risk"],
                        max_total_open_risk_percent=account["max_total_open_risk_percent"],
                        max_lots=order["lots"],
                    ))
                    if not sizing["allowed"] or sizing["lots"] < order["lots"]:
                        reason = sizing["reason"] or "REQUESTED_LOTS_EXCEED_RISK_LIMIT"
                        connection.execute(
                            "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = %s WHERE order_id = %s",
                            (reason, order["order_id"]),
                        )
                        rejected.append({"order_id": str(order["order_id"]), "reason": reason, "risk_check": sizing})
                        continue

                    quantity = order["quantity"]
                    entry_cost = _order_costs(entry_price, quantity, "BUY", type("Costs", (), cost_model)())
                    debit = entry_price * quantity + entry_cost
                    if debit > account["available_cash"]:
                        reason = "INSUFFICIENT_PAPER_CASH"
                        connection.execute(
                            "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = %s WHERE order_id = %s",
                            (reason, order["order_id"]),
                        )
                        rejected.append({"order_id": str(order["order_id"]), "reason": reason})
                        continue

                    position_id = str(uuid4())
                    open_risk = Decimal(sizing["estimated_loss_at_stop"])
                    connection.execute(
                        """
                        UPDATE paper_accounts SET available_cash = available_cash - %s
                        WHERE account_id = %s
                        """,
                        (debit, account_id),
                    )
                    account["available_cash"] -= debit
                    connection.execute(
                        """
                        UPDATE paper_orders SET status = 'FILLED', fill_timestamp = %s, fill_price = %s
                        WHERE order_id = %s
                        """,
                        (candle.timestamp, entry_price, order["order_id"]),
                    )
                    connection.execute(
                        """
                        INSERT INTO paper_positions (
                            position_id, account_id, contract_id, entry_order_id,
                            lots, quantity, entry_price, stop_loss_price, target_price,
                            open_risk, entry_cost, opened_at, status
                        ) VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'OPEN')
                        """,
                        (position_id, account_id, candle.instrument_id, order["order_id"],
                         order["lots"], quantity, entry_price, order["stop_loss_price"],
                         order["target_price"], open_risk, entry_cost, candle.timestamp),
                    )
                    connection.execute(
                        """
                        INSERT INTO paper_trades (
                            trade_id, account_id, order_id, position_id, contract_id,
                            side, lots, quantity, fill_price, costs, traded_at
                        ) VALUES (%s::uuid, %s, %s, %s::uuid, %s, 'BUY', %s, %s, %s, %s, %s)
                        """,
                        (str(uuid4()), account_id, order["order_id"], position_id,
                         candle.instrument_id, order["lots"], quantity, entry_price,
                         entry_cost, candle.timestamp),
                    )
                    filled.append(str(order["order_id"]))
                    just_opened.add(position_id)
                else:
                    position = connection.execute(
                        """
                        SELECT * FROM paper_positions
                        WHERE position_id = %s::uuid AND account_id = %s AND status = 'OPEN'
                        FOR UPDATE
                        """,
                        (str(order["position_id"]), account_id),
                    ).fetchone()
                    if not position:
                        connection.execute(
                            "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = 'POSITION_NOT_OPEN' WHERE order_id = %s",
                            (order["order_id"],),
                        )
                        rejected.append({"order_id": str(order["order_id"]), "reason": "POSITION_NOT_OPEN"})
                        continue
                    self._close_position(connection, account, position, order, candle.timestamp,
                                          candle.open, "MANUAL_EXIT", cost_model)
                    filled.append(str(order["order_id"]))

            # Apply protective levels only to positions that existed before this bar.
            positions = connection.execute(
                "SELECT * FROM paper_positions WHERE account_id = %s AND contract_id = %s AND status = 'OPEN' FOR UPDATE",
                (account_id, candle.instrument_id),
            ).fetchall()
            for position in positions:
                if str(position["position_id"]) in just_opened:
                    continue
                stop_hit = candle.low <= position["stop_loss_price"]
                target_hit = candle.high >= position["target_price"]
                if not stop_hit and not target_hit:
                    continue
                if stop_hit:
                    raw_exit = candle.open if candle.open < position["stop_loss_price"] else position["stop_loss_price"]
                    reason = "STOP_LOSS"
                else:
                    # Do not award favourable gap improvement in a bar-only simulator.
                    raw_exit = position["target_price"]
                    reason = "TAKE_PROFIT"
                synthetic_order_id = str(uuid4())
                connection.execute(
                    """
                    INSERT INTO paper_orders (
                        order_id, account_id, client_order_id, contract_id, position_id,
                        side, lots, quantity, status, requested_at
                    ) VALUES (%s::uuid, %s, %s, %s, %s::uuid, 'SELL', %s, %s, 'PENDING', %s)
                    """,
                    (synthetic_order_id, account_id, f"AUTO-{synthetic_order_id}",
                     candle.instrument_id, str(position["position_id"]),
                     position["lots"], position["quantity"], candle.timestamp),
                )
                synthetic_order = {"order_id": synthetic_order_id}
                self._close_position(connection, account, position, synthetic_order,
                                     candle.timestamp, raw_exit, reason, cost_model)
                auto_exits.append(synthetic_order_id)

        return {"filled_order_ids": filled, "rejected_orders": rejected, "automatic_exit_order_ids": auto_exits}


    def list_quote_enabled_account_ids(self) -> list[str]:
        """Return only paper accounts that explicitly opted into live quote fills."""
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            rows = connection.execute(
                "SELECT account_id FROM paper_accounts WHERE live_quote_enabled = TRUE ORDER BY account_id"
            ).fetchall()
        return [row["account_id"] for row in rows]

    def set_quote_execution_enabled(self, account_id: str, enabled: bool) -> dict:
        """Explicitly opt one paper account into or out of quote-driven fills."""
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                row = connection.execute(
                    """
                    UPDATE paper_accounts
                    SET live_quote_enabled = %s
                    WHERE account_id = %s
                    RETURNING account_id, live_quote_enabled
                    """,
                    (enabled, account_id),
                ).fetchone()
                if row is None:
                    raise ValueError("Unknown paper account")
                connection.execute(
                    """
                    INSERT INTO paper_quote_execution_audit (
                        audit_id, account_id, live_quote_enabled
                    ) VALUES (%s::uuid, %s, %s)
                    """,
                    (str(uuid4()), account_id, enabled),
                )
        return dict(row)

    def process_quote(
        self,
        account_id: str,
        tick: MarketTick,
        enabled_underlyings: list[UnderlyingConfig],
        *,
        observed_at: datetime | None = None,
    ) -> dict:
        """Advance an opted-in paper account using one fresh two-sided quote.

        This method only mutates the paper ledger. It has no broker order path.
        Scheduled candle-bound orders are deliberately excluded.
        """
        now = observed_at or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("observed_at must include a timezone")
        now = now.astimezone(timezone.utc)
        if tick.timestamp > now + timedelta(seconds=2):
            raise ValueError("Quote provider timestamp is in the future")
        if tick.received_at is None:
            raise ValueError("Quote must include a local receipt timestamp")
        received_at = tick.received_at.astimezone(timezone.utc)
        age = now - received_at
        if age > timedelta(seconds=2):
            raise ValueError("Quote is stale")
        if age < timedelta(seconds=-1):
            raise ValueError("Quote receipt timestamp is in the future")
        local_received_at = received_at.astimezone(IST)
        if local_received_at.weekday() >= 5 or not time(9, 15) <= local_received_at.time() < time(15, 30):
            raise ValueError("Quote is outside the regular NSE trading session")
        if (
            tick.bid_price is None or tick.ask_price is None
            or tick.bid_quantity is None or tick.ask_quantity is None
            or tick.bid_quantity <= 0 or tick.ask_quantity <= 0
            or tick.bid_price > tick.ask_price
        ):
            raise ValueError("Quote must contain valid two-sided top-of-book prices and quantities")

        enabled = {item.symbol for item in enabled_underlyings}
        filled: list[str] = []
        rejected: list[dict] = []
        waiting: list[dict] = []
        automatic_exits: list[str] = []

        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                account = connection.execute(
                    "SELECT * FROM paper_accounts WHERE account_id = %s FOR UPDATE",
                    (account_id,),
                ).fetchone()
                if not account:
                    raise ValueError("Unknown paper account")
                if not account["live_quote_enabled"]:
                    raise ValueError("Paper account has not explicitly enabled quote execution")

                contract = self._contract(connection, tick.instrument_id)
                if contract is None or not contract.is_active:
                    raise ValueError("Quote must belong to an active registered derivative contract")
                if contract.instrument_type != InstrumentType.OPTION:
                    raise ValueError("Paper trading currently supports long option contracts only")
                if contract.underlying_symbol not in enabled:
                    raise ValueError("Contract underlying is not enabled")

                connection.execute(
                    """
                    INSERT INTO paper_quote_watermarks (account_id, contract_id, last_received_at)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (account_id, contract_id) DO NOTHING
                    """,
                    (account_id, tick.instrument_id, datetime.min.replace(tzinfo=timezone.utc)),
                )
                watermark = connection.execute(
                    """
                    SELECT last_received_at FROM paper_quote_watermarks
                    WHERE account_id = %s AND contract_id = %s
                    FOR UPDATE
                    """,
                    (account_id, tick.instrument_id),
                ).fetchone()
                if received_at <= watermark["last_received_at"]:
                    raise ValueError("Duplicate or out-of-order paper quote")
                connection.execute(
                    """
                    UPDATE paper_quote_watermarks SET last_received_at = %s
                    WHERE account_id = %s AND contract_id = %s
                    """,
                    (received_at, account_id, tick.instrument_id),
                )

                orders = connection.execute(
                    """
                    SELECT * FROM paper_orders
                    WHERE account_id = %s AND contract_id = %s
                      AND status = 'PENDING' AND execution_timestamp IS NULL
                    ORDER BY requested_at, order_id
                    FOR UPDATE
                    """,
                    (account_id, tick.instrument_id),
                ).fetchall()
                cost_model = self._account_cost_model(account)
                just_opened: set[str] = set()

                for order in orders:
                    if order["side"] == "BUY":
                        existing_position = connection.execute(
                            """
                            SELECT 1 FROM paper_positions
                            WHERE account_id = %s AND contract_id = %s AND status = 'OPEN'
                            """,
                            (account_id, tick.instrument_id),
                        ).fetchone()
                        if existing_position:
                            connection.execute(
                                "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = 'POSITION_ALREADY_OPEN' WHERE order_id = %s",
                                (order["order_id"],),
                            )
                            rejected.append({"order_id": str(order["order_id"]), "reason": "POSITION_ALREADY_OPEN"})
                            continue

                        decision = evaluate_quote_fill(
                            tick, side="BUY", quantity=order["quantity"],
                            tick_size=contract.tick_size,
                            slippage_bps=account["slippage_bps"], now=now,
                        )
                        if decision.status != "FILLED":
                            waiting.append({"order_id": str(order["order_id"]), "reason": decision.reason})
                            continue
                        entry_price = decision.fill_price
                        if order["stop_loss_price"] >= entry_price or order["target_price"] <= entry_price:
                            reason = "STOP_TARGET_NOT_VALID_AT_QUOTE_FILL"
                            connection.execute(
                                "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = %s WHERE order_id = %s",
                                (reason, order["order_id"]),
                            )
                            rejected.append({"order_id": str(order["order_id"]), "reason": reason})
                            continue

                        local_day = received_at.astimezone(IST).date()
                        daily = connection.execute(
                            """
                            SELECT COALESCE(SUM(realized_pnl), 0) AS pnl
                            FROM paper_trades
                            WHERE account_id = %s AND realized_pnl IS NOT NULL
                              AND (traded_at AT TIME ZONE 'Asia/Kolkata')::date = %s
                            """,
                            (account_id, local_day),
                        ).fetchone()
                        open_risk_row = connection.execute(
                            "SELECT COALESCE(SUM(open_risk), 0) AS risk FROM paper_positions WHERE account_id = %s AND status = 'OPEN'",
                            (account_id,),
                        ).fetchone()
                        estimated_cost_per_lot = (
                            _order_costs(entry_price, contract.lot_size, "BUY", type("Costs", (), cost_model)())
                            + _order_costs(order["stop_loss_price"], contract.lot_size, "SELL", type("Costs", (), cost_model)())
                        )
                        slippage_per_unit = entry_price * account["slippage_bps"] / Decimal("10000")
                        sizing = calculate_position_size(PositionSizingRequest(
                            contract=contract,
                            direction=TradeDirection.BUY,
                            entry_price=entry_price,
                            stop_loss_price=order["stop_loss_price"],
                            target_price=order["target_price"],
                            available_capital=account["starting_capital"],
                            risk_percent=account["risk_percent"],
                            max_capital_usage_percent=account["max_capital_usage_percent"],
                            estimated_round_trip_cost_per_lot=estimated_cost_per_lot,
                            slippage_per_unit=slippage_per_unit,
                            daily_realized_loss=max(ZERO, -daily["pnl"]),
                            max_daily_loss_percent=account["max_daily_loss_percent"],
                            current_open_risk=open_risk_row["risk"],
                            max_total_open_risk_percent=account["max_total_open_risk_percent"],
                            max_lots=order["lots"],
                        ))
                        if not sizing["allowed"] or sizing["lots"] < order["lots"]:
                            reason = sizing["reason"] or "REQUESTED_LOTS_EXCEED_RISK_LIMIT"
                            connection.execute(
                                "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = %s WHERE order_id = %s",
                                (reason, order["order_id"]),
                            )
                            rejected.append({"order_id": str(order["order_id"]), "reason": reason, "risk_check": sizing})
                            continue

                        quantity = order["quantity"]
                        entry_cost = _order_costs(entry_price, quantity, "BUY", type("Costs", (), cost_model)())
                        debit = entry_price * quantity + entry_cost
                        if debit > account["available_cash"]:
                            reason = "INSUFFICIENT_PAPER_CASH"
                            connection.execute(
                                "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = %s WHERE order_id = %s",
                                (reason, order["order_id"]),
                            )
                            rejected.append({"order_id": str(order["order_id"]), "reason": reason})
                            continue

                        position_id = str(uuid4())
                        open_risk = Decimal(sizing["estimated_loss_at_stop"])
                        connection.execute(
                            "UPDATE paper_accounts SET available_cash = available_cash - %s WHERE account_id = %s",
                            (debit, account_id),
                        )
                        account["available_cash"] -= debit
                        connection.execute(
                            """
                            UPDATE paper_orders SET status = 'FILLED', fill_timestamp = %s, fill_price = %s
                            WHERE order_id = %s
                            """,
                            (received_at, entry_price, order["order_id"]),
                        )
                        connection.execute(
                            """
                            INSERT INTO paper_positions (
                                position_id, account_id, contract_id, entry_order_id,
                                lots, quantity, entry_price, stop_loss_price, target_price,
                                open_risk, entry_cost, opened_at, status
                            ) VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'OPEN')
                            """,
                            (position_id, account_id, tick.instrument_id, order["order_id"],
                             order["lots"], quantity, entry_price, order["stop_loss_price"],
                             order["target_price"], open_risk, entry_cost, received_at),
                        )
                        connection.execute(
                            """
                            INSERT INTO paper_trades (
                                trade_id, account_id, order_id, position_id, contract_id,
                                side, lots, quantity, fill_price, costs, traded_at
                            ) VALUES (%s::uuid, %s, %s, %s::uuid, %s, 'BUY', %s, %s, %s, %s, %s)
                            """,
                            (str(uuid4()), account_id, order["order_id"], position_id,
                             tick.instrument_id, order["lots"], quantity, entry_price,
                             entry_cost, received_at),
                        )
                        filled.append(str(order["order_id"]))
                        just_opened.add(position_id)
                    else:
                        position = connection.execute(
                            """
                            SELECT * FROM paper_positions
                            WHERE position_id = %s::uuid AND account_id = %s AND status = 'OPEN'
                            FOR UPDATE
                            """,
                            (str(order["position_id"]), account_id),
                        ).fetchone()
                        if not position:
                            connection.execute(
                                "UPDATE paper_orders SET status = 'REJECTED', rejection_reason = 'POSITION_NOT_OPEN' WHERE order_id = %s",
                                (order["order_id"],),
                            )
                            rejected.append({"order_id": str(order["order_id"]), "reason": "POSITION_NOT_OPEN"})
                            continue
                        decision = evaluate_quote_fill(
                            tick, side="SELL", quantity=position["quantity"],
                            tick_size=contract.tick_size,
                            slippage_bps=account["slippage_bps"], now=now,
                        )
                        if decision.status != "FILLED":
                            waiting.append({"order_id": str(order["order_id"]), "reason": decision.reason})
                            continue
                        self._close_position(
                            connection, account, position, order, received_at,
                            decision.fill_price, "MANUAL_EXIT", cost_model,
                            fill_price_override=decision.fill_price,
                        )
                        filled.append(str(order["order_id"]))

                positions = connection.execute(
                    """
                    SELECT * FROM paper_positions
                    WHERE account_id = %s AND contract_id = %s AND status = 'OPEN'
                    FOR UPDATE
                    """,
                    (account_id, tick.instrument_id),
                ).fetchall()
                for position in positions:
                    if str(position["position_id"]) in just_opened:
                        continue
                    if tick.bid_price <= position["stop_loss_price"]:
                        reason = "STOP_LOSS"
                    elif tick.bid_price >= position["target_price"]:
                        reason = "TAKE_PROFIT"
                    else:
                        continue
                    decision = evaluate_quote_fill(
                        tick, side="SELL", quantity=position["quantity"],
                        tick_size=contract.tick_size,
                        slippage_bps=account["slippage_bps"], now=now,
                    )
                    if decision.status != "FILLED":
                        waiting.append({"position_id": str(position["position_id"]), "reason": decision.reason})
                        continue
                    if reason == "TAKE_PROFIT" and decision.fill_price < position["target_price"]:
                        waiting.append({
                            "position_id": str(position["position_id"]),
                            "reason": "TARGET_NOT_EXECUTABLE_AFTER_SLIPPAGE",
                        })
                        continue
                    synthetic_order_id = str(uuid4())
                    connection.execute(
                        """
                        INSERT INTO paper_orders (
                            order_id, account_id, client_order_id, contract_id, position_id,
                            side, lots, quantity, status, requested_at
                        ) VALUES (%s::uuid, %s, %s, %s, %s::uuid, 'SELL', %s, %s, 'PENDING', %s)
                        """,
                        (synthetic_order_id, account_id, f"AUTO-{synthetic_order_id}",
                         tick.instrument_id, str(position["position_id"]),
                         position["lots"], position["quantity"], received_at),
                    )
                    synthetic_order = {"order_id": synthetic_order_id}
                    self._close_position(
                        connection, account, position, synthetic_order, received_at,
                        decision.fill_price, reason, cost_model,
                        fill_price_override=decision.fill_price,
                    )
                    automatic_exits.append(synthetic_order_id)

        return {
            "execution_mode": "PAPER_ONLY",
            "quote_received_at": received_at,
            "filled_order_ids": filled,
            "waiting_orders": waiting,
            "rejected_orders": rejected,
            "automatic_exit_order_ids": automatic_exits,
        }

    @staticmethod
    def _close_position(connection, account: dict, position: dict, order: dict,
                        timestamp: datetime, raw_price: Decimal, reason: str, cost_model: dict,
                        *, fill_price_override: Decimal | None = None) -> None:
        exit_price = fill_price_override if fill_price_override is not None else _fill_price(raw_price, "SELL", account["slippage_bps"])
        exit_cost = _order_costs(exit_price, position["quantity"], "SELL", type("Costs", (), cost_model)())
        gross = (exit_price - position["entry_price"]) * position["quantity"]
        net = gross - position["entry_cost"] - exit_cost
        proceeds = exit_price * position["quantity"] - exit_cost
        connection.execute(
            "UPDATE paper_accounts SET available_cash = available_cash + %s WHERE account_id = %s",
            (proceeds, position["account_id"]),
        )
        connection.execute(
            """
            UPDATE paper_positions SET status = 'CLOSED', exit_price = %s,
                closed_at = %s, realized_pnl = %s, open_risk = 0
            WHERE position_id = %s::uuid
            """,
            (exit_price, timestamp, net, str(position["position_id"])),
        )
        connection.execute(
            "UPDATE paper_orders SET status = 'FILLED', fill_timestamp = %s, fill_price = %s WHERE order_id = %s::uuid",
            (timestamp, exit_price, str(order["order_id"])),
        )
        connection.execute(
            """
            INSERT INTO paper_trades (
                trade_id, account_id, order_id, position_id, contract_id,
                side, lots, quantity, fill_price, costs, realized_pnl, traded_at
            ) VALUES (%s::uuid, %s, %s::uuid, %s::uuid, %s, 'SELL', %s, %s, %s, %s, %s, %s)
            """,
            (str(uuid4()), position["account_id"], str(order["order_id"]),
             str(position["position_id"]), position["contract_id"],
             position["lots"], position["quantity"], exit_price, exit_cost, net, timestamp),
        )

    def list_orders(self, account_id: str) -> list[dict]:
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            rows = connection.execute(
                "SELECT * FROM paper_orders WHERE account_id = %s ORDER BY requested_at DESC",
                (account_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_positions(self, account_id: str, open_only: bool = True) -> list[dict]:
        query = "SELECT * FROM paper_positions WHERE account_id = %s"
        if open_only:
            query += " AND status = 'OPEN'"
        query += " ORDER BY opened_at DESC"
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            rows = connection.execute(query, (account_id,)).fetchall()
        return [dict(row) for row in rows]

    def performance_summary(self, account_id: str) -> dict:
        """Summarize completed paper trades; entry rows are excluded from realized metrics."""
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            account = connection.execute(
                "SELECT starting_capital FROM paper_accounts WHERE account_id = %s",
                (account_id,),
            ).fetchone()
            if not account:
                raise ValueError("Unknown paper account")
            trades = connection.execute(
                """
                SELECT trade_id, order_id, position_id, contract_id, side, lots,
                       quantity, fill_price, costs, realized_pnl, traded_at
                FROM paper_trades
                WHERE account_id = %s
                ORDER BY traded_at DESC, trade_id DESC
                """,
                (account_id,),
            ).fetchall()
            realized = [row for row in trades if row["realized_pnl"] is not None]
        metrics = _calculate_realized_performance(
            Decimal(account["starting_capital"]), realized
        )
        return {
            "account_id": account_id,
            "starting_capital": str(account["starting_capital"]),
            "metrics": metrics,
            "trade_count": len(trades),
            "trades": [
                {key: (str(value) if isinstance(value, Decimal) else value) for key, value in row.items()}
                for row in trades
            ],
        }

    def account_summary(self, account_id: str) -> dict:
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            account = connection.execute(
                "SELECT account_id, starting_capital, available_cash, live_quote_enabled FROM paper_accounts WHERE account_id = %s",
                (account_id,),
            ).fetchone()
            if not account:
                raise ValueError("Unknown paper account")
            pnl = connection.execute(
                """
                SELECT COALESCE(SUM(realized_pnl), 0) AS realized_pnl_today
                FROM paper_trades
                WHERE account_id = %s AND realized_pnl IS NOT NULL
                  AND (traded_at AT TIME ZONE 'Asia/Kolkata')::date =
                      (NOW() AT TIME ZONE 'Asia/Kolkata')::date
                """,
                (account_id,),
            ).fetchone()["realized_pnl_today"]
            open_data = connection.execute(
                """
                SELECT COUNT(*) AS positions, COALESCE(SUM(open_risk), 0) AS open_risk
                FROM paper_positions WHERE account_id = %s AND status = 'OPEN'
                """,
                (account_id,),
            ).fetchone()
            total_orders = connection.execute(
                "SELECT COUNT(*) AS total FROM paper_orders WHERE account_id = %s",
                (account_id,),
            ).fetchone()["total"]
        return {
            "account_id": account["account_id"],
            "live_quote_enabled": account["live_quote_enabled"],
            "starting_capital": str(account["starting_capital"]),
            "available_cash": str(account["available_cash"]),
            "realized_pnl_today": str(pnl),
            "open_risk": str(open_data["open_risk"]),
            "open_positions": open_data["positions"],
            "total_orders": total_orders,
        }
