from app.ingestion.contract_master import CONTRACT_COLUMNS, parse_contract_master_csv

HEADER = ",".join(CONTRACT_COLUMNS) + "\n"
VALID = "NSE:NIFTY:2027-01-28:25000:CE,NSE,DERIVATIVES,OPTION,NIFTY27JAN25000CE,NIFTY,2027-01-28,25000,CE,65,0.05,true\n"


def test_valid_option_contract_is_parsed():
    report = parse_contract_master_csv(HEADER + VALID)
    assert report.accepted_rows == 1
    assert report.contracts[0].option_type.value == "CE"
    assert report.contracts[0].lot_size == 65


def test_disabled_underlying_is_rejected():
    row = VALID.replace("NIFTY", "SENSEX").replace("NSE:", "BSE:").replace(",NSE,", ",BSE,")
    report = parse_contract_master_csv(HEADER + row)
    assert report.rejected_rows == 1


def test_option_missing_strike_is_rejected():
    row = VALID.replace(",25000,CE,65,", ",,CE,65,")
    report = parse_contract_master_csv(HEADER + row)
    assert report.rejected_rows == 1


def test_duplicate_contract_id_is_rejected():
    report = parse_contract_master_csv(HEADER + VALID + VALID)
    assert report.accepted_rows == 1
    assert report.rejected_rows == 1


def test_missing_lot_size_is_rejected():
    row = VALID.replace(",CE,65,0.05", ",CE,,0.05")
    report = parse_contract_master_csv(HEADER + row)
    assert report.rejected_rows == 1


def test_inactive_contract_row_is_accepted_for_deactivation():
    row = VALID.replace(",true", ",false")
    report = parse_contract_master_csv(HEADER + row)
    assert report.accepted_rows == 1
    assert report.contracts[0].is_active is False


def test_invalid_active_flag_is_rejected():
    row = VALID.replace(",true", ",maybe")
    report = parse_contract_master_csv(HEADER + row)
    assert report.rejected_rows == 1


def test_duplicate_csv_headers_are_rejected():
    report = parse_contract_master_csv(HEADER.replace("tick_size", "lot_size", 1) + VALID)
    assert report.rejected_rows == 0
    assert report.errors[0].code == "INVALID_HEADER"


def test_conflicting_contract_identity_is_rejected_even_with_different_ids():
    conflicting = VALID.replace("NSE:NIFTY:2027-01-28:25000:CE", "provider-duplicate-id")
    report = parse_contract_master_csv(HEADER + VALID + conflicting)
    assert report.accepted_rows == 1
    assert report.rejected_rows == 1
    assert "duplicate contract identity" in report.errors[0].message.lower()


def test_strike_precision_must_fit_database_scale():
    row = VALID.replace(",25000,CE,", ",25000.12345,CE,")
    report = parse_contract_master_csv(HEADER + row)
    assert report.rejected_rows == 1
    assert "strike_price supports at most 4" in report.errors[0].message


def test_tick_precision_must_fit_database_scale():
    row = VALID.replace(",65,0.05,true", ",65,0.0000001,true")
    report = parse_contract_master_csv(HEADER + row)
    assert report.rejected_rows == 1
    assert "tick_size supports at most 6" in report.errors[0].message


def test_expired_option_remains_valid_for_historical_replay():
    row = VALID.replace("2027-01-28", "2025-01-30")
    report = parse_contract_master_csv(HEADER + row)
    assert report.accepted_rows == 1
    assert report.contracts[0].expiry_date.isoformat() == "2025-01-30"
