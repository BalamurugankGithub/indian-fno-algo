"""Fetch and normalize Dhan's public, official compact instrument master.

The file is public and does not require a market-data subscription. HTTPS
transport and the fixed official host establish source provenance; they are
not a cryptographic signature. Results are staged as UNVERIFIED_SOURCE only.
"""
import csv
import hashlib
import io
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DHAN_COMPACT_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
MAX_MASTER_BYTES = 64 * 1024 * 1024
TIMEOUT_SECONDS = 30

SEGMENT_MAP = {
    ("NSE", "E"): "NSE_EQ",
    ("BSE", "E"): "BSE_EQ",
    ("NSE", "D"): "NSE_FNO",
    ("BSE", "D"): "BSE_FNO",
    ("NSE", "C"): "NSE_CURRENCY",
    ("BSE", "C"): "BSE_CURRENCY",
    ("MCX", "M"): "MCX_COMM",
    ("NSE", "I"): "IDX_I",
    ("BSE", "I"): "IDX_I",
}


class DhanInstrumentMasterError(ValueError):
    """Raised when the official Dhan master cannot be safely consumed."""


def fetch_dhan_instrument_master() -> tuple[str, str, str]:
    """Download Dhan's fixed official CSV URL and return normalized CSV + URL."""
    request = Request(
        DHAN_COMPACT_MASTER_URL,
        headers={"User-Agent": "indian-fno-algo/1.0", "Accept": "text/csv"},
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            final_url = response.geturl()
            parsed = urlparse(final_url)
            if parsed.scheme != "https" or parsed.hostname != "images.dhan.co":
                raise DhanInstrumentMasterError("Dhan master redirected outside its official HTTPS host")
            headers = getattr(response, "headers", {})
            content_length = headers.get("Content-Length")
            if content_length:
                try:
                    declared_size = int(content_length)
                except ValueError:
                    declared_size = None
                if declared_size is not None and declared_size > MAX_MASTER_BYTES:
                    raise DhanInstrumentMasterError(
                        "Dhan instrument master exceeds the 64 MiB safety limit"
                    )
            # Read at most one byte beyond the cap so a missing or dishonest
            # Content-Length cannot bypass the resource limit.
            raw = response.read(MAX_MASTER_BYTES + 1)
    except DhanInstrumentMasterError:
        raise
    except Exception as exc:
        raise DhanInstrumentMasterError("Unable to download Dhan's official instrument master") from exc

    if len(raw) > MAX_MASTER_BYTES:
        raise DhanInstrumentMasterError("Dhan instrument master exceeds the 64 MiB safety limit")
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DhanInstrumentMasterError("Dhan instrument master is not UTF-8 encoded") from exc

    reader = csv.DictReader(io.StringIO(source))
    required = {
        "SEM_SMST_SECURITY_ID", "SEM_EXM_EXCH_ID", "SEM_SEGMENT",
        "SEM_INSTRUMENT_NAME", "SEM_TRADING_SYMBOL", "SEM_LOT_UNITS",
        "SEM_TICK_SIZE", "SEM_EXPIRY_DATE", "SEM_STRIKE_PRICE", "SEM_OPTION_TYPE",
        "SM_SYMBOL_NAME",
    }
    headers = set(reader.fieldnames or [])
    missing = sorted(required - headers)
    if missing:
        raise DhanInstrumentMasterError("Dhan master is missing required columns: " + ", ".join(missing))

    output = io.StringIO(newline="")
    fields = [
        "exchange_segment", "provider_security_id", "trading_symbol",
        "underlying_symbol", "expiry_date", "strike_price", "option_type",
        "lot_size", "tick_size",
    ]
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    seen: set[tuple[str, str]] = set()
    count = 0
    for row in reader:
        exchange_segment = SEGMENT_MAP.get((
            (row.get("SEM_EXM_EXCH_ID") or "").strip().upper(),
            (row.get("SEM_SEGMENT") or "").strip().upper(),
        ))
        if not exchange_segment:
            continue
        token = (row.get("SEM_SMST_SECURITY_ID") or "").strip()
        symbol = (row.get("SEM_TRADING_SYMBOL") or "").strip().upper()
        if not token.isdigit() or not symbol:
            raise DhanInstrumentMasterError("Dhan master contains a blank symbol or non-numeric security ID")
        key = (exchange_segment, token)
        if key in seen:
            raise DhanInstrumentMasterError("Dhan master contains a duplicate segment/security ID")
        seen.add(key)

        instrument = (row.get("SEM_INSTRUMENT_NAME") or "").strip().upper()
        option_type = (row.get("SEM_OPTION_TYPE") or "").strip().upper()
        if option_type not in {"CE", "PE"}:
            option_type = ""
        expiry = (row.get("SEM_EXPIRY_DATE") or "").strip()
        expiry = expiry[:10] if expiry else ""
        strike = (row.get("SEM_STRIKE_PRICE") or "").strip()
        try:
            if strike and float(strike) <= 0:
                strike = ""
            lot = int(float((row.get("SEM_LOT_UNITS") or "").strip()))
            if lot <= 0:
                lot = ""
        except (ValueError, OverflowError):
            lot = ""
        tick = (row.get("SEM_TICK_SIZE") or "").strip()
        try:
            if tick and float(tick) <= 0:
                tick = ""
        except ValueError:
            tick = ""
        if option_type and (not expiry or not strike):
            raise DhanInstrumentMasterError("Dhan option row is missing expiry or strike")
        writer.writerow({
            "exchange_segment": exchange_segment,
            "provider_security_id": token,
            "trading_symbol": symbol,
            "underlying_symbol": (row.get("SM_SYMBOL_NAME") or "").strip().upper(),
            "expiry_date": expiry,
            "strike_price": strike,
            "option_type": option_type,
            "lot_size": lot,
            "tick_size": tick,
        })
        count += 1

    if count == 0:
        raise DhanInstrumentMasterError("Dhan master contained no supported instrument rows")
    return output.getvalue(), DHAN_COMPACT_MASTER_URL, hashlib.sha256(raw).hexdigest()
