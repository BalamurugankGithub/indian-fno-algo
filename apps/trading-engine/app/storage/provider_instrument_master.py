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
                ON CONFLICT (provider_id, source_sha256)
                    WHERE provider_id = 'DHAN'
                DO NOTHING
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
            duplicate_source = imported is None
            if duplicate_source:
                imported = connection.execute(
                    """
                    SELECT import_id, provider_id, source_label, source_uri,
                           source_sha256, imported_at, imported_by, status,
                           total_rows, accepted_rows, rejected_rows
                    FROM provider_instrument_master_imports
                    WHERE provider_id = 'DHAN' AND source_sha256 = %s
                    ORDER BY imported_at DESC
                    LIMIT 1
                    """,
                    (report.source_sha256,),
                ).fetchone()
                if imported is None:
                    raise RuntimeError("Dhan master import conflict could not be resolved")
            else:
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
        result = dict(imported)
        result["duplicate_source"] = duplicate_source
        return result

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

    def verify_reconciled_rows(
        self,
        *,
        import_id: UUID,
        row_numbers: list[int],
        reviewed_by: str,
        rationale: str,
        acknowledge_unsigned_source: bool,
        enabled_underlyings: set[str],
    ) -> dict[str, Any]:
        """Atomically approve selected exact matches and retain an immutable audit trail."""
        from datetime import datetime, timedelta, timezone
        from app.ingestion.contract_reconciliation import reconcile_provider_contracts

        if not acknowledge_unsigned_source:
            raise ValueError("Explicit acknowledgement of the unsigned source is required")
        if not row_numbers or len(row_numbers) != len(set(row_numbers)):
            raise ValueError("row_numbers must be a non-empty list without duplicates")
        if any(number < 2 for number in row_numbers):
            raise ValueError("row_numbers must refer to CSV data rows (>= 2)")
        if not reviewed_by.strip() or not rationale.strip():
            raise ValueError("reviewed_by and rationale are required")

        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                imported = connection.execute(
                    """
                    SELECT import_id, provider_id, source_uri, source_sha256,
                           imported_at, status
                    FROM provider_instrument_master_imports
                    WHERE import_id = %s
                    FOR UPDATE
                    """,
                    (import_id,),
                ).fetchone()
                if imported is None:
                    raise LookupError("Provider instrument-master import not found")
                if imported["status"] != "PENDING_REVIEW":
                    raise ValueError("Only PENDING_REVIEW imports can be verified")
                if imported["imported_at"] < datetime.now(timezone.utc) - timedelta(hours=24):
                    raise ValueError("Import is older than the 24-hour review window; refresh the master")
                if imported["provider_id"] != "DHAN":
                    raise ValueError("No approved verification policy exists for this provider")
                if not (imported["source_uri"] or "").startswith("https://images.dhan.co/"):
                    raise ValueError("Dhan source URI is not on the official HTTPS host")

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
                      AND is_active = TRUE
                      AND underlying_symbol = ANY(%s)
                    ORDER BY instrument_id
                    """,
                    (sorted(enabled_underlyings),),
                ).fetchall()
                preview = reconcile_provider_contracts(
                    [dict(row) for row in provider_rows],
                    [dict(row) for row in canonical_rows],
                    enabled_underlyings,
                )
                by_number = {row["row_number"]: row for row in preview["rows"]}
                missing = sorted(set(row_numbers) - set(by_number))
                if missing:
                    raise ValueError(f"Unknown staged row numbers: {missing}")
                selected = [by_number[number] for number in row_numbers]
                unresolved = [row["row_number"] for row in selected if row["status"] != "MATCHED"]
                if unresolved:
                    raise ValueError(f"Only exact, unambiguous MATCHED rows can be approved: {unresolved}")

                approved = []
                for candidate in selected:
                    staged = next(row for row in provider_rows if row["row_number"] == candidate["row_number"])
                    old = connection.execute(
                        """
                        SELECT provider_id, instrument_id, exchange_segment,
                               provider_security_id, is_active, verified_at
                        FROM provider_instrument_mappings
                        WHERE provider_id = %s AND instrument_id = %s
                        FOR UPDATE
                        """,
                        (imported["provider_id"], candidate["candidate_instrument_id"]),
                    ).fetchone()
                    saved = connection.execute(
                        """
                        INSERT INTO provider_instrument_mappings (
                            provider_id, instrument_id, exchange_segment,
                            provider_security_id, is_active, verified_at
                        ) VALUES (%s, %s, %s, %s, TRUE, NOW())
                        ON CONFLICT (provider_id, instrument_id) DO UPDATE SET
                            exchange_segment = EXCLUDED.exchange_segment,
                            provider_security_id = EXCLUDED.provider_security_id,
                            is_active = TRUE,
                            verified_at = NOW(),
                            updated_at = NOW()
                        RETURNING provider_id, instrument_id, exchange_segment,
                                  provider_security_id, is_active, verified_at
                        """,
                        (
                            imported["provider_id"], candidate["candidate_instrument_id"],
                            staged["exchange_segment"], staged["provider_security_id"],
                        ),
                    ).fetchone()
                    action = "REVERIFIED" if old and old["verified_at"] is not None else "VERIFIED"
                    connection.execute(
                        """
                        INSERT INTO provider_instrument_mapping_audit (
                            provider_id, instrument_id, import_id, source_sha256,
                            row_number, action, reviewed_by, rationale,
                            trust_status, verification_method, old_mapping, new_mapping
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s,
                                  'OFFICIAL_HTTPS_UNSIGNED', 'OPERATOR_REVIEW',
                                  %s::jsonb, %s::jsonb)
                        """,
                        (
                            imported["provider_id"], candidate["candidate_instrument_id"],
                            import_id, imported["source_sha256"], candidate["row_number"],
                            action, reviewed_by.strip(), rationale.strip(),
                            json.dumps(dict(old), default=str) if old else None,
                            json.dumps(dict(saved), default=str),
                        ),
                    )
                    approved.append({
                        "row_number": candidate["row_number"],
                        "instrument_id": candidate["candidate_instrument_id"],
                        "provider_security_id": staged["provider_security_id"],
                        "action": action,
                    })
                connection.execute(
                    """
                    UPDATE provider_instrument_master_imports
                    SET status = 'REVIEWED'
                    WHERE import_id = %s
                    """,
                    (import_id,),
                )
        return {
            "status": "VERIFIED",
            "import_id": str(import_id),
            "provider_id": imported["provider_id"],
            "approved_rows": approved,
            "trust_status": "OFFICIAL_HTTPS_UNSIGNED",
            "verification_method": "OPERATOR_REVIEW",
            "reviewed_by": reviewed_by.strip(),
            "verification_performed": True,
        }


    @staticmethod
    def _canonical_index_aliases(enabled_underlyings: set[str]) -> dict[str, set[str]]:
        aliases = {
            "NIFTY": {"NIFTY", "NIFTY50", "NIFTY50INDEX"},
            "BANKNIFTY": {"BANKNIFTY", "NIFTYBANK", "NIFTYBANKINDEX"},
            "SENSEX": {"SENSEX", "BSESENSEX", "SENSEXINDEX", "BSESENSEXINDEX"},
        }
        return {
            f"{'NSE' if symbol in {'NIFTY', 'BANKNIFTY'} else 'BSE'}:{symbol}:INDEX":
                aliases.get(symbol, {symbol})
            for symbol in enabled_underlyings
        }

    def list_imports(self, provider_id: str = "DHAN", limit: int = 20) -> list[dict[str, Any]]:
        """List recent staged provider masters for operator review."""
        provider = str(provider_id or "").strip().upper()
        if not provider:
            raise ValueError("provider_id is required")
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            rows = connection.execute(
                """
                SELECT import_id, provider_id, source_label, source_uri,
                       source_sha256, imported_at, status, total_rows,
                       accepted_rows, rejected_rows
                FROM provider_instrument_master_imports
                WHERE provider_id = %s
                ORDER BY imported_at DESC
                LIMIT %s
                """,
                (provider, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_index_candidates(
        self, import_id: UUID, enabled_underlyings: set[str]
    ) -> dict[str, Any] | None:
        """Return only staged IDX_I rows whose names match enabled canonical indices."""
        allowed = self._canonical_index_aliases(enabled_underlyings)
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            imported = connection.execute(
                """
                SELECT import_id, provider_id, source_label, source_uri,
                       source_sha256, imported_at, status
                FROM provider_instrument_master_imports
                WHERE import_id = %s
                """,
                (import_id,),
            ).fetchone()
            if imported is None:
                return None
            rows = connection.execute(
                """
                SELECT row_number, exchange_segment, provider_security_id,
                       trading_symbol, underlying_symbol
                FROM provider_instrument_master_rows
                WHERE import_id = %s AND exchange_segment = 'IDX_I'
                ORDER BY row_number
                """,
                (import_id,),
            ).fetchall()
        candidates = []
        for row in rows:
            names = {
                "".join(ch for ch in str(value or "").upper() if ch.isalnum())
                for value in (row["trading_symbol"], row["underlying_symbol"])
            }
            matches = sorted(
                instrument_id for instrument_id, aliases in allowed.items()
                if names & aliases
            )
            if len(matches) == 1:
                candidates.append({
                    "row_number": row["row_number"],
                    "exchange_segment": row["exchange_segment"],
                    "provider_security_id": row["provider_security_id"],
                    "trading_symbol": row["trading_symbol"],
                    "underlying_symbol": row["underlying_symbol"],
                    "candidate_instrument_id": matches[0],
                })
        result = dict(imported)
        result["import_id"] = str(result["import_id"])
        result["index_candidates"] = candidates
        return result

    def verify_index_mappings(
        self,
        *,
        import_id: UUID,
        selections: list[dict[str, Any]],
        reviewed_by: str,
        rationale: str,
        acknowledge_unsigned_source: bool,
        enabled_underlyings: set[str],
    ) -> dict[str, Any]:
        """Operator-review Dhan IDX_I rows against strict canonical index aliases."""
        from datetime import datetime, timedelta, timezone

        if not acknowledge_unsigned_source:
            raise ValueError("Explicit acknowledgement of the unsigned source is required")
        if not selections or not reviewed_by.strip() or not rationale.strip():
            raise ValueError("Selections, reviewed_by and rationale are required")
        row_numbers = [int(item["row_number"]) for item in selections]
        instrument_ids = [str(item["instrument_id"]).strip() for item in selections]
        if len(row_numbers) != len(set(row_numbers)) or len(instrument_ids) != len(set(instrument_ids)):
            raise ValueError("Index mapping selections must have unique rows and canonical instruments")
        allowed = self._canonical_index_aliases(enabled_underlyings)
        if any(instrument_id not in allowed for instrument_id in instrument_ids):
            raise ValueError("Only enabled canonical index instruments can be mapped")
        approved = []
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                imported = connection.execute(
                    """
                    SELECT import_id, provider_id, source_uri, source_sha256,
                           imported_at, status
                    FROM provider_instrument_master_imports
                    WHERE import_id = %s
                    FOR UPDATE
                    """,
                    (import_id,),
                ).fetchone()
                if imported is None:
                    raise LookupError("Provider instrument-master import not found")
                if imported["provider_id"] != "DHAN":
                    raise ValueError("Index mapping verification is supported only for DHAN")
                if imported["status"] not in {"PENDING_REVIEW", "REVIEWED"}:
                    raise ValueError("Only pending or partially reviewed imports can be verified")
                if imported["imported_at"] < datetime.now(timezone.utc) - timedelta(hours=24):
                    raise ValueError("Import is older than the 24-hour review window; refresh the master")
                if not (imported["source_uri"] or "").startswith("https://images.dhan.co/"):
                    raise ValueError("Dhan source URI is not on the official HTTPS host")
                for row_number, instrument_id in zip(row_numbers, instrument_ids):
                    staged = connection.execute(
                        """
                        SELECT row_number, exchange_segment, provider_security_id,
                               trading_symbol, underlying_symbol
                        FROM provider_instrument_master_rows
                        WHERE import_id = %s AND row_number = %s
                        """,
                        (import_id, row_number),
                    ).fetchone()
                    if staged is None:
                        raise ValueError(f"Unknown staged row number: {row_number}")
                    if staged["exchange_segment"] != "IDX_I":
                        raise ValueError(f"Staged row {row_number} is not an IDX_I index instrument")
                    symbol = instrument_id.split(":")[1]
                    names = {
                        "".join(ch for ch in str(value or "").upper() if ch.isalnum())
                        for value in (staged["trading_symbol"], staged["underlying_symbol"])
                    }
                    if not (names & allowed[instrument_id]):
                        raise ValueError(
                            f"Staged row {row_number} does not identify canonical index {symbol}"
                        )
                    if not str(staged["provider_security_id"]).isdigit():
                        raise ValueError(f"Staged row {row_number} has a non-numeric Dhan security ID")
                    canonical = connection.execute(
                        """
                        SELECT exchange, segment, instrument_type, is_active
                        FROM instruments WHERE instrument_id = %s
                        FOR SHARE
                        """,
                        (instrument_id,),
                    ).fetchone()
                    expected_exchange = instrument_id.split(":")[0]
                    if canonical != {
                        "exchange": expected_exchange,
                        "segment": "EQUITY",
                        "instrument_type": "INDEX",
                        "is_active": True,
                    }:
                        raise ValueError(f"Canonical index {instrument_id} is missing or inactive")
                    old = connection.execute(
                        """
                        SELECT provider_id, instrument_id, exchange_segment,
                               provider_security_id, is_active, verified_at
                        FROM provider_instrument_mappings
                        WHERE provider_id = 'DHAN' AND instrument_id = %s
                        FOR UPDATE
                        """,
                        (instrument_id,),
                    ).fetchone()
                    saved = connection.execute(
                        """
                        INSERT INTO provider_instrument_mappings (
                            provider_id, instrument_id, exchange_segment,
                            provider_security_id, is_active, verified_at
                        ) VALUES ('DHAN', %s, 'IDX_I', %s, TRUE, NOW())
                        ON CONFLICT (provider_id, instrument_id) DO UPDATE SET
                            exchange_segment = EXCLUDED.exchange_segment,
                            provider_security_id = EXCLUDED.provider_security_id,
                            is_active = TRUE, verified_at = NOW(), updated_at = NOW()
                        RETURNING provider_id, instrument_id, exchange_segment,
                                  provider_security_id, is_active, verified_at
                        """,
                        (instrument_id, staged["provider_security_id"]),
                    ).fetchone()
                    action = "REVERIFIED" if old and old["verified_at"] is not None else "VERIFIED"
                    connection.execute(
                        """
                        INSERT INTO provider_instrument_mapping_audit (
                            provider_id, instrument_id, import_id, source_sha256,
                            row_number, action, reviewed_by, rationale,
                            trust_status, verification_method, old_mapping, new_mapping
                        ) VALUES ('DHAN', %s, %s, %s, %s, %s, %s, %s,
                                  'OFFICIAL_HTTPS_UNSIGNED', 'OPERATOR_REVIEW',
                                  %s::jsonb, %s::jsonb)
                        """,
                        (
                            instrument_id, import_id, imported["source_sha256"],
                            row_number, action, reviewed_by.strip(), rationale.strip(),
                            json.dumps(dict(old), default=str) if old else None,
                            json.dumps(dict(saved), default=str),
                        ),
                    )
                    approved.append({
                        "row_number": row_number,
                        "instrument_id": instrument_id,
                        "provider_security_id": staged["provider_security_id"],
                        "action": action,
                    })
        return {
            "status": "VERIFIED",
            "import_id": str(import_id),
            "provider_id": "DHAN",
            "approved_rows": approved,
            "trust_status": "OFFICIAL_HTTPS_UNSIGNED",
            "verification_method": "OPERATOR_REVIEW",
            "reviewed_by": reviewed_by.strip(),
            "verification_performed": True,
        }


    def revoke_mapping(
        self,
        *,
        provider_id: str,
        instrument_id: str,
        reviewed_by: str,
        rationale: str,
    ) -> dict[str, Any]:
        """Disable a verified mapping and append a linked revocation audit event."""
        if not reviewed_by.strip() or not rationale.strip():
            raise ValueError("reviewed_by and rationale are required")
        with psycopg.connect(self.database_url, row_factory=dict_row) as connection:
            with connection.transaction():
                mapping = connection.execute(
                    """
                    SELECT provider_id, instrument_id, exchange_segment,
                           provider_security_id, is_active, verified_at
                    FROM provider_instrument_mappings
                    WHERE provider_id = %s AND instrument_id = %s
                    FOR UPDATE
                    """,
                    (provider_id, instrument_id),
                ).fetchone()
                if mapping is None:
                    raise LookupError("Provider instrument mapping not found")
                if not mapping["is_active"] or mapping["verified_at"] is None:
                    raise ValueError("Only active verified mappings can be revoked")
                source = connection.execute(
                    """
                    SELECT a.import_id, a.source_sha256, a.row_number
                    FROM provider_instrument_mapping_audit a
                    WHERE a.provider_id = %s AND a.instrument_id = %s
                      AND a.action IN ('VERIFIED', 'REVERIFIED')
                    ORDER BY a.reviewed_at DESC, a.audit_id DESC
                    LIMIT 1
                    FOR SHARE
                    """,
                    (provider_id, instrument_id),
                ).fetchone()
                if source is None:
                    raise ValueError("Verified mapping has no originating review audit; manual reconciliation required")
                disabled = connection.execute(
                    """
                    UPDATE provider_instrument_mappings
                    SET is_active = FALSE, updated_at = NOW()
                    WHERE provider_id = %s AND instrument_id = %s
                    RETURNING provider_id, instrument_id, exchange_segment,
                              provider_security_id, is_active, verified_at
                    """,
                    (provider_id, instrument_id),
                ).fetchone()
                connection.execute(
                    """
                    INSERT INTO provider_instrument_mapping_audit (
                        provider_id, instrument_id, import_id, source_sha256,
                        row_number, action, reviewed_by, rationale,
                        trust_status, verification_method, old_mapping, new_mapping
                    ) VALUES (%s, %s, %s, %s, %s, 'REVOKED', %s, %s,
                              'OPERATOR_REVOKED', 'OPERATOR_REVIEW',
                              %s::jsonb, %s::jsonb)
                    """,
                    (
                        provider_id, instrument_id, source["import_id"],
                        source["source_sha256"], source["row_number"],
                        reviewed_by.strip(), rationale.strip(),
                        json.dumps(dict(mapping), default=str),
                        json.dumps(dict(disabled), default=str),
                    ),
                )
        return {
            "status": "REVOKED",
            "provider_id": provider_id,
            "instrument_id": instrument_id,
            "reviewed_by": reviewed_by.strip(),
            "mapping": dict(disabled),
        }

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
                  AND is_active = TRUE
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
