import json
import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
from typing import Iterable

import psycopg
from psycopg.rows import dict_row

from app.contracts.market_data import Candle, Instrument
from app.universe import UnderlyingConfig


class PostgresCandleRepository:
    """PostgreSQL persistence for canonical instruments and candles."""

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.getenv("DATABASE_URL")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

    def save_contracts(self, contracts: list[Instrument]) -> int:
        """Atomically upsert validated derivative contract metadata."""
        if not contracts:
            return 0
        india_today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                for item in contracts:
                    effective_active = item.is_active and (
                        item.expiry_date is None or item.expiry_date >= india_today
                    )
                    cursor.execute(
                        """
                        INSERT INTO instruments (
                            instrument_id, exchange, segment, instrument_type,
                            trading_symbol, underlying_symbol, expiry_date,
                            strike_price, option_type, lot_size, tick_size, is_active
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (instrument_id) DO UPDATE SET
                            exchange = EXCLUDED.exchange,
                            segment = EXCLUDED.segment,
                            instrument_type = EXCLUDED.instrument_type,
                            trading_symbol = EXCLUDED.trading_symbol,
                            underlying_symbol = EXCLUDED.underlying_symbol,
                            expiry_date = EXCLUDED.expiry_date,
                            strike_price = EXCLUDED.strike_price,
                            option_type = EXCLUDED.option_type,
                            lot_size = EXCLUDED.lot_size,
                            tick_size = EXCLUDED.tick_size,
                            is_active = EXCLUDED.is_active,
                            updated_at = NOW()
                        """,
                        (
                            item.instrument_id, item.exchange.value, item.segment.value,
                            item.instrument_type.value, item.trading_symbol,
                            item.underlying_symbol, item.expiry_date, item.strike_price,
                            item.option_type.value if item.option_type else None,
                            item.lot_size, item.tick_size, effective_active,
                        ),
                    )
        return len(contracts)

    def deactivate_expired_contracts(
        self, *, as_of_date: date, enabled_underlyings: Iterable[str],
    ) -> dict[str, object]:
        """Deactivate derivative contracts only after their expiry date.

        Canonical rows and candle history are retained. Every state transition
        is captured in the lifecycle audit table in the same transaction.
        """
        symbols = sorted({symbol.strip().upper() for symbol in enabled_underlyings if symbol.strip()})
        if not symbols:
            return {"as_of_date": as_of_date.isoformat(), "deactivated_count": 0, "instrument_ids": []}
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('contract-expiry-maintenance'))"
                )
                expired = connection.execute(
                    """
                    SELECT instrument_id, exchange, segment, instrument_type,
                           trading_symbol, underlying_symbol, expiry_date,
                           strike_price, option_type, lot_size, tick_size, is_active
                    FROM instruments
                    WHERE is_active = TRUE
                      AND segment = 'DERIVATIVES'
                      AND instrument_type IN ('FUTURE', 'OPTION')
                      AND expiry_date < %s
                      AND underlying_symbol = ANY(%s)
                    ORDER BY expiry_date, instrument_id
                    FOR UPDATE
                    """,
                    (as_of_date, symbols),
                ).fetchall()
                deactivated = []
                for row in expired:
                    before = dict(row)
                    updated = connection.execute(
                        """
                        UPDATE instruments
                        SET is_active = FALSE, updated_at = NOW()
                        WHERE instrument_id = %s AND is_active = TRUE
                        RETURNING instrument_id, is_active, updated_at
                        """,
                        (row["instrument_id"],),
                    ).fetchone()
                    if not updated:
                        continue
                    connection.execute(
                        """
                        INSERT INTO instrument_lifecycle_audit (
                            instrument_id, action, reason, as_of_date,
                            performed_by, previous_state, new_state
                        ) VALUES (%s, 'DEACTIVATED', 'CONTRACT_EXPIRED', %s,
                                  'SYSTEM_EXPIRY_MAINTENANCE', %s::jsonb, %s::jsonb)
                        """,
                        (
                            row["instrument_id"], as_of_date,
                            json.dumps(before, default=str, sort_keys=True),
                            json.dumps({**before, "is_active": False, "updated_at": updated["updated_at"]}, default=str, sort_keys=True),
                        ),
                    )
                    deactivated.append(row["instrument_id"])
        return {
            "as_of_date": as_of_date.isoformat(),
            "deactivated_count": len(deactivated),
            "instrument_ids": deactivated,
        }

    def get_registered_instrument_ids(self, enabled_underlyings: Iterable[UnderlyingConfig]) -> set[str]:
        """Return canonical IDs for enabled underlyings, including inactive historical contracts."""
        index_ids = {f"{item.exchange}:{item.symbol}:INDEX" for item in enabled_underlyings}
        symbols = {item.symbol for item in enabled_underlyings}
        with psycopg.connect(self.database_url) as connection:
            rows = connection.execute(
                """
                SELECT instrument_id FROM instruments
                WHERE segment = 'DERIVATIVES' AND underlying_symbol = ANY(%s)
                """,
                (list(symbols),),
            ).fetchall()
        return index_ids | {row[0] for row in rows}

    def ensure_index_instruments(self, enabled_underlyings: Iterable[UnderlyingConfig]) -> int:
        """Idempotently register enabled index identities for verified provider mappings.

        Index rows are canonical market-data identities, not tradable derivatives.
        Their tick_size is metadata only; live order execution never uses these rows.
        """
        items = list(enabled_underlyings)
        if not items:
            return 0
        with psycopg.connect(self.database_url) as connection:
            with connection.transaction():
                for item in items:
                    instrument_id = f"{item.exchange}:{item.symbol}:INDEX"
                    connection.execute(
                        """
                        INSERT INTO instruments (
                            instrument_id, exchange, segment, instrument_type,
                            trading_symbol, underlying_symbol, expiry_date,
                            strike_price, option_type, lot_size, tick_size, is_active
                        ) VALUES (%s, %s, 'EQUITY', 'INDEX', %s, NULL, NULL,
                                  NULL, NULL, NULL, 0.05, TRUE)
                        ON CONFLICT (instrument_id) DO NOTHING
                        """,
                        (instrument_id, item.exchange, item.symbol),
                    )
                    row = connection.execute(
                        """
                        SELECT exchange, segment, instrument_type, is_active
                        FROM instruments WHERE instrument_id = %s
                        """,
                        (instrument_id,),
                    ).fetchone()
                    if row != (item.exchange, "EQUITY", "INDEX", True):
                        raise ValueError(
                            f"Canonical index identity {instrument_id} conflicts with an existing instrument"
                        )
        return len(items)

    def get_active_instrument_ids(self, enabled_underlyings: Iterable[UnderlyingConfig]) -> set[str]:
        index_ids = {f"{item.exchange}:{item.symbol}:INDEX" for item in enabled_underlyings}
        symbols = {item.symbol for item in enabled_underlyings}
        with psycopg.connect(self.database_url) as connection:
            rows = connection.execute(
                """
                SELECT instrument_id FROM instruments
                WHERE is_active = TRUE AND segment = 'DERIVATIVES'
                  AND expiry_date >= %s
                  AND underlying_symbol = ANY(%s)
                """,
                (datetime.now(ZoneInfo("Asia/Kolkata")).date(), list(symbols)),
            ).fetchall()
        return index_ids | {row[0] for row in rows}

    def get_contract(self, instrument_id: str) -> Instrument | None:
        """Load one active derivative contract from the canonical registry."""
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            row = connection.execute(
                """
                SELECT instrument_id, exchange, segment, instrument_type,
                       trading_symbol, underlying_symbol, expiry_date,
                       strike_price, option_type, lot_size, tick_size, is_active
                FROM instruments
                WHERE instrument_id = %s AND segment = 'DERIVATIVES'
                """,
                (instrument_id,),
            ).fetchone()
        return Instrument.model_validate(row) if row else None

    def list_contracts(
        self,
        underlying: str | None = None,
        expiry: str | None = None,
        instrument_type: str | None = None,
        option_type: str | None = None,
        strike_price: Decimal | None = None,
    ) -> list[dict]:
        clauses = ["is_active = TRUE", "segment = 'DERIVATIVES'", "expiry_date >= %s"]
        params: list = [datetime.now(ZoneInfo("Asia/Kolkata")).date()]
        if underlying:
            clauses.append("underlying_symbol = %s")
            params.append(underlying)
        if expiry:
            clauses.append("expiry_date = %s::date")
            params.append(expiry)
        if instrument_type:
            clauses.append("instrument_type = %s")
            params.append(instrument_type)
        if option_type:
            clauses.append("option_type = %s")
            params.append(option_type)
        if strike_price is not None:
            clauses.append("strike_price = %s")
            params.append(strike_price)
        query = """
            SELECT instrument_id, exchange, segment, instrument_type,
                   trading_symbol, underlying_symbol, expiry_date,
                   strike_price, option_type, lot_size, tick_size, is_active
            FROM instruments WHERE """ + " AND ".join(clauses) + """
            ORDER BY underlying_symbol, expiry_date, instrument_type, strike_price, option_type
        """
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            return [dict(row) for row in connection.execute(query, params).fetchall()]

    def select_option_contract(
        self, *,
        underlying: str,
        option_type: str,
        spot_price: Decimal,
        expiry_date: date | None = None,
        moneyness: str = "ATM",
        max_distance_pct: Decimal = Decimal("5"),
    ) -> dict | None:
        """Select a deterministic nearest-expiry option from active canonical contracts."""
        if moneyness not in {"ATM", "ITM", "OTM"}:
            raise ValueError("moneyness must be ATM, ITM, or OTM")
        if option_type not in {"CE", "PE"}:
            raise ValueError("option_type must be CE or PE")
        if spot_price <= Decimal('0') or max_distance_pct <= Decimal('0'):
            raise ValueError("spot_price and max_distance_pct must be positive")

        contracts = self.list_contracts(
            underlying=underlying,
            expiry=expiry_date.isoformat() if expiry_date else None,
            instrument_type="OPTION",
            option_type=option_type,
        )
        if not contracts:
            return None

        expiries = sorted({item["expiry_date"] for item in contracts if item["expiry_date"] is not None})
        for candidate_expiry in expiries:
            same_expiry = [item for item in contracts if item["expiry_date"] == candidate_expiry]
            eligible = []
            for item in same_expiry:
                strike = Decimal(item["strike_price"])
                if moneyness == "ITM":
                    is_moneyness_match = strike < spot_price if option_type == "CE" else strike > spot_price
                elif moneyness == "OTM":
                    is_moneyness_match = strike > spot_price if option_type == "CE" else strike < spot_price
                else:
                    is_moneyness_match = True
                if not is_moneyness_match:
                    continue
                distance = abs(strike - spot_price)
                distance_pct = distance / spot_price * Decimal("100")
                if distance_pct <= max_distance_pct:
                    eligible.append((distance, strike, item, distance_pct))
            if eligible:
                distance, strike, selected, distance_pct = min(
                    eligible, key=lambda row: (row[0], row[1])
                )
                return {
                    "selection_method": f"NEAREST_EXPIRY_{moneyness}",
                    "underlying": underlying,
                    "option_type": option_type,
                    "moneyness": moneyness,
                    "spot_price": str(spot_price),
                    "expiry_date": candidate_expiry.isoformat(),
                    "strike_distance": str(distance),
                    "strike_distance_pct": str(distance_pct),
                    "max_distance_pct": str(max_distance_pct),
                    "candidate_count": len(eligible),
                    "selected_contract": selected,
                    "limitations": [
                        "Selection uses registered expiry and strike metadata only.",
                        "No option Greeks, implied volatility, bid-ask spread, or liquidity ranking is applied.",
                        "Spot price is supplied by the caller and is not a live quote.",
                    ],
                }
        return None

    def save_candles(
        self,
        candles: list[Candle],
        enabled_underlyings: Iterable[UnderlyingConfig],
    ) -> dict[str, int]:
        underlyings = list(enabled_underlyings)
        index_map = {
            f"{item.exchange}:{item.symbol}:INDEX": item
            for item in underlyings
        }
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                derivative_rows = cursor.execute(
                    """
                    SELECT instrument_id FROM instruments
                    WHERE is_active = TRUE AND segment = 'DERIVATIVES'
                      AND expiry_date >= %s
                      AND underlying_symbol = ANY(%s)
                    """,
                    (datetime.now(ZoneInfo("Asia/Kolkata")).date(),
                     [item.symbol for item in underlyings]),
                ).fetchall()
                allowed_ids = set(index_map) | {row[0] for row in derivative_rows}
                unknown = sorted({c.instrument_id for c in candles} - allowed_ids)
                if unknown:
                    raise ValueError(f"Unknown or disabled instruments: {', '.join(unknown)}")

                for instrument_id in sorted({c.instrument_id for c in candles} & set(index_map)):
                    item = index_map[instrument_id]
                    cursor.execute(
                        """
                        INSERT INTO instruments (
                            instrument_id, exchange, segment, instrument_type,
                            trading_symbol, underlying_symbol, tick_size, is_active
                        ) VALUES (%s, %s, 'EQUITY', 'INDEX', %s, %s, 0.05, TRUE)
                        ON CONFLICT (instrument_id) DO UPDATE SET
                            exchange = EXCLUDED.exchange,
                            trading_symbol = EXCLUDED.trading_symbol,
                            underlying_symbol = EXCLUDED.underlying_symbol,
                            is_active = TRUE,
                            updated_at = NOW()
                        """,
                        (instrument_id, item.exchange, item.symbol, item.symbol),
                    )

                inserted = 0
                for candle in candles:
                    cursor.execute(
                        """
                        INSERT INTO candles (
                            instrument_id, interval, candle_time,
                            open, high, low, close, volume, source
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (instrument_id, interval, candle_time) DO NOTHING
                        """,
                        (
                            candle.instrument_id, candle.interval.value,
                            candle.timestamp.astimezone(timezone.utc),
                            candle.open, candle.high, candle.low, candle.close,
                            candle.volume, candle.source.value,
                        ),
                    )
                    inserted += cursor.rowcount

        return {"inserted_rows": inserted, "skipped_existing_rows": len(candles) - inserted}

    def get_candles(
        self,
        instrument_id: str,
        interval: str,
        start: datetime,
        end: datetime,
        limit: int = 50000,
    ) -> list[Candle]:
        if start.tzinfo is None or start.utcoffset() is None:
            raise ValueError("start must include a timezone")
        if end.tzinfo is None or end.utcoffset() is None:
            raise ValueError("end must include a timezone")
        if start >= end:
            raise ValueError("start must be earlier than end")

        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            rows = connection.execute(
                """
                SELECT instrument_id, interval, candle_time AS timestamp,
                       open, high, low, close, volume, source
                FROM candles
                WHERE instrument_id = %s AND interval = %s
                  AND candle_time >= %s AND candle_time < %s
                ORDER BY candle_time ASC LIMIT %s
                """,
                (instrument_id, interval, start.astimezone(timezone.utc),
                 end.astimezone(timezone.utc), limit),
            ).fetchall()
        return [Candle.model_validate(row) for row in rows]
