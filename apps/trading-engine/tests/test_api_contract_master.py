from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
HEADER = "instrument_id,exchange,segment,instrument_type,trading_symbol,underlying_symbol,expiry_date,strike_price,option_type,lot_size,tick_size,is_active\n"
VALID = "NSE:NIFTY:2027-01-28:25000:CE,NSE,DERIVATIVES,OPTION,NIFTY27JAN25000CE,NIFTY,2027-01-28,25000,CE,65,0.05,true\n"


def test_contract_master_validation_accepts_valid_option():
    response = client.post(
        "/api/v1/contracts/import/validate",
        content=HEADER + VALID,
        headers={"Content-Type": "text/csv"},
    )
    assert response.status_code == 200
    assert response.json()["accepted_rows"] == 1
    assert response.json()["contracts"][0]["option_type"] == "CE"


def test_contract_master_validation_rejects_unknown_underlying():
    response = client.post(
        "/api/v1/contracts/import/validate",
        content=HEADER + VALID.replace("NIFTY", "SENSEX").replace("NSE,", "BSE,"),
        headers={"Content-Type": "text/csv"},
    )
    assert response.status_code == 200
    assert response.json()["rejected_rows"] == 1


def test_contract_master_validation_requires_csv_content_type():
    response = client.post(
        "/api/v1/contracts/import/validate",
        content="not csv",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 415


def test_retired_nse_import_endpoints_are_not_registered():
    contract_master = client.post(
        "/api/v1/nse/fo-contract-masters/import",
        content=b"",
        headers={"Content-Type": "application/gzip"},
    )
    bhavcopy = client.post(
        "/api/v1/nse/fo-bhavcopies/import",
        content=b"",
        headers={"Content-Type": "application/zip"},
    )
    assert contract_master.status_code == 404
    assert bhavcopy.status_code == 404
