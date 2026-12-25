"""Transactional persistence for unverified provider instrument-master imports."""
import json
import os
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.ingestion.provider_instrument_master import ProviderMasterReport


class ProviderInstrumentMasterRepository:
    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.getenv("DATABASE_URL")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

    def save_import(
        self,
        *,
        provider_id: str,
        source_label: str,
        source_uri: str | None,
        imported_by: str,
        report: ProviderMasterReport,
    ) -> dict[str, Any]:
        """Persist the complete, validated file and its rows in one transaction.

        This method intentionally creates PENDING_REVIEW evidence only. It
        never writes provider_instrument_mappings or verified_at.
        """
        if report.errors or report.rejected_rows or not report.records:
            raise ValueError("Only non-empty, fully valid provider master files can be staged")
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            imported = connection.execute(
                """
                INSERT INTO provider_instrument_master_imports (
                    provider_id, source_label, source_uri, source_sha256,
                    imported_by, status, total_rows, accepted_rows, rejected_rows
                ) VALUES (%s, %s, %s, %s, %s, 'PENDING_REVIEW', %s, %s, %s)
                RETURNING import_id, provider_id, source_label, source_uri,
                          source_sha256, imported_at, imported_by, status,
                          total_rows, accepted_rows, rejected_rows
                """,
                (
                    provider_id, source_label, source_uri, report.source_sha256,
                    imported_by, report.total_rows, report.accepted_rows,
                    report.rejected_rows,
                ),
            ).fetchone()
            for row_number, record in enumerate(report.records, start=2):
                connection.execute(
                    """
                    INSERT INTO provider_instrument_master_rows (
                        import_id, row_number, exchange_segment,
                        provider_security_id, trading_symbol, underlying_symbol,
                        expiry_date, strike_price, option_type, lot_size, tick_size,
                        raw_record
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        imported["import_id"], row_number, record.exchange_segment,
                        record.provider_security_id, record.trading_symbol,
                        record.underlying_symbol, record.expiry_date,
                        record.strike_price, record.option_type, record.lot_size,
                        record.tick_size,
                        json.dumps(record.raw_record, sort_keys=True),
                    ),
                )
        return dict(imported)

    def get_import(self, import_id: UUID) -> dict[str, Any] | None:
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            row = connection.execute(
                """
                SELECT import_id, provider_id, source_label, source_uri,
                       source_sha256, imported_at, imported_by, status,
                       total_rows, accepted_rows, rejected_rows
                FROM provider_instrument_master_imports
                WHERE import_id = %s
                """,
                (import_id,),
            ).fetchone()
        return dict(row) if row else None

    def preview_reconciliation(self, import_id: UUID, enabled_underlyings: set[str]) -> dict[str, Any] | None:
        """Compare staged derivative rows with canonical contracts without mutation."""
        from app.ingestion.contract_reconciliation import reconcile_provider_contracts

        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            imported = connection.execute(
                """
                SELECT import_id, provider_id, source_sha256, status
                FROM provider_instrument_master_imports
                WHERE import_id = %s
                """,
                (import_id,),
            ).fetchone()
            if imported is None:
                return None
            provider_rows = connection.execute(
                """
                SELECT row_number, exchange_segment, provider_security_id,
                       trading_symbol, underlying_symbol, expiry_date,
                       strike_price, option_type, lot_size, tick_size
                FROM provider_instrument_master_rows
                WHERE import_id = %s
                ORDER BY row_number
                """,
                (import_id,),
            ).fetchall()
            canonical_rows = connection.execute(
                """
                SELECT instrument_id, exchange, underlying_symbol,
                       instrument_type, expiry_date, strike_price,
                       option_type, lot_size, tick_size
                FROM instruments
                WHERE segment = 'DERIVATIVES'
                  AND underlying_symbol = ANY(%s)
                ORDER BY instrument_id
                """,
                (sorted(enabled_underlyings),),
            ).fetchall()
        result = reconcile_provider_contracts(
            [dict(row) for row in provider_rows],
            [dict(row) for row in canonical_rows],
            enabled_underlyings,
        )
        result.update({
            "import_id": str(imported["import_id"]),
            "provider_id": imported["provider_id"],
            "source_sha256": imported["source_sha256"],
            "import_status": imported["status"],
        })
        return result
