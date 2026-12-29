from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_latest_market_quotes_returns_only_configured_underlying_snapshots(monkeypatch):
    class FakeRunner:
        def status(self):
            return {
                "status": "CONNECTED",
                "market_data_status": "RECEIVING",
                "subscription_mode": "LTP",
                "connection_count": 1,
                "reconnect_count": 0,
                "accepted_ticks": 27,
                "rejected_packets": 0,
                "last_message_at": "2026-12-25T10:00:00Z",
                "last_accepted_tick_at": "2026-12-25T10:00:00Z",
                "last_error": None,
            }

        def latest_ticks(self):
            return [
                {
                    "instrument_id": "NSE:NIFTY:INDEX",
                    "timestamp": "2026-12-25T10:00:00Z",
                    "last_price": "25100.50",
                },
                {
                    "instrument_id": "NSE:UNCONFIGURED:INDEX",
                    "timestamp": "2026-12-25T10:00:00Z",
                    "last_price": "1.00",
                },
            ]

    monkeypatch.setattr(
        "app.main.get_enabled_underlyings",
        lambda: [
            SimpleNamespace(
                exchange="NSE",
                symbol="NIFTY",
                display_name="NIFTY 50",
            ),
            SimpleNamespace(
                exchange="NSE",
                symbol="BANKNIFTY",
                display_name="NIFTY BANK",
            ),
        ],
    )
    monkeypatch.setattr(app.state, "dhan_feed_runner", FakeRunner(), raising=False)

    response = client.get("/api/v1/market-data/quotes")

    assert response.status_code == 200
    body = response.json()
    assert body["feed_status"] == "CONNECTED"
    assert body["market_data_status"] == "RECEIVING"
    assert body["subscription_mode"] == "LTP"
    assert body["accepted_ticks"] == 27
    assert body["last_accepted_tick_at"] == "2026-12-25T10:00:00Z"
    assert body["live_order_execution"] == "DISABLED"
    assert [item["symbol"] for item in body["quotes"]] == ["NIFTY", "BANKNIFTY"]
    assert body["quotes"][0]["quote"]["last_price"] == "25100.50"
    assert body["quotes"][1]["quote"] is None
    assert "UNCONFIGURED" not in response.text


def test_latest_market_quotes_reports_unavailable_feed_without_runner(monkeypatch):
    monkeypatch.setattr(
        "app.main.get_enabled_underlyings",
        lambda: [
            SimpleNamespace(exchange="NSE", symbol="NIFTY", display_name="NIFTY 50"),
        ],
    )
    monkeypatch.setattr(app.state, "dhan_feed_runner", None, raising=False)

    response = client.get("/api/v1/market-data/quotes")

    assert response.status_code == 200
    body = response.json()
    assert body["feed_status"] == "NOT_CONNECTED"
    assert body["market_data_status"] == "UNKNOWN"
    assert body["quotes"][0]["quote"] is None
    assert body["live_order_execution"] == "DISABLED"
