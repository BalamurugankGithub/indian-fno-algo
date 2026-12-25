from fastapi.testclient import TestClient

from app import main


client = TestClient(main.app)


def test_option_selection_api_uses_canonical_registry(monkeypatch):
    class FakeRepository:
        def select_option_contract(
            self, *, underlying, option_type, spot_price,
            expiry_date, moneyness, max_distance_pct,
        ):
            assert underlying == "NIFTY"
            assert option_type == "CE"
            assert str(spot_price) == "22000"
            assert expiry_date is None
            assert moneyness == "ATM"
            assert str(max_distance_pct) == "5"
            return {
                "selection_method": "NEAREST_EXPIRY_ATM",
                "underlying": "NIFTY",
                "selected_contract": {
                    "instrument_id": "NSE:NIFTY:2027-01-28:22000:CE",
                    "lot_size": 65,
                },
            }

    monkeypatch.setattr(main, "PostgresCandleRepository", FakeRepository)
    response = client.post("/api/v1/contracts/select-option", json={
        "underlying": "nifty",
        "option_type": "CE",
        "spot_price": "22000",
    })

    assert response.status_code == 200
    assert response.json()["selected_contract"]["lot_size"] == 65


def test_option_selection_api_rejects_disabled_underlying():
    response = client.post("/api/v1/contracts/select-option", json={
        "underlying": "SENSEX",
        "option_type": "CE",
        "spot_price": "80000",
    })
    assert response.status_code == 404
