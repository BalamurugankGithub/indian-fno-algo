import os
from datetime import datetime, timezone
from typing import Iterable

import psycopg
from psycopg.rows import dict_row

from app.contracts.market_data import Candle
from app.universe import UnderlyingConfig


class PostgresCandleRepository:
    """PostgreSQL persistence for canonical candles.

    Every import runs in one transaction. Existing primary-key records are
    retained and counted as skipped; imports are idempotent.
    """

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.getenv("DATABASE_URL")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

    def save_candles(
        self,
        candles: list[Candle],
        enabled_underlyings: Iterable[UnderlyingConfig],
    ) -> dict[str, int]:
        instrument_map = {
            f"{item.exchange}:{item.symbol}:INDEX": item
            for item in enabled_underlyings
        }
        unknown = sorted({c.instrument_id for c in candles} - set(instrument_map))
        if unknown:
            raise ValueError(f"Unknown or disabled instruments: {', '.join(unknown)}")

        inserted = 0
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                for instrument_id in sorted({c.instrument_id for c in candles}):
                    item = instrument_map[instrument_id]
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
                            candle.instrument_id,
                            candle.interval.value,
                            candle.timestamp.astimezone(timezone.utc),
                            candle.open,
                            candle.high,
                            candle.low,
                            candle.close,
                            candle.volume,
                            candle.source.value,
                        ),
                    )
                    inserted += cursor.rowcount

        return {
            "inserted_rows": inserted,
            "skipped_existing_rows": len(candles) - inserted,
        }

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
                WHERE instrument_id = %s
                  AND interval = %s
                  AND candle_time >= %s
                  AND candle_time < %s
                ORDER BY candle_time ASC
                LIMIT %s
                """,
                (
                    instrument_id,
                    interval,
                    start.astimezone(timezone.utc),
                    end.astimezone(timezone.utc),
                    limit,
                ),
            ).fetchall()

        return [Candle.model_validate(row) for row in rows]
