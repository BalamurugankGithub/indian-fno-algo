"""Persistence and verified resolution for broker/provider instrument identifiers.

Provider tokens are opaque. Only explicitly verified, active mappings may be
used to translate provider events into canonical instrument identities.
"""
import os
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row


class ProviderInstrumentMappingRepository:
    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.getenv("DATABASE_URL")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

    @staticmethod
    def _required(value: str, field: str) -> str:
        normalized = value.strip() if isinstance(value, str) else ""
        if not normalized:
            raise ValueError(f"{field} must be a nonblank string")
        return normalized

    def save_mapping(
        self,
        provider_id: str,
        instrument_id: str,
        exchange_segment: str,
        provider_security_id: str,
        *,
        verified_at: datetime | None = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        """Insert or update one provider-to-canonical mapping.

        Passing verified_at is an explicit assertion by the caller that the
        token was checked against an authoritative provider instrument master.
        Unverified mappings are stored but cannot resolve incoming feed events.
        """
        values = (
            self._required(provider_id, "provider_id").upper(),
            self._required(instrument_id, "instrument_id"),
            self._required(exchange_segment, "exchange_segment").upper(),
            self._required(provider_security_id, "provider_security_id"),
        )
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            row = connection.execute(
                """
                INSERT INTO provider_instrument_mappings (
                    provider_id, instrument_id, exchange_segment,
                    provider_security_id, verified_at, is_active
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (provider_id, instrument_id) DO UPDATE SET
                    exchange_segment = EXCLUDED.exchange_segment,
                    provider_security_id = EXCLUDED.provider_security_id,
                    verified_at = EXCLUDED.verified_at,
                    is_active = EXCLUDED.is_active,
                    updated_at = NOW()
                RETURNING provider_id, instrument_id, exchange_segment,
                          provider_security_id, is_active, verified_at
                """,
                (*values, verified_at, is_active),
            ).fetchone()
        return dict(row)

    def resolve_instrument_id(
        self,
        provider_id: str,
        exchange_segment: str,
        provider_security_id: str,
    ) -> str | None:
        """Resolve only a unique active mapping verified against provider data."""
        provider = self._required(provider_id, "provider_id").upper()
        segment = self._required(exchange_segment, "exchange_segment").upper()
        token = self._required(provider_security_id, "provider_security_id")
        with psycopg.connect(self.database_url) as connection:
            row = connection.execute(
                """
                SELECT instrument_id
                FROM provider_instrument_mappings
                WHERE provider_id = %s
                  AND exchange_segment = %s
                  AND provider_security_id = %s
                  AND is_active = TRUE
                  AND verified_at IS NOT NULL
                """,
                (provider, segment, token),
            ).fetchone()
        return row[0] if row else None

    def list_for_instrument(self, instrument_id: str) -> list[dict[str, Any]]:
        canonical_id = self._required(instrument_id, "instrument_id")
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            rows = connection.execute(
                """
                SELECT provider_id, instrument_id, exchange_segment,
                       provider_security_id, is_active, verified_at
                FROM provider_instrument_mappings
                WHERE instrument_id = %s
                ORDER BY provider_id
                """,
                (canonical_id,),
            ).fetchall()
        return [dict(row) for row in rows]
