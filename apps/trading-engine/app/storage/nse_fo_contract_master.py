"""Transactional persistence for the raw NSE F&O contract master."""
import json
import os
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.ingestion.nse_fo_contract_master import NseContractMasterReport


class NseFoContractMasterRepository:
    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.getenv("DATABASE_URL")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

    def save_import(
        self, *, source_file_name: str, imported_by: str,
        report: NseContractMasterReport,
    ) -> dict[str, Any]:
        """Persist all raw rows and normalized supported rows atomically."""
        if report.errors or report.rejected_rows:
            raise ValueError("Only structurally valid NSE contract masters can be staged")
        if not report.raw_records:
            raise ValueError("NSE contract master contains no data rows")
        normalized = {row.source_instrument_id: row.model_dump(mode="json") for row in report.records}
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                existing = connection.execute(
                    "SELECT import_id, status, total_rows FROM nse_fo_contract_master_imports WHERE source_sha256 = %s",
                    (report.source_sha256,),
                ).fetchone()
                if existing:
                    result = dict(existing)
                    result["duplicate_source"] = True
                    return result
                imported = connection.execute(
                    """
                    INSERT INTO nse_fo_contract_master_imports (
                        source_file_name, source_sha256, header_sha256, imported_by,
                        total_rows, accepted_rows, rejected_rows, supported_rows,
                        unsupported_underlying_rows
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING import_id, status, total_rows
                    """,
                    (
                        source_file_name, report.source_sha256, report.header_sha256,
                        imported_by, report.total_rows, report.accepted_rows,
                        report.rejected_rows, report.supported_rows,
                        report.unsupported_underlying_rows,
                    ),
                ).fetchone()
                values = []
                for number, raw in enumerate(report.raw_records, start=2):
                    source_id = raw["FinInstrmId"]
                    symbol = raw.get("TckrSymb", "").upper() or None
                    normalized_record = normalized.get(source_id)
                    values.append((
                        imported["import_id"], number, int(source_id), symbol,
                        normalized_record is not None,
                        json.dumps(normalized_record, sort_keys=True) if normalized_record else None,
                        json.dumps(raw, sort_keys=True),
                    ))
                connection.cursor().executemany(
                    """
                    INSERT INTO nse_fo_contract_master_rows (
                        import_id, source_row_number, source_instrument_id,
                        underlying_symbol, is_in_initial_universe,
                        normalized_record, raw_record
                    ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                    """,
                    values,
                )
        result = dict(imported)
        result["duplicate_source"] = False
        result["staged_rows"] = len(report.raw_records)
        return result
