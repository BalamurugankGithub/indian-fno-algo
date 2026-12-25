"""Fetch and normalize Dhan's public, official detailed instrument master.

The detailed file includes UNDERLYING_SYMBOL for derivative contracts. The
compact file does not, so it cannot safely identify derivative underlyings.
HTTPS transport establishes source provenance, not a cryptographic signature;
imports remain unverified until operator review.
"""
import csv
import hashlib
import io
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DHAN_DETAILED_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"
# Backwards-compatible name for callers/tests that referenced the old constant.
DHAN_COMPACT_MASTER_URL = DHAN_DETAILED_MASTER_URL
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


def _first(row: dict[str, str], *names: str) -> str:
    for name in names:
        value = row.get(name)
        if value is not None and value.strip():
            return value.strip()
    return ""


def fetch_dhan_instrument_master() -> tuple[str, str, str]:
    """Download Dhan's detailed CSV and return normalized CSV, URL and digest."""
    request = Request(
        DHAN_DETAILED_MASTER_URL,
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
            raw = response.read(MAX_MASTER_BYTES + 1)
    except DhanInstrumentMasterError:
        raise
    except Exception as exc:
        raise DhanInstrumentMasterError("Unable to download Dhan's official detailed instrument master") from exc

    if len(raw) > MAX_MASTER_BYTES:
        raise DhanInstrumentMasterError("Dhan instrument master exceeds the 64 MiB safety limit")
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DhanInstrumentMasterError("Dhan instrument master is not UTF-8 encoded") from exc

    reader = csv.DictReader(io.StringIO(source))
    headers = set(reader.fieldnames or [])
    # Dhan's detailed master uses these names. Aliases are retained for
    # deterministic fixture compatibility and harmless upstream header drift.
    required_groups = {
        "security id": {"SECURITY_ID", "SEM_SMST_SECURITY_ID"},
        "exchange": {"EXCH_ID", "SEM_EXM_EXCH_ID"},
        "segment": {"SEGMENT", "SEM_SEGMENT"},
        "instrument": {"INSTRUMENT", "SEM_INSTRUMENT_NAME"},
        "symbol": {"DISPLAY_NAME", "SEM_TRADING_SYMBOL", "SYMBOL_NAME", "SM_SYMBOL_NAME"},
        "lot size": {"LOT_SIZE", "SEM_LOT_UNITS"},
        "tick size": {"TICK_SIZE", "SEM_TICK_SIZE"},
        "expiry": {"SM_EXPIRY_DATE", "SEM_EXPIRY_DATE"},
        "strike": {"STRIKE_PRICE", "SEM_STRIKE_PRICE"},
        "option type": {"OPTION_TYPE", "SEM_OPTION_TYPE"},
        "underlying symbol": {"UNDERLYING_SYMBOL", "SM_SYMBOL_NAME"},
    }
    missing = [label for label, aliases in required_groups.items() if not headers.intersection(aliases)]
    if missing:
        raise DhanInstrumentMasterError(
            "Dhan detailed master is missing required columns: " + ", ".join(missing)
        )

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
            _first(row, "EXCH_ID", "SEM_EXM_EXCH_ID").upper(),
            _first(row, "SEGMENT", "SEM_SEGMENT").upper(),
        ))
        if not exchange_segment:
            continue
        token = _first(row, "SECURITY_ID", "SEM_SMST_SECURITY_ID")
        symbol = _first(
            row, "DISPLAY_NAME", "SEM_TRADING_SYMBOL", "SYMBOL_NAME", "SM_SYMBOL_NAME"
        ).upper()
        if not token.isdigit() or not symbol:
            raise DhanInstrumentMasterError("Dhan master contains a blank symbol or non-numeric security ID")
        key = (exchange_segment, token)
        if key in seen:
            raise DhanInstrumentMasterError("Dhan master contains a duplicate segment/security ID")
        seen.add(key)

        option_type = _first(row, "OPTION_TYPE", "SEM_OPTION_TYPE").upper()
        if option_type not in {"CE", "PE"}:
            option_type = ""
        expiry = _first(row, "SM_EXPIRY_DATE", "SEM_EXPIRY_DATE")
        expiry = expiry[:10] if expiry else ""
        strike = _first(row, "STRIKE_PRICE", "SEM_STRIKE_PRICE")
        try:
            if strike and float(strike) <= 0:
                strike = ""
            lot_raw = _first(row, "LOT_SIZE", "SEM_LOT_UNITS")
            lot = int(float(lot_raw)) if lot_raw else ""
            if lot != "" and lot <= 0:
                lot = ""
        except (ValueError, OverflowError):
            lot = ""
        tick = _first(row, "TICK_SIZE", "SEM_TICK_SIZE")
        try:
            if tick and float(tick) <= 0:
                tick = ""
        except ValueError:
            tick = ""
        if option_type and (not expiry or not strike):
            raise DhanInstrumentMasterError("Dhan option row is missing expiry or strike")
        underlying = _first(row, "UNDERLYING_SYMBOL", "SM_SYMBOL_NAME").upper()
        writer.writerow({
            "exchange_segment": exchange_segment,
            "provider_security_id": token,
            "trading_symbol": symbol,
            "underlying_symbol": underlying,
            "expiry_date": expiry,
            "strike_price": strike,
            "option_type": option_type,
            "lot_size": lot,
            "tick_size": tick,
        })
        count += 1

    if count == 0:
        raise DhanInstrumentMasterError("Dhan master contained no supported instrument rows")
    return output.getvalue(), DHAN_DETAILED_MASTER_URL, hashlib.sha256(raw).hexdigest()
