from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_provider_status_does_not_expose_credentials(monkeypatch):
    monkeypatch.setenv("DHAN_MARKET_DATA_ENABLED", "true")
    monkeypatch.setenv("DHAN_DATA_API_SUBSCRIBED", "true")
    monkeypatch.setenv("DHAN_CLIENT_ID", "private-client")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "private-token")
    response = client.get("/api/v1/providers/status")
    assert response.status_code == 200
    body = response.json()
    dhan = next(item for item in body["providers"] if item["provider_id"] == "DHAN")
    assert dhan["readiness"] == "READY_FOR_CONNECTION"
    assert dhan["credentials_ready"] is True
    assert dhan["can_connect"] is False
    assert dhan["live_connection_implemented"] is True
    assert dhan["auto_start_enabled"] is False
    assert "private-token" not in response.text
    assert "private-client" not in response.text
    assert body["live_order_execution"] == "DISABLED"


def test_provider_status_defaults_dhan_to_disabled(monkeypatch):
    for key in ("DHAN_MARKET_DATA_ENABLED", "DHAN_DATA_API_SUBSCRIBED", "DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    response = client.get("/api/v1/providers/status")
    dhan = next(item for item in response.json()["providers"] if item["provider_id"] == "DHAN")
    assert dhan["readiness"] == "DISABLED"
    assert dhan["credentials_ready"] is False
    assert dhan["can_connect"] is False



def test_provider_status_does_not_misrepresent_historical_replay_as_live():
    response = client.get("/api/v1/providers/status")
    assert response.status_code == 200
    replay = next(
        item for item in response.json()["providers"]
        if item["provider_id"] == "POSTGRES_REPLAY"
    )
    assert replay["readiness"] == "AVAILABLE"
    assert replay["provider_type"] == "HISTORICAL_REPLAY"
    assert replay["credentials_ready"] is False
    assert replay["can_connect"] is False
    assert replay["live_connection_implemented"] is False


def test_paper_quote_worker_requires_global_environment_gate(monkeypatch):
    from app.providers.dhan import DhanSettings

    class FakeRunner:
        def start(self):
            return True

        def status(self):
            return {"status": "RUNNING"}

        def stop(self):
            pass

    class FakeCandleWorker:
        def __init__(self, runner):
            pass

        def start(self):
            pass

        def status(self):
            return {"status": "RUNNING"}

        def stop(self):
            pass

    def unexpected_quote_worker(*args, **kwargs):
        raise AssertionError("paper quote worker must remain off without the global gate")

    monkeypatch.setattr(
        "app.main.DhanSettings.from_env",
        lambda: DhanSettings(True, True, "client", "token", True),
    )
    monkeypatch.setattr("app.main.DhanMarketFeedRunner", lambda settings: FakeRunner())
    monkeypatch.setattr("app.main.DhanCandleIngestionWorker", FakeCandleWorker)
    monkeypatch.setattr("app.main.DhanPaperQuoteWorker", unexpected_quote_worker)
    monkeypatch.setenv("DHAN_PAPER_QUOTE_EXECUTION_AUTO_START", "false")

    with TestClient(app) as live_client:
        response = live_client.get("/api/v1/providers/status")

    assert response.status_code == 200
    dhan = next(item for item in response.json()["providers"] if item["provider_id"] == "DHAN")
    assert dhan["feed"]["paper_quote_execution"]["status"] == "NOT_RUNNING"


def test_paper_quote_worker_starts_only_when_global_gate_is_enabled(monkeypatch):
    from app.providers.dhan import DhanSettings

    class FakeRunner:
        def start(self):
            return True

        def status(self):
            return {"status": "RUNNING"}

        def stop(self):
            pass

    class FakeCandleWorker:
        def __init__(self, runner):
            pass

        def start(self):
            pass

        def status(self):
            return {"status": "RUNNING"}

        def stop(self):
            pass

    class FakeQuoteWorker:
        started = False
        stopped = False

        def __init__(self, runner):
            pass

        def start(self):
            self.started = True

        def status(self):
            return {"status": "RUNNING" if self.started else "NOT_STARTED"}

        def stop(self):
            self.stopped = True

    quote_workers = []

    def make_quote_worker(runner):
        worker = FakeQuoteWorker(runner)
        quote_workers.append(worker)
        return worker

    monkeypatch.setattr(
        "app.main.DhanSettings.from_env",
        lambda: DhanSettings(True, True, "client", "token", True),
    )
    monkeypatch.setattr("app.main.DhanMarketFeedRunner", lambda settings: FakeRunner())
    monkeypatch.setattr("app.main.DhanCandleIngestionWorker", FakeCandleWorker)
    monkeypatch.setattr("app.main.DhanPaperQuoteWorker", make_quote_worker)
    monkeypatch.setenv("DHAN_PAPER_QUOTE_EXECUTION_AUTO_START", "true")

    with TestClient(app) as live_client:
        response = live_client.get("/api/v1/providers/status")

    assert response.status_code == 200
    assert len(quote_workers) == 1
    assert quote_workers[0].started is True
    assert quote_workers[0].stopped is True
