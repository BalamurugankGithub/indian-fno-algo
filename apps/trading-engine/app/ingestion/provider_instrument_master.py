"""Strict parser for normalized provider instrument-master evidence.

Parsing and structural validation do not authenticate a source and never
verify or activate provider instrument mappings.
"""
import csv
import hashlib
import io
import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MASTER_COLUMNS = (
    "exchange_segment", "provider_security_id", "trading_symbol",
    "underlying_symbol", "expiry_date", "strike_price", "option_type",
    "lot_size", "tick_size",
)


class ProviderMasterIssue(BaseModel):
    row: int | None = None
    code: str
    message: str


class ProviderMasterRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exchange_segment: str
    provider_security_id: str
    trading_symbol: str
    underlying_symbol: str | None = None
    expiry_date: date | None = None
    strike_price: Decimal | None = Field(default=None, gt=0)
    option_type: str | None = None
    lot_size: int | None = Field(default=None, gt=0)
    tick_size: Decimal | None = Field(default=None, gt=0)
    raw_record: dict[str, Any]


class ProviderMasterReport(BaseModel):
    total_rows: int = 0
    accepted_rows: int = 0
    rejected_rows: int = 0
    records: list[ProviderMasterRecord] = Field(default_factory=list)
    errors: list[ProviderMasterIssue] = Field(default_factory=list)
    source_sha256: str


def parse_provider_instrument_master(content: str) -> ProviderMasterReport:
    """Parse normalized CSV while retaining raw row evidence and file digest."""
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    report = ProviderMasterReport(source_sha256=digest)
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    headers = reader.fieldnames or []
    if not headers:
        report.errors.append(ProviderMasterIssue(code="EMPTY_FILE", message="CSV has no header row"))
        return report
    duplicate = sorted({h for h in headers if headers.count(h) > 1})
    missing = [h for h in MASTER_COLUMNS if h not in headers]
    unexpected = [h for h in headers if h not in MASTER_COLUMNS]
    if duplicate or missing or unexpected:
        parts = []
        if duplicate: parts.append("duplicate columns: " + ", ".join(duplicate))
        if missing: parts.append("missing columns: " + ", ".join(missing))
        if unexpected: parts.append("unexpected columns: " + ", ".join(unexpected))
        report.errors.append(ProviderMasterIssue(code="INVALID_HEADER", message="; ".join(parts)))
        return report

    seen: set[tuple[str, str]] = set()
    for number, row in enumerate(reader, start=2):
        report.total_rows += 1
        try:
            if None in row:
                raise ValueError("Row contains more values than the CSV header")
            segment = (row["exchange_segment"] or "").strip().upper()
            token = (row["provider_security_id"] or "").strip()
            symbol = (row["trading_symbol"] or "").strip().upper()
            if not segment or not token or not symbol:
                raise ValueError("exchange_segment, provider_security_id and trading_symbol are required")
            key = (segment, token)
            if key in seen:
                raise ValueError("Duplicate provider token within instrument master")
            expiry_raw = (row["expiry_date"] or "").strip()
            strike_raw = (row["strike_price"] or "").strip()
            option_type = (row["option_type"] or "").strip().upper() or None
            lot_raw = (row["lot_size"] or "").strip()
            tick_raw = (row["tick_size"] or "").strip()
            if option_type not in {None, "CE", "PE"}:
                raise ValueError("option_type must be CE, PE or blank")
            if option_type and (not expiry_raw or not strike_raw):
                raise ValueError("Options require expiry_date and strike_price")
            if expiry_raw and not option_type and strike_raw:
                raise ValueError("strike_price requires an option_type")
            record = ProviderMasterRecord(
                exchange_segment=segment,
                provider_security_id=token,
                trading_symbol=symbol,
                underlying_symbol=(row["underlying_symbol"] or "").strip().upper() or None,
                expiry_date=date.fromisoformat(expiry_raw) if expiry_raw else None,
                strike_price=Decimal(strike_raw) if strike_raw else None,
                option_type=option_type,
                lot_size=int(lot_raw) if lot_raw else None,
                tick_size=Decimal(tick_raw) if tick_raw else None,
                raw_record={k: v for k, v in row.items() if k is not None},
            )
            seen.add(key)
            report.records.append(record)
            report.accepted_rows += 1
        except (ValueError, TypeError, InvalidOperation, ValidationError) as exc:
            report.rejected_rows += 1
            if isinstance(exc, ValidationError):
                message = "; ".join(e["msg"] for e in exc.errors())
            else:
                message = str(exc)
            report.errors.append(ProviderMasterIssue(row=number, code="INVALID_MASTER_ROW", message=message))
    return report


def canonical_record_json(record: ProviderMasterRecord) -> str:
    """Stable JSON representation for audit storage."""
    return json.dumps(record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
