from app.ingestion.csv_candles import parse_candle_csv


HEADER = "instrument_id,interval,timestamp,open,high,low,close,volume,source\n"
VALID_ROW = "NSE:NIFTY:INDEX,5m,2026-12-23T09:15:00+05:30,25000,25020,24990,25010,1000,FILE_IMPORT\n"


def test_valid_csv_parses_and_normalizes_timestamp_to_utc():
    report = parse_candle_csv(HEADER + VALID_ROW, {"NSE:NIFTY:INDEX"})

    assert report.accepted_rows == 1
    assert report.rejected_rows == 0
    assert report.candles[0].timestamp.isoformat() == "2026-12-23T03:45:00+00:00"


def test_unknown_instrument_is_rejected():
    report = parse_candle_csv(HEADER + VALID_ROW, {"NSE:BANKNIFTY:INDEX"})

    assert report.accepted_rows == 0
    assert report.rejected_rows == 1
    assert report.errors[0].code == "INVALID_ROW"


def test_invalid_ohlc_is_rejected():
    row = "NSE:NIFTY:INDEX,5m,2026-12-23T09:15:00+05:30,25000,24900,24890,25010,1000,FILE_IMPORT\n"
    report = parse_candle_csv(HEADER + row)

    assert report.rejected_rows == 1
    assert report.errors[0].code == "INVALID_CANDLE"


def test_duplicate_candle_is_rejected():
    report = parse_candle_csv(HEADER + VALID_ROW + VALID_ROW)

    assert report.accepted_rows == 1
    assert report.rejected_rows == 1
    assert report.errors[0].code == "DUPLICATE_CANDLE"


def test_timezone_naive_timestamp_is_rejected():
    row = "NSE:NIFTY:INDEX,5m,2026-12-23T09:15:00,25000,25020,24990,25010,1000,FILE_IMPORT\n"
    report = parse_candle_csv(HEADER + row)

    assert report.rejected_rows == 1
    assert "timezone offset" in report.errors[0].message


def test_out_of_order_rows_are_accepted_with_warning():
    later = "NSE:NIFTY:INDEX,5m,2026-12-23T09:20:00+05:30,25000,25020,24990,25010,1000,FILE_IMPORT\n"
    earlier = VALID_ROW
    report = parse_candle_csv(HEADER + later + earlier)

    assert report.accepted_rows == 2
    assert any(issue.code == "OUT_OF_ORDER" for issue in report.warnings)


def test_missing_and_unexpected_headers_are_reported():
    report = parse_candle_csv("instrument_id,interval\n")

    assert report.errors[0].code == "INVALID_HEADER"


def test_empty_csv_is_reported():
    report = parse_candle_csv("")

    assert report.errors[0].code == "EMPTY_FILE"

def test_file_upload_cannot_claim_broker_or_vendor_provenance():
    for source in ("BROKER", "MARKET_DATA_VENDOR"):
        row = VALID_ROW.replace("FILE_IMPORT", source)
        report = parse_candle_csv(HEADER + row)

        assert report.accepted_rows == 0
        assert report.rejected_rows == 1
        assert "must use source FILE_IMPORT or SIMULATED" in report.errors[0].message


def test_simulated_source_remains_explicitly_supported():
    row = VALID_ROW.replace("FILE_IMPORT", "SIMULATED")
    report = parse_candle_csv(HEADER + row)

    assert report.accepted_rows == 1
    assert report.candles[0].source.value == "SIMULATED"


def test_duplicate_csv_header_columns_are_rejected():
    duplicate_header = HEADER.replace("open,high", "open,open,high")
    report = parse_candle_csv(duplicate_header + VALID_ROW)

    assert report.accepted_rows == 0
    assert report.errors[0].code == "INVALID_HEADER"
    assert "duplicate column" in report.errors[0].message
