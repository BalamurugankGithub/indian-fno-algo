from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_paper_account_endpoint_returns_service_unavailable_without_database(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("DATABASE_URL is not configured")
    monkeypatch.setattr("app.main.PaperTradingRepository", fail)
    response = client.post("/api/v1/paper/accounts", json={
        "account_id": "paper-api-test",
        "starting_capital": "100000"
    })
    assert response.status_code == 503


def test_paper_entry_endpoint_rejects_invalid_order_levels():
    response = client.post("/api/v1/paper/orders/entry", json={
        "account_id": "paper-api-test",
        "client_order_id": "entry-1",
        "contract_id": "NSE:NIFTY:TEST:CE",
        "lots": 1,
        "stop_loss_price": "120",
        "target_price": "100"
    })
    assert response.status_code == 422


def test_paper_risk_preview_rejects_invalid_long_option_levels():
    response = client.post("/api/v1/paper/orders/preview", json={
        "account_id": "paper-api-test",
        "contract_id": "NSE:NIFTY:TEST:CE",
        "lots": 1,
        "entry_price": "100",
        "stop_loss_price": "105",
        "target_price": "120"
    })
    assert response.status_code == 422


def test_paper_risk_preview_returns_service_unavailable_without_database(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("DATABASE_URL is not configured")
    monkeypatch.setattr("app.main.PaperTradingRepository", fail)
    response = client.post("/api/v1/paper/orders/preview", json={
        "account_id": "paper-api-test",
        "contract_id": "NSE:NIFTY:TEST:CE",
        "lots": 1,
        "entry_price": "100",
        "stop_loss_price": "90",
        "target_price": "120"
    })
    assert response.status_code == 503


def test_paper_risk_preview_returns_read_only_risk_result(monkeypatch):
    class FakeRepository:
        def preview_entry(self, request, enabled_underlyings):
            return {
                "allowed": True,
                "reason": None,
                "account_id": request.account_id,
                "contract_id": request.contract_id,
                "requested_lots": request.lots,
                "execution_mode": "PAPER_ONLY",
            }
    monkeypatch.setattr("app.main.PaperTradingRepository", FakeRepository)
    response = client.post("/api/v1/paper/orders/preview", json={
        "account_id": "paper-api-test",
        "contract_id": "NSE:NIFTY:TEST:CE",
        "lots": 1,
        "entry_price": "100",
        "stop_loss_price": "90",
        "target_price": "120"
    })
    assert response.status_code == 200
    assert response.json()["allowed"] is True
    assert response.json()["execution_mode"] == "PAPER_ONLY"



def test_paper_entry_requires_timestamp_and_interval_together():
    response = client.post("/api/v1/paper/orders/entry", json={
        "account_id": "paper-api-test",
        "client_order_id": "scheduled-entry-no-interval",
        "contract_id": "NSE:NIFTY:TEST:CE",
        "lots": 1,
        "stop_loss_price": "90",
        "target_price": "120",
        "execution_timestamp": "2027-01-04T09:20:00+05:30",
    })
    assert response.status_code == 422
    assert "execution_timestamp and execution_interval must be provided together" in response.text


def test_paper_entry_rejects_timezone_naive_execution_timestamp():
    response = client.post("/api/v1/paper/orders/entry", json={
        "account_id": "paper-api-test",
        "client_order_id": "scheduled-entry-naive-time",
        "contract_id": "NSE:NIFTY:TEST:CE",
        "lots": 1,
        "stop_loss_price": "90",
        "target_price": "120",
        "execution_timestamp": "2027-01-04T09:20:00",
        "execution_interval": "5m",
    })
    assert response.status_code == 422


def test_paper_entry_passes_scheduled_execution_metadata_to_repository(monkeypatch):
    class FakeRepository:
        def submit_entry(self, request, enabled_underlyings):
            assert request.execution_timestamp.isoformat() == "2027-01-04T09:20:00+05:30"
            assert request.execution_interval.value == "5m"
            return {"order_id": "paper-order-1", "status": "PENDING"}

    monkeypatch.setattr("app.main.PaperTradingRepository", FakeRepository)
    response = client.post("/api/v1/paper/orders/entry", json={
        "account_id": "paper-api-test",
        "client_order_id": "scheduled-entry-valid",
        "contract_id": "NSE:NIFTY:TEST:CE",
        "lots": 1,
        "stop_loss_price": "90",
        "target_price": "120",
        "execution_timestamp": "2027-01-04T09:20:00+05:30",
        "execution_interval": "5m",
    })
    assert response.status_code == 200
    assert response.json()["status"] == "PENDING"


def test_paper_exit_passes_scheduled_execution_metadata_to_repository(monkeypatch):
    class FakeRepository:
        def submit_exit(self, request):
            assert request.execution_timestamp.isoformat() == "2027-01-04T09:20:00+05:30"
            assert request.execution_interval.value == "5m"
            return {"order_id": "paper-exit-1", "status": "PENDING"}

    monkeypatch.setattr("app.main.PaperTradingRepository", FakeRepository)
    response = client.post("/api/v1/paper/orders/exit", json={
        "account_id": "paper-api-test",
        "client_order_id": "scheduled-exit-valid",
        "position_id": "00000000-0000-0000-0000-000000000001",
        "execution_timestamp": "2027-01-04T09:20:00+05:30",
        "execution_interval": "5m",
    })
    assert response.status_code == 200
    assert response.json()["status"] == "PENDING"


def test_paper_exit_requires_timestamp_and_interval_together():
    response = client.post("/api/v1/paper/orders/exit", json={
        "account_id": "paper-api-test",
        "client_order_id": "scheduled-exit-no-interval",
        "position_id": "00000000-0000-0000-0000-000000000001",
        "execution_timestamp": "2027-01-04T09:20:00+05:30",
    })
    assert response.status_code == 422


def test_paper_quote_execution_toggle_requires_explicit_account_setting(monkeypatch):
    class FakeRepository:
        def set_quote_execution_enabled(self, account_id, enabled):
            assert account_id == "paper-api-test"
            assert enabled is True
            return {"account_id": account_id, "live_quote_enabled": enabled}

    monkeypatch.setattr("app.main.PaperTradingRepository", FakeRepository)
    response = client.post(
        "/api/v1/paper/accounts/paper-api-test/quote-execution",
        json={"enabled": True},
    )
    assert response.status_code == 200
    assert response.json()["live_quote_enabled"] is True


def test_paper_quote_processing_passes_canonical_tick_to_repository(monkeypatch):
    class FakeRepository:
        def process_quote(self, account_id, tick, enabled_underlyings):
            assert account_id == "paper-api-test"
            assert tick.instrument_id == "NSE:NIFTY:2027-01-28:25000:CE"
            assert tick.bid_quantity == 100
            return {"execution_mode": "PAPER_ONLY", "filled_order_ids": []}

    monkeypatch.setattr("app.main.PaperTradingRepository", FakeRepository)
    response = client.post("/api/v1/paper/market-data/process-quote", json={
        "account_id": "paper-api-test",
        "tick": {
            "instrument_id": "NSE:NIFTY:2027-01-28:25000:CE",
            "timestamp": "2027-01-04T03:45:00Z",
            "received_at": "2027-01-04T04:45:00Z",
            "last_price": "100",
            "bid_price": "99.95",
            "ask_price": "100.00",
            "bid_quantity": 100,
            "ask_quantity": 100
        }
    })
    assert response.status_code == 200
    assert response.json()["execution_mode"] == "PAPER_ONLY"


def test_paper_quote_processing_rejects_missing_depth():
    response = client.post("/api/v1/paper/market-data/process-quote", json={
        "account_id": "paper-api-test",
        "tick": {
            "instrument_id": "NSE:NIFTY:2027-01-28:25000:CE",
            "timestamp": "2027-01-04T03:45:00Z",
            "received_at": "2027-01-04T03:45:00Z",
            "last_price": "100"
        }
    })
    assert response.status_code == 422


def test_paper_account_list_returns_only_repository_paper_accounts(monkeypatch):
    class FakeRepository:
        def list_accounts(self):
            return [{
                "account_id": "paper-nifty-research",
                "starting_capital": "100000.0000",
                "available_cash": "100000.0000",
                "live_quote_enabled": False,
                "created_at": "2026-12-25T10:00:00Z",
            }]

    monkeypatch.setattr("app.main.PaperTradingRepository", FakeRepository)
    response = client.get("/api/v1/paper/accounts")

    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["accounts"][0]["account_id"] == "paper-nifty-research"
    assert response.json()["accounts"][0]["live_quote_enabled"] is False


def test_paper_account_list_returns_service_unavailable_without_database(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("DATABASE_URL is not configured")

    monkeypatch.setattr("app.main.PaperTradingRepository", fail)
    response = client.get("/api/v1/paper/accounts")

    assert response.status_code == 503
