"""Parser for the official NSE F&O contract master (raw staging only).

The NSE file's BidIntrvl scaling is not treated as a verified tick size. This
module preserves every source field and deliberately does not create canonical
instruments or provider mappings.
"""
import csv
import gzip
import hashlib
import io
import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, Field

NSE_REQUIRED_COLUMNS = {
    "FinInstrmId", "UndrlygFinInstrmId", "FinInstrmNm", "TckrSymb",
    "XpryDt", "StrkPric", "OptnTp", "PrtdToTrad", "MinLot",
    "NewBrdLotQty", "BidIntrvl", "DelFlg", "StockNm",
}
NSE_EXPECTED_COLUMN_COUNT = 150
NSE_EPOCH = datetime(1980, 1, 1)
SUPPORTED_UNDERLYINGS = {"NIFTY", "BANKNIFTY"}
INSTRUMENT_TYPES = {
    "OPTIDX": "OPTION",
    "OPTSTK": "OPTION",
    "FUTIDX": "FUTURE",
    "FUTSTK": "FUTURE",
}


class NseContractIssue(BaseModel):
    row: int | None = None
    code: str
    message: str


class NseContractRecord(BaseModel):
    source_instrument_id: str
    underlying_instrument_id: str | None = None
    instrument_name: str
    trading_symbol: str
    expiry_date: date
    instrument_type: str
    strike_price: Decimal | None = None
    option_type: str | None = None
    lot_size: int
    permitted_to_trade: bool
    deleted: bool
    raw_record: dict[str, Any]


class NseContractMasterReport(BaseModel):
    source_sha256: str
    header_sha256: str
    total_rows: int = 0
    accepted_rows: int = 0
    rejected_rows: int = 0
    supported_rows: int = 0
    unsupported_underlying_rows: int = 0
    records: list[NseContractRecord] = Field(default_factory=list)
    raw_records: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[NseContractIssue] = Field(default_factory=list)


def decompress_nse_contract_master(payload: bytes) -> bytes:
    """Decompress a bounded GZIP payload; reject malformed or oversized input."""
    if len(payload) > 16 * 1024 * 1024:
        raise ValueError("Compressed NSE contract master exceeds 16 MiB")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
            content = stream.read(64 * 1024 * 1024 + 1)
    except (OSError, EOFError) as exc:
        raise ValueError("NSE contract master is not a valid GZIP file") from exc
    if len(content) > 64 * 1024 * 1024:
        raise ValueError("Decompressed NSE contract master exceeds 64 MiB")
    return content


def parse_nse_fo_contract_master(content: str) -> NseContractMasterReport:
    """Parse all 150 source columns and retain every valid raw source row.

    Normalized records are produced only for NIFTY/BANKNIFTY index derivatives;
    all other rows remain available as raw staging evidence.
    """
    encoded = content.encode("utf-8")
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff"), newline=""))
    headers = reader.fieldnames or []
    report = NseContractMasterReport(
        source_sha256=hashlib.sha256(encoded).hexdigest(),
        header_sha256=hashlib.sha256(",".join(headers).encode("utf-8")).hexdigest(),
    )
    if not headers:
        report.errors.append(NseContractIssue(code="EMPTY_FILE", message="CSV has no header"))
        return report
    duplicates = sorted({name for name in headers if headers.count(name) > 1})
    missing = sorted(NSE_REQUIRED_COLUMNS - set(headers))
    if duplicates or missing or len(headers) != NSE_EXPECTED_COLUMN_COUNT:
        report.errors.append(NseContractIssue(
            code="INVALID_HEADER",
            message="; ".join(filter(None, [
                "duplicate columns: " + ", ".join(duplicates) if duplicates else "",
                "missing required columns: " + ", ".join(missing) if missing else "",
                f"expected {NSE_EXPECTED_COLUMN_COUNT} columns, received {len(headers)}"
                if len(headers) != NSE_EXPECTED_COLUMN_COUNT else "",
            ])),
        ))
        return report

    seen_ids: set[str] = set()
    for line, row in enumerate(reader, start=2):
        report.total_rows += 1
        try:
            if None in row:
                raise ValueError("Record has more values than the header")
            raw = {key: (value or "").strip() for key, value in row.items() if key}
            source_id = raw["FinInstrmId"]
            if not source_id or not source_id.isdigit():
                raise ValueError("FinInstrmId must be a positive integer identifier")
            if source_id in seen_ids:
                raise ValueError(f"Duplicate FinInstrmId: {source_id}")
            seen_ids.add(source_id)
            report.raw_records.append(raw)

            symbol = raw["TckrSymb"].upper()
            if symbol not in SUPPORTED_UNDERLYINGS:
                report.unsupported_underlying_rows += 1
                continue

            kind = raw["FinInstrmNm"].upper()
            if kind not in {"OPTIDX", "FUTIDX"}:
                report.unsupported_underlying_rows += 1
                continue
            expiry_raw = raw["XpryDt"]
            if not expiry_raw.isdigit():
                raise ValueError("XpryDt must contain seconds from the 1980-01-01 epoch")
            expiry = (NSE_EPOCH + timedelta(seconds=int(expiry_raw))).date()
            option_raw = raw["OptnTp"].upper()
            strike_raw = raw["StrkPric"]
            if kind == "OPTIDX":
                if option_raw not in {"CE", "PE"}:
                    raise ValueError("Index options require OptnTp CE or PE")
                if not strike_raw.lstrip("-").isdigit() or int(strike_raw) <= 0:
                    raise ValueError("Index option StrkPric must be a positive scaled integer")
                strike = Decimal(strike_raw) / Decimal("100")
            else:
                if option_raw not in {"XX", ""}:
                    raise ValueError("Index futures must use XX or blank OptnTp")
                if strike_raw not in {"-1", "", "0"}:
                    raise ValueError("Index futures must use the source no-strike sentinel")
                strike = None

            min_lot = int(raw["MinLot"])
            board_lot = int(raw["NewBrdLotQty"])
            if min_lot <= 0 or board_lot <= 0:
                raise ValueError("MinLot and NewBrdLotQty must be positive")
            if min_lot != board_lot:
                raise ValueError("MinLot and NewBrdLotQty disagree; lot size needs review")

            permitted = raw["PrtdToTrad"] in {"1", "Y", "y", "TRUE", "true"}
            deleted = raw["DelFlg"].upper() in {"Y", "1", "TRUE"}
            record = NseContractRecord(
                source_instrument_id=source_id,
                underlying_instrument_id=raw["UndrlygFinInstrmId"] or None,
                instrument_name=kind,
                trading_symbol=raw["StockNm"] or raw["TckrSymb"],
                expiry_date=expiry,
                instrument_type=INSTRUMENT_TYPES[kind],
                strike_price=strike,
                option_type=option_raw if kind == "OPTIDX" else None,
                lot_size=min_lot,
                permitted_to_trade=permitted,
                deleted=deleted,
                raw_record=raw,
            )
            report.records.append(record)
            report.accepted_rows += 1
            report.supported_rows += 1
        except (ValueError, TypeError, KeyError, InvalidOperation, OverflowError) as exc:
            report.rejected_rows += 1
            report.errors.append(NseContractIssue(
                row=line, code="INVALID_NSE_CONTRACT_ROW", message=str(exc)
            ))
    return report


def nse_contract_record_json(record: NseContractRecord) -> str:
    return json.dumps(record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
