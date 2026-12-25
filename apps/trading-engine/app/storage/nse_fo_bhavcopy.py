"""Auditable, idempotent storage for daily NSE F&O BhavCopy rows."""
import json
import os
from typing import Any
import psycopg
from psycopg.rows import dict_row

class NseBhavCopyRepository:
    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.getenv("DATABASE_URL")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

    def save_import(self, *, source_file_name: str, imported_by: str, report: dict) -> dict[str, Any]:
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                existing = connection.execute(
                    """SELECT import_id, trading_date, total_rows
                       FROM nse_fo_bhavcopy_imports WHERE source_sha256 = %s""",
                    (report["source_sha256"],),
                ).fetchone()
                if existing:
                    return {**dict(existing), "duplicate_source": True, "inserted_rows": 0}
                trading_date = report["trading_date"]
                # A same-day master is identified from the official NSE filename date.
                # IDs from other dates are deliberately not considered equivalent.
                date_tokens = (trading_date.strftime("%d%m%Y"), trading_date.strftime("%Y%m%d"))
                master = connection.execute(
                    """SELECT import_id FROM nse_fo_contract_master_imports
                       WHERE source_file_name ILIKE %s OR source_file_name ILIKE %s
                       ORDER BY imported_at DESC LIMIT 1""",
                    (f"%{date_tokens[0]}%", f"%{date_tokens[1]}%"),
                ).fetchone()
                master_id = master["import_id"] if master else None
                imported = connection.execute(
                    """INSERT INTO nse_fo_bhavcopy_imports
                       (source_file_name, source_sha256, imported_by, trading_date,
                        total_rows, contract_master_import_id)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       RETURNING import_id, trading_date, total_rows""",
                    (source_file_name, report["source_sha256"], imported_by,
                     trading_date, report["total_rows"], master_id),
                ).fetchone()
                # Fetch same-day contract IDs once; avoid one SQL round-trip per EOD row.
                master_ids = set()
                if master_id is not None:
                    master_ids = {
                        row[0] for row in connection.execute(
                            """SELECT source_instrument_id FROM nse_fo_contract_master_rows
                               WHERE import_id = %s""",
                            (master_id,),
                        ).fetchall()
                    }
                values = []
                matched_count = 0
                for row in report["rows"]:
                    present = row["exchange_instrument_id"] in master_ids
                    matched_count += int(present)
                    values.append((
                        imported["import_id"], trading_date, row["exchange_instrument_id"],
                        row["source_row_number"], present,
                        json.dumps(row["raw_record"], sort_keys=True),
                    ))
                connection.cursor().executemany(
                    """INSERT INTO nse_fo_bhavcopy_rows
                       (import_id, trading_date, exchange_instrument_id,
                        source_row_number, same_day_master_match, raw_record)
                       VALUES (%s, %s, %s, %s, %s, %s::jsonb)""",
                    values,
                )
        return {**dict(imported), "duplicate_source": False,
                "inserted_rows": len(report["rows"]),
                "same_day_contract_master_found": master_id is not None,
                "same_day_master_matched_rows": matched_count}
