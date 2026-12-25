from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


class FakeRepository:
    def verify_index_mappings(self, **kwargs):
        assert kwargs["acknowledge_unsigned_source"] is True
        return {
            "status": "VERIFIED",
            "approved_rows": [
                {"row_number": 12, "instrument_id": "NSE:NIFTY:INDEX", "provider_security_id": "13", "action": "VERIFIED"},
                {"row_number": 13, "instrument_id": "NSE:BANKNIFTY:INDEX", "provider_security_id": "25", "action": "VERIFIED"},
            ],
            "verification_method": "OPERATOR_REVIEW",
            "trust_status": "OFFICIAL_HTTPS_UNSIGNED",
        }


class FakeRunner:
    def __init__(self):
        self.current_status = "WAITING_FOR_VERIFIED_INDEX_MAPPINGS"
        self.start_calls = 0

    def status(self):
        return {"status": self.current_status}

    def start(self):
        self.start_calls += 1
        self.current_status = "CONNECTING"
        return True


class FakeWorker:
    instances = []

    def __init__(self, runner):
        self.runner = runner
        self.started = False
        self.__class__.instances.append(self)

    def start(self):
        self.started = True


def test_verified_index_mapping_retries_feed_and_starts_candle_worker(monkeypatch):
    FakeWorker.instances.clear()
    runner = FakeRunner()
    monkeypatch.setenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "review-secret")
    monkeypatch.setenv("DHAN_PAPER_QUOTE_EXECUTION_AUTO_START", "false")
    monkeypatch.setattr("app.main.ProviderInstrumentMasterRepository", FakeRepository)
    monkeypatch.setattr("app.main.DhanCandleIngestionWorker", FakeWorker)
    monkeypatch.setattr(app.state, "dhan_feed_runner", runner, raising=False)
    monkeypatch.setattr(app.state, "dhan_candle_worker", None, raising=False)
    monkeypatch.setattr(app.state, "dhan_paper_quote_worker", None, raising=False)

    response = client.post(
        "/api/v1/provider-instrument-masters/11111111-1111-1111-1111-111111111111/verify-index-mappings",
        headers={"x-review-token": "review-secret", "x-reviewed-by": "operator"},
        json={
            "selections": [
                {"row_number": 12, "instrument_id": "NSE:NIFTY:INDEX"},
                {"row_number": 13, "instrument_id": "NSE:BANKNIFTY:INDEX"},
            ],
            "rationale": "Manually matched the official Dhan index master rows",
            "acknowledge_unsigned_source": True,
        },
    )

    assert response.status_code == 200
    assert response.json()["feed_status"] == "CONNECTING"
    assert response.json()["feed_start_requested"] is True
    assert runner.start_calls == 1
    assert FakeWorker.instances[0].started is True
    assert app.state.dhan_candle_worker is FakeWorker.instances[0]


def test_index_mapping_review_does_not_start_feed_when_auto_start_is_disabled(monkeypatch):
    monkeypatch.setenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "review-secret")
    monkeypatch.setattr("app.main.ProviderInstrumentMasterRepository", FakeRepository)
    monkeypatch.setattr(app.state, "dhan_feed_runner", None, raising=False)
    response = client.post(
        "/api/v1/provider-instrument-masters/11111111-1111-1111-1111-111111111111/verify-index-mappings",
        headers={"x-review-token": "review-secret", "x-reviewed-by": "operator"},
        json={
            "selections": [
                {"row_number": 12, "instrument_id": "NSE:NIFTY:INDEX"},
                {"row_number": 13, "instrument_id": "NSE:BANKNIFTY:INDEX"},
            ],
            "rationale": "Manually matched the official Dhan index master rows",
            "acknowledge_unsigned_source": True,
        },
    )
    assert response.status_code == 200
    assert response.json()["feed_status"] == "AUTO_START_DISABLED_OR_NOT_CONFIGURED"
