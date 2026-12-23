from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_position_sizing_endpoint_returns_lot_sized_result():
    response = client.post("/api/v1/risk/position-size", json={
        "contract": {
            "instrument_id": "NSE:NIFTY:TEST:25000:CE",
            "exchange": "NSE", "segment": "DERIVATIVES",
            "instrument_type": "OPTION", "trading_symbol": "SYNTHETIC_NIFTY_CE",
            "underlying_symbol": "NIFTY", "expiry_date": "2027-01-28",
            "strike_price": "25000", "option_type": "CE", "lot_size": 65,
            "tick_size": "0.05", "is_active": True
        },
        "direction": "BUY", "entry_price": "100", "stop_loss_price": "80",
        "target_price": "140", "available_capital": "1000000",
        "risk_percent": "1", "max_capital_usage_percent": "50"
    })
    assert response.status_code == 200
    assert response.json()["allowed"] is True
    assert response.json()["quantity"] % 65 == 0


def test_position_sizing_rejects_index_contract():
    response = client.post("/api/v1/risk/position-size", json={
        "contract": {
            "instrument_id": "NSE:NIFTY:INDEX", "exchange": "NSE",
            "segment": "EQUITY", "instrument_type": "INDEX",
            "trading_symbol": "NIFTY", "tick_size": "0.05"
        },
        "direction": "BUY", "entry_price": "100", "stop_loss_price": "90",
        "target_price": "120", "available_capital": "100000"
    })
    assert response.status_code == 422
