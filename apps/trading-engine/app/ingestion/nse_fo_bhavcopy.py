"""Bounded parser for NSE UDiFF F&O EOD BhavCopy ZIP files.

All source columns are retained verbatim. Exchange instrument IDs are scoped
to a trading date and are never treated as permanent canonical IDs.
"""
import csv
import hashlib
import io
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

EXPECTED_COLUMNS = (
    "TradDt", "BizDt", "Sgmt", "Src", "FinInstrmTp", "FinInstrmId", "ISIN",
    "TckrSymb", "SctySrs", "XpryDt", "FininstrmActlXpryDt", "StrkPric",
    "OptnTp", "FinInstrmNm", "OpnPric", "HghPric", "LwPric", "ClsPric",
    "LastPric", "PrvsClsgPric", "UndrlygPric", "SttlmPric", "OpnIntrst",
    "ChngInOpnIntrst", "TtlTradgVol", "TtlTrfVal", "TtlNbOfTxsExctd",
    "SsnId", "NewBrdLotQty", "Rmks", "Rsvd1", "Rsvd2", "Rsvd3", "Rsvd4",
)
MAX_COMPRESSED_BYTES = 16 *  1024 * 1024
MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
PRICE_COLUMNS = (
    "OpnPric", "HghPric", "LwPric", "ClsPric", "LastPric",
    "PrvsClsgPric", "UndrlygPric", "SttlmPric", "TtlTrfVal",
)

class BhavCopyError(ValueError):
    pass

def _parse_date(value: str) -> date:
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise BhavCopyError(f"Unsupported NSE date value: {value!r}")

def parse_nse_bhavcopy_zip(payload: bytes) -> dict:
    if not payload or len(payload) > MAX_COMPRESSED_BYTES:
        raise BhavCopyError("BhavCopy ZIP is empty or exceeds the 16 MiB compressed limit")
    if not zipfile.is_zipfile(io.BytesIO(payload)):
        raise BhavCopyError("A valid ZIP archive is required")
    digest = hashlib.sha256(payload).hexdigest()
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        members = [item for item in archive.infolist() if not item.is_dir()]
        if len(members) != 1:
            raise BhavCopyError("ZIP must contain exactly one data file")
        member = members[0]
        if member.file_size > MAX_UNCOMPRESSED_BYTES:
            raise BhavCopyError("BhavCopy exceeds the 64 MiB uncompressed limit")
        if member.file_size <= 0:
            raise BhavCopyError("BhavCopy member is empty")
        if member.compress_size and member.file_size / member.compress_size > 200:
            raise BhavCopyError("ZIP compression ratio exceeds the safety limit")
        raw_bytes = archive.read(member)
    if len(raw_bytes) > MAX_UNCOMPRESSED_BYTES:
        raise BhavCopyError("BhavCopy exceeds the 64 MiB uncompressed limit")
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BhavCopyError("BhavCopy CSV must be UTF-8 encoded") from exc

    reader = csv.DictReader(io.StringIO(text, newline=""))
    headers = reader.fieldnames or []
    if tuple(headers) != EXPECTED_COLUMNS:
        raise BhavCopyError("BhavCopy header does not match the expected 34-column NSE UDiFF schema")
    rows, seen_ids = [], set()
    trading_date = None
    for line, row in enumerate(reader, start=2):
        if None in row or any(row.get(name) is None for name in EXPECTED_COLUMNS):
            raise BhavCopyError(f"Row {line}: column count does not match header")
        clean = {key: (value or "").strip() for key, value in row.items()}
        source_id = clean["FinInstrmId"]
        if not source_id.isdigit() or int(source_id) <= 0:
            raise BhavCopyError(f"Row {line}: FinInstrmId must be a positive integer")
        if source_id in seen_ids:
            raise BhavCopyError(f"Row {line}: duplicate FinInstrmId {source_id} for this trading date")
        seen_ids.add(source_id)
        row_date = _parse_date(clean["TradDt"])
        if trading_date is None:
            trading_date = row_date
        elif row_date != trading_date:
            raise BhavCopyError(f"Row {line}: multiple trading dates in one BhavCopy")
        for column in PRICE_COLUMNS:
            value = clean[column]
            if value:
                try:
                    parsed = Decimal(value)
                    if not parsed.is_finite():
                        raise InvalidOperation
                except (InvalidOperation, ValueError):
                    raise BhavCopyError(f"Row {line}: {column} must be a finite decimal")
        for column in ("OpnIntrst", "ChngInOpnIntrst", "TtlTradgVol", "TtlNbOfTxsExctd", "NewBrdLotQty"):
            value = clean[column]
            if value:
                try:
                    if int(value) < 0:
                        raise ValueError
                except ValueError:
                    raise BhavCopyError(f"Row {line}: {column} must be a non-negative integer")
        rows.append({"source_row_number": line, "exchange_instrument_id": int(source_id), "raw_record": clean})
    if not rows or trading_date is None:
        raise BhavCopyError("BhavCopy contains no data rows")
    return {
        "source_sha256": digest,
        "member_name": member.filename,
        "trading_date": trading_date,
        "total_rows": len(rows),
        "rows": rows,
    }
