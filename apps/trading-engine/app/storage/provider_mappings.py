"""Persistence and verified resolution for broker/provider instrument identifiers.

Provider tokens are opaque. This repository can store candidate mappings, but it
cannot certify them. Only a separate trusted provider-master verification
process may set verified_at; until that process exists, saved mappings remain
ineligible for feed-event resolution.
"""
import os
from datetime import datetime
from zoneinfo import ZoneInfo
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
        is_active: bool = True,
    ) -> dict[str, Any]:
        """Store or update an unverified candidate mapping.

        Verification is deliberately not accepted as a caller-supplied
        timestamp. A future trusted instrument-master ingestion workflow must
        own the transition to verified_at != NULL. Re-saving a candidate
        always clears any previous verification so changed token data cannot
        inherit stale verification.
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
                ) VALUES (%s, %s, %s, %s, NULL, %s)
                ON CONFLICT (provider_id, instrument_id) DO UPDATE SET
                    exchange_segment = EXCLUDED.exchange_segment,
                    provider_security_id = EXCLUDED.provider_security_id,
                    verified_at = NULL,
                    is_active = EXCLUDED.is_active,
                    updated_at = NOW()
                RETURNING provider_id, instrument_id, exchange_segment,
                          provider_security_id, is_active, verified_at
                """,
                (*values, is_active),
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
                SELECT mapping.instrument_id
                FROM provider_instrument_mappings AS mapping
                JOIN instruments AS canonical
                  ON canonical.instrument_id = mapping.instrument_id
                 AND canonical.is_active = TRUE
                 AND (canonical.expiry_date IS NULL OR canonical.expiry_date >= %s)
                WHERE mapping.provider_id = %s
                  AND mapping.exchange_segment = %s
                  AND mapping.provider_security_id = %s
                  AND mapping.is_active = TRUE
                  AND mapping.verified_at IS NOT NULL
                """,
                (datetime.now(ZoneInfo('Asia/Kolkata')).date(), provider, segment, token),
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
    def list_verified_mappings(
        self, provider_id: str, instrument_ids: set[str] | None = None
    ) -> dict[tuple[int, int], str]:
        """Load the active, verified Dhan segment/security-ID snapshot.

        Dhan binary feed segment codes are mapped from the provider's named
        instrument-master segments. Non-numeric tokens and unsupported
        segments are excluded rather than guessed.
        """
        provider = self._required(provider_id, "provider_id").upper()
        if instrument_ids is not None and not instrument_ids:
            return {}
        segment_codes = {
            "IDX_I": 0, "NSE_EQ": 1, "NSE_FNO": 2,
            "NSE_CURRENCY": 3, "BSE_EQ": 4, "MCX_COMM": 5,
            "BSE_CURRENCY": 7, "BSE_FNO": 8,
        }
        with psycopg.connect(self.database_url) as connection:
            rows = connection.execute(
                """
                SELECT mapping.exchange_segment, mapping.provider_security_id,
                       mapping.instrument_id
                FROM provider_instrument_mappings AS mapping
                JOIN instruments AS canonical
                  ON canonical.instrument_id = mapping.instrument_id
                 AND canonical.is_active = TRUE
                 AND (canonical.expiry_date IS NULL OR canonical.expiry_date >= %s)
                WHERE mapping.provider_id = %s AND mapping.is_active = TRUE
                  AND mapping.verified_at IS NOT NULL
                  AND (%s::text[] IS NULL OR mapping.instrument_id = ANY(%s))
                ORDER BY mapping.exchange_segment, mapping.provider_security_id
                """,
                (
                    datetime.now(ZoneInfo('Asia/Kolkata')).date(),
                    provider,
                    list(instrument_ids) if instrument_ids is not None else None,
                    list(instrument_ids) if instrument_ids is not None else None,
                ),
            ).fetchall()
        mappings: dict[tuple[int, int], str] = {}
        for segment, security_id, instrument_id in rows:
            segment_code = segment_codes.get(segment)
            if segment_code is None or not str(security_id).isdigit():
                continue
            key = (segment_code, int(security_id))
            if key in mappings and mappings[key] != instrument_id:
                raise ValueError("Conflicting verified provider instrument mappings")
            mappings[key] = instrument_id
        return mappings

