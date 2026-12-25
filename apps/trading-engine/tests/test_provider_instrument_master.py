from app.ingestion.provider_instrument_master import parse_provider_instrument_master

HEADER = (
    "exchange_segment,provider_security_id,trading_symbol,underlying_symbol,"
    "expiry_date,strike_price,option_type,lot_size,tick_size\n"
)


def test_parses_provider_master_as_unverified_evidence():
    report = parse_provider_instrument_master(
        HEADER + "NSE_FNO,12345,NIFTY26JAN25000CE,NIFTY,2027-01-28,25000,CE,65,0.05\n"
    )
    assert report.total_rows == 1
    assert report.accepted_rows == 1
    assert report.rejected_rows == 0
    assert report.records[0].provider_security_id == "12345"
    assert report.records[0].raw_record["trading_symbol"] == "NIFTY26JAN25000CE"
    # Parser intentionally exposes no verification/activation decision.
    assert not hasattr(report.records[0], "verified_at")


def test_rejects_duplicate_provider_tokens():
    report = parse_provider_instrument_master(
        HEADER
        + "NSE_FNO,12345,NIFTY26JAN25000CE,NIFTY,2027-01-28,25000,CE,65,0.05\n"
        + "NSE_FNO,12345,NIFTY26JAN25100CE,NIFTY,2027-01-28,25100,CE,65,0.05\n"
    )
    assert report.accepted_rows == 1
    assert report.rejected_rows == 1
    assert report.errors[0].row == 3


def test_rejects_malformed_option_contract():
    report = parse_provider_instrument_master(
        HEADER + "NSE_FNO,12345,NIFTY26JANCE,NIFTY,,,CE,65,0.05\n"
    )
    assert report.accepted_rows == 0
    assert report.rejected_rows == 1


def test_digest_is_stable_for_identical_source_bytes():
    content = HEADER + "NSE_EQ,100,NIFTY 50,NIFTY,,,,,0.05\n"
    assert parse_provider_instrument_master(content).source_sha256 == (
        parse_provider_instrument_master(content).source_sha256
    )


def test_rejects_unexpected_or_missing_columns():
    report = parse_provider_instrument_master("exchange_segment,provider_security_id\n")
    assert report.records == []
    assert report.errors[0].code == "INVALID_HEADER"
