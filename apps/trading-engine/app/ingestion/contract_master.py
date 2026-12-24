import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.contracts.market_data import Exchange, Instrument, InstrumentType, MarketSegment, OptionType
from app.universe import get_enabled_underlyings

CONTRACT_COLUMNS = (
    "instrument_id", "exchange", "segment", "instrument_type",
    "trading_symbol", "underlying_symbol", "expiry_date", "strike_price",
    "option_type", "lot_size", "tick_size", "is_active",
)


class ContractImportIssue(BaseModel):
    row: int | None = None
    code: str
    message: str


class ContractMasterReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total_rows: int = 0
    accepted_rows: int = 0
    rejected_rows: int = 0
    contracts: list[Instrument] = Field(default_factory=list)
    errors: list[ContractImportIssue] = Field(default_factory=list)


def parse_contract_master_csv(content: str) -> ContractMasterReport:
    """Validate provider/exchange contract-master rows against enabled underlyings."""
    report = ContractMasterReport()
    enabled = {item.symbol: item.exchange for item in get_enabled_underlyings()}
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    headers = reader.fieldnames or []
    if not headers:
        report.errors.append(ContractImportIssue(code="EMPTY_FILE", message="CSV has no header row"))
        return report
    duplicate_headers = sorted({header for header in headers if headers.count(header) > 1})
    if duplicate_headers:
        report.errors.append(ContractImportIssue(code="INVALID_HEADER", message="duplicate columns: " + ", ".join(duplicate_headers)))
        return report
    missing = [column for column in CONTRACT_COLUMNS if column not in headers]
    unexpected = [column for column in headers if column not in CONTRACT_COLUMNS]
    if missing or unexpected:
        report.errors.append(ContractImportIssue(
            code="INVALID_HEADER",
            message="; ".join(filter(None, [
                f"missing columns: {', '.join(missing)}" if missing else "",
                f"unexpected columns: {', '.join(unexpected)}" if unexpected else "",
            ])),
        ))
        return report

    seen: set[str] = set()
    seen_identities: set[tuple] = set()
    for row_number, row in enumerate(reader, start=2):
        report.total_rows += 1
        try:
            if None in row:
                raise ValueError("Row contains more values than the CSV header")
            underlying = (row.get("underlying_symbol") or "").strip().upper()
            if underlying not in enabled:
                raise ValueError(f"Underlying {underlying or '(empty)'} is not enabled in the configured universe")
            exchange = Exchange((row.get("exchange") or "").strip().upper())
            if exchange.value != enabled[underlying]:
                raise ValueError(f"Exchange {exchange.value} does not match configured underlying exchange {enabled[underlying]}")
            expiry_raw = (row.get("expiry_date") or "").strip()
            tick_size_raw = (row.get("tick_size") or "").strip()
            if not tick_size_raw:
                raise ValueError("tick_size is required")
            option_type_raw = (row.get("option_type") or "").strip().upper()
            strike_raw = (row.get("strike_price") or "").strip()
            lot_size_raw = (row.get("lot_size") or "").strip()
            active_raw = (row.get("is_active") or "").strip().lower()
            if active_raw not in {"true", "false", "1", "0", "yes", "no"}:
                raise ValueError("is_active must be an explicit true/false value")
            contract = Instrument(
                instrument_id=(row.get("instrument_id") or "").strip(),
                exchange=exchange,
                segment=MarketSegment((row.get("segment") or "").strip().upper()),
                instrument_type=InstrumentType((row.get("instrument_type") or "").strip().upper()),
                trading_symbol=(row.get("trading_symbol") or "").strip().upper(),
                underlying_symbol=underlying,
                expiry_date=date.fromisoformat(expiry_raw) if expiry_raw else None,
                strike_price=Decimal(strike_raw) if strike_raw else None,
                option_type=OptionType(option_type_raw) if option_type_raw else None,
                lot_size=int(lot_size_raw) if lot_size_raw else None,
                tick_size=Decimal(tick_size_raw),
                is_active=active_raw in {"true", "1", "yes"},
            )
            if not contract.instrument_id or not contract.trading_symbol:
                raise ValueError("instrument_id and trading_symbol must not be blank")
            if contract.strike_price is not None and max(0, -contract.strike_price.normalize().as_tuple().exponent) > 4:
                raise ValueError("strike_price supports at most 4 decimal places")
            if max(0, -contract.tick_size.normalize().as_tuple().exponent) > 6:
                raise ValueError("tick_size supports at most 6 decimal places")
            if contract.instrument_type not in {InstrumentType.FUTURE, InstrumentType.OPTION}:
                raise ValueError("Contract master accepts only FUTURE and OPTION instruments")
            if contract.segment != MarketSegment.DERIVATIVES:
                raise ValueError("Derivative contracts must use the DERIVATIVES segment")
            if contract.lot_size is None:
                raise ValueError("Derivative contracts require lot_size")
            if contract.instrument_id in seen:
                raise ValueError(f"Duplicate instrument_id in file: {contract.instrument_id}")
            identity = (contract.exchange, contract.segment, contract.instrument_type, contract.underlying_symbol, contract.expiry_date, contract.strike_price, contract.option_type)
            if identity in seen_identities:
                raise ValueError("Conflicting duplicate contract identity (exchange, underlying, expiry, strike and option type)")
        except (ValueError, TypeError, KeyError, InvalidOperation, ValidationError) as exc:
            report.rejected_rows += 1
            if isinstance(exc, ValidationError):
                message = "; ".join(error["msg"] for error in exc.errors())
            else:
                message = str(exc)
            report.errors.append(ContractImportIssue(row=row_number, code="INVALID_CONTRACT", message=message))
            continue
        seen.add(contract.instrument_id)
        seen_identities.add(identity)
        report.contracts.append(contract)
        report.accepted_rows += 1
    return report
