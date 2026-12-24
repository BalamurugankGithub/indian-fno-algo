import csv
import io
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.contracts.market_data import Candle, CandleInterval, DataSource


REQUIRED_COLUMNS = (
    "instrument_id",
    "interval",
    "timestamp",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "source",
)


class ImportIssue(BaseModel):
    row: int | None = None
    code: str
    message: str


class CandleCsvImportReport(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    total_rows: int = 0
    accepted_rows: int = 0
    rejected_rows: int = 0
    candles: list[Candle] = Field(default_factory=list)
    errors: list[ImportIssue] = Field(default_factory=list)
    warnings: list[ImportIssue] = Field(default_factory=list)


def parse_candle_csv(
    content: str,
    allowed_instrument_ids: Iterable[str] | None = None,
) -> CandleCsvImportReport:
    """Parse and validate canonical candle CSV without writing to storage.

    Timestamps must include an explicit UTC offset. Valid timestamps are
    normalized to UTC. Duplicate candles are rejected; out-of-order rows
    are accepted with a warning because storage and backtests sort by time.
    """
    report = CandleCsvImportReport()
    allowed_ids = set(allowed_instrument_ids) if allowed_instrument_ids is not None else None

    try:
        reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
        headers = reader.fieldnames or []
        if not headers:
            report.errors.append(ImportIssue(code="EMPTY_FILE", message="CSV file is empty or has no header row"))
            return report

        if len(headers) != len(set(headers)):
            report.errors.append(ImportIssue(
                code="INVALID_HEADER",
                message="CSV header contains duplicate column names",
            ))
            return report

        missing = [column for column in REQUIRED_COLUMNS if column not in headers]
        unexpected = [column for column in headers if column not in REQUIRED_COLUMNS]
        if missing or unexpected:
            details = []
            if missing:
                details.append(f"missing columns: {', '.join(missing)}")
            if unexpected:
                details.append(f"unexpected columns: {', '.join(unexpected)}")
            report.errors.append(ImportIssue(code="INVALID_HEADER", message="; ".join(details)))
            return report

        seen: set[tuple[str, str, datetime]] = set()
        previous_by_instrument_interval: dict[tuple[str, str], datetime] = {}

        for row_number, row in enumerate(reader, start=2):
            report.total_rows += 1
            if None in row:
                report.rejected_rows += 1
                report.errors.append(ImportIssue(
                    row=row_number, code="COLUMN_COUNT_MISMATCH",
                    message="Row contains more values than the CSV header",
                ))
                continue

            try:
                instrument_id = (row.get("instrument_id") or "").strip()
                if allowed_ids is not None and instrument_id not in allowed_ids:
                    raise ValueError(f"Unknown or disabled instrument_id: {instrument_id or '(empty)'}")

                raw_timestamp = (row.get("timestamp") or "").strip()
                timestamp = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
                if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                    raise ValueError("timestamp must include a timezone offset, for example +05:30 or Z")
                timestamp = timestamp.astimezone(timezone.utc)

                source = (row.get("source") or "").strip().upper()
                if source not in {DataSource.FILE_IMPORT.value, DataSource.SIMULATED.value}:
                    raise ValueError(
                        "CSV imports must use source FILE_IMPORT or SIMULATED; "
                        "BROKER and MARKET_DATA_VENDOR provenance cannot be asserted by a file upload"
                    )

                candle = Candle(
                    instrument_id=instrument_id,
                    interval=(row.get("interval") or "").strip(),
                    timestamp=timestamp,
                    open=Decimal((row.get("open") or "").strip()),
                    high=Decimal((row.get("high") or "").strip()),
                    low=Decimal((row.get("low") or "").strip()),
                    close=Decimal((row.get("close") or "").strip()),
                    volume=int((row.get("volume") or "").strip()),
                    source=source,
                )
            except (ValueError, InvalidOperation, ValidationError) as exc:
                report.rejected_rows += 1
                if isinstance(exc, ValidationError):
                    message = "; ".join(error["msg"] for error in exc.errors())
                    code = "INVALID_CANDLE"
                else:
                    message = str(exc)
                    code = "INVALID_ROW"
                report.errors.append(ImportIssue(row=row_number, code=code, message=message))
                continue

            key = (candle.instrument_id, candle.interval.value, candle.timestamp)
            if key in seen:
                report.rejected_rows += 1
                report.errors.append(ImportIssue(
                    row=row_number, code="DUPLICATE_CANDLE",
                    message="A candle with the same instrument, interval and timestamp already exists in this file",
                ))
                continue

            series_key = (candle.instrument_id, candle.interval.value)
            previous_timestamp = previous_by_instrument_interval.get(series_key)
            if previous_timestamp is not None and candle.timestamp < previous_timestamp:
                report.warnings.append(ImportIssue(
                    row=row_number, code="OUT_OF_ORDER",
                    message="Candle timestamp is earlier than the previous row in this series; accepted and should be sorted before use",
                ))
            previous_by_instrument_interval[series_key] = candle.timestamp
            seen.add(key)
            report.candles.append(candle)
            report.accepted_rows += 1

    except csv.Error as exc:
        report.errors.append(ImportIssue(code="CSV_PARSE_ERROR", message=str(exc)))

    return report
