import csv
import gzip
import io

import pytest

from app.ingestion.nse_fo_contract_master import (
    NSE_REQUIRED_COLUMNS,
    decompress_nse_contract_master,
    parse_nse_fo_contract_master,
)

# The production source has 150 columns. The remaining columns are represented
# by distinct unused headers here because their values are preserved, not mapped.
HEADERS = sorted(NSE_REQUIRED_COLUMNS) + [
    f"UnusedField{i:03d}" for i in range(150 - len(NSE_REQUIRED_COLUMNS))
]


def make_row(**overrides):
    row = {name: "" for name in HEADERS}
    row.update({
        "FinInstrmId": "35000",
        "UndrlygFinInstrmId": "26009",
        "FinInstrmNm": "OPTIDX",
        "TckrSymb": "BANKNIFTY",
        "XpryDt": "1483021800",
        "StrkPric": "6940000",
        "OptnTp": "CE",
        "PrtdToTrad": "1",
        "MinLot": "30",
        "NewBrdLotQty": "30",
        "BidIntrvl": "5",
        "DelFlg": "N",
        "StockNm": "BANKNIFTY26DEC69400CE",
    })
    row.update(overrides)
    return row


def make_csv(*rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=HEADERS)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def test_nse_contract_master_parses_index_option_and_preserves_all_fields():
    report = parse_nse_fo_contract_master(make_csv(make_row()))

    assert report.total_rows == 1
    assert report.accepted_rows == 1
    assert report.supported_rows == 1
    assert report.rejected_rows == 0
    contract = report.records[0]
    assert contract.source_instrument_id == "35000"
    assert contract.underlying_instrument_id == "26009"
    assert contract.expiry_date.isoformat() == "2026-12-29"
    assert str(contract.strike_price) == "69400"
    assert contract.option_type == "CE"
    assert contract.lot_size == 30
    assert contract.raw_record["BidIntrvl"] == "5"
    assert len(report.raw_records[0]) == 150


def test_nse_contract_master_normalizes_future_sentinels():
    row = make_row(
        FinInstrmId="35001",
        FinInstrmNm="FUTIDX",
        StrkPric="-1",
        OptnTp="XX",
        StockNm="BANKNIFTY26DECFUT",
    )
    report = parse_nse_fo_contract_master(make_csv(row))
    assert report.rejected_rows == 0
    assert report.records[0].instrument_type == "FUTURE"
    assert report.records[0].strike_price is None
    assert report.records[0].option_type is None


def test_nse_contract_master_preserves_out_of_scope_rows_as_raw_evidence():
    row = make_row(FinInstrmId="90000", FinInstrmNm="OPTSTK", TckrSymb="RELIANCE")
    report = parse_nse_fo_contract_master(make_csv(row))
    assert report.total_rows == 1
    assert report.supported_rows == 0
    assert report.unsupported_underlying_rows == 1
    assert len(report.raw_records) == 1
    assert report.records == []


def test_nse_contract_master_rejects_duplicate_source_ids():
    report = parse_nse_fo_contract_master(make_csv(make_row(), make_row()))
    assert report.rejected_rows == 1
    assert any("Duplicate FinInstrmId" in issue.message for issue in report.errors)


def test_nse_contract_master_rejects_header_with_wrong_column_count():
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=HEADERS[:-1])
    writer.writeheader()
    report = parse_nse_fo_contract_master(output.getvalue())
    assert report.errors[0].code == "INVALID_HEADER"


def test_decompress_nse_contract_master():
    source = b"FinInstrmId,TckrSymb\\n1,NIFTY\\n"
    assert decompress_nse_contract_master(gzip.compress(source)) == source


def test_decompress_nse_contract_master_rejects_invalid_gzip():
    with pytest.raises(ValueError, match="valid GZIP"):
        decompress_nse_contract_master(b"not gzip")
