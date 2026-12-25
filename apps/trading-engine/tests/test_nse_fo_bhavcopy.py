import csv
import gzip
import io
import zipfile
import pytest
from app.ingestion.nse_fo_bhavcopy import EXPECTED_COLUMNS, BhavCopyError, parse_nse_bhavcopy_zip

def sample_row(**overrides):
    row = {name: "" for name in EXPECTED_COLUMNS}
    row.update({
        "TradDt": "2026-12-24", "BizDt": "2026-12-24", "Sgmt": "FO",
        "Src": "NSE", "FinInstrmTp": "STO", "FinInstrmId": "35000",
        "TckrSymb": "BANKNIFTY", "XpryDt": "2026-12-29",
        "StrkPric": "69400", "OptnTp": "CE", "FinInstrmNm": "BANKNIFTY",
        "OpnPric": "100.00", "HghPric": "110.00", "LwPric": "90.00",
        "ClsPric": "105.00", "LastPric": "105.00", "PrvsClsgPric": "98.00",
        "UndrlygPric": "60000.00", "SttlmPric": "105.00", "OpnIntrst": "1200",
        "ChngInOpnIntrst": "100", "TtlTradgVol": "500", "TtlTrfVal": "500000",
        "TtlNbOfTxsExctd": "250", "NewBrdLotQty": "30",
    })
    row.update(overrides)
    return row

def make_zip(*rows):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=EXPECTED_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("BhavCopy_NSE_FO_0_0_0_20261224_F_0000.csv", out.getvalue())
    return payload.getvalue()

def test_parse_bhavcopy_preserves_raw_fields_and_date_scoped_id():
    report = parse_nse_bhavcopy_zip(make_zip(sample_row()))
    assert report["trading_date"].isoformat() == "2026-12-24"
    assert report["total_rows"] == 1
    assert report["rows"][0]["exchange_instrument_id"] == 35000
    assert report["rows"][0]["raw_record"]["ClsPric"] == "105.00"
    assert len(report["rows"][0]["raw_record"]) == 34

def test_rejects_duplicate_fin_instrm_id_within_same_day():
    with pytest.raises(BhavCopyError, match="duplicate FinInstrmId"):
        parse_nse_bhavcopy_zip(make_zip(sample_row(), sample_row()))

def test_rejects_multiple_dates_in_one_archive():
    with pytest.raises(BhavCopyError, match="multiple trading dates"):
        parse_nse_bhavcopy_zip(make_zip(sample_row(), sample_row(FinInstrmId="35001", TradDt="2026-12-23")))

def test_rejects_invalid_numeric_close_price():
    with pytest.raises(BhavCopyError, match="ClsPric"):
        parse_nse_bhavcopy_zip(make_zip(sample_row(ClsPric="oops")))

def test_rejects_wrong_header():
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr("bad.csv", "a,b\n1,2\n")
    with pytest.raises(BhavCopyError, match="34-column"):
        parse_nse_bhavcopy_zip(payload.getvalue())

def test_rejects_non_zip():
    with pytest.raises(BhavCopyError, match="valid ZIP"):
        parse_nse_bhavcopy_zip(b"not a zip")
