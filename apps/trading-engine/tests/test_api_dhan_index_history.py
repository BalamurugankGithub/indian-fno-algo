from datetime import datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.main import app


def test_dhan_index_history_uses_verified_idx_mapping_and_real_api_payload(monkeypatch):
    ist = ZoneInfo("Asia/Kolkata")
    today = datetime.now(ist).date()
    stamp = int(datetime.combine(today, time(9, 15), tzinfo=ist).timestamp())
    calls = []

    class FakeResponse:
        status_code = 200
        headers = {}

        def raise_for_status(self):
            return None

        def json(self):
            return {"status": "success", "data": {
                "timestamp": [stamp], "open": [25000], "high": [25020],
                "low": [24990], "close": [25010], "volume": [0],
            }}

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers, json):
            calls.append((url, headers, json))
            return FakeResponse()

    monkeypatch.setattr(
        "app.main.get_enabled_underlyings",
        lambda: [SimpleNamespace(exchange="NSE", symbol="NIFTY", display_name="NIFTY 50")],
    )
    monkeypatch.setattr(
        "app.main.DhanSettings.from_env",
        lambda: SimpleNamespace(enabled=False, data_api_subscribed=True, client_id=None, access_token="test-token", auto_start=False),
    )
    monkeypatch.setattr(
        "app.main.ProviderInstrumentMappingRepository",
        lambda: SimpleNamespace(list_for_instrument=lambda instrument_id: [{
            "provider_id": "DHAN", "exchange_segment": "IDX_I",
            "provider_security_id": "13", "is_active": True,
            "verified_at": "2026-12-25T00:00:00Z",
        }]),
    )
    monkeypatch.setattr("app.main.httpx.AsyncClient", FakeAsyncClient)

    start = datetime.combine(today - timedelta(days=2), time(0), tzinfo=ist)
    end = datetime.combine(today, time(23, 59, 59), tzinfo=ist)
    with TestClient(app) as client:
        response = client.get("/api/v1/market-data/history", params={
            "instrument_id": "NSE:NIFTY:INDEX", "interval": "1m",
            "start": start.isoformat(), "end": end.isoformat(),
        })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "DHAN_HISTORICAL_API"
    assert body["source_interval"] == "1"
    assert body["count"] == 1
    assert body["candles"][0]["close"] == "25010.0"
    assert len(calls) == 1
    assert calls[0][2]["securityId"] == "13"
    assert calls[0][2]["exchangeSegment"] == "IDX_I"
    assert calls[0][2]["instrument"] == "INDEX"
    assert calls[0][2]["interval"] == 1
    assert calls[0][1]["access-token"] == "test-token"


def test_dhan_index_history_requires_verified_mapping(monkeypatch):
    monkeypatch.setattr(
        "app.main.get_enabled_underlyings",
        lambda: [SimpleNamespace(exchange="NSE", symbol="NIFTY", display_name="NIFTY 50")],
    )
    monkeypatch.setattr(
        "app.main.DhanSettings.from_env",
        lambda: SimpleNamespace(enabled=False, data_api_subscribed=True, client_id=None, access_token="test-token", auto_start=False),
    )
    monkeypatch.setattr(
        "app.main.ProviderInstrumentMappingRepository",
        lambda: SimpleNamespace(list_for_instrument=lambda instrument_id: []),
    )
    start = "2026-12-20T00:00:00+05:30"
    end = "2026-12-21T00:00:00+05:30"
    with TestClient(app) as client:
        response = client.get("/api/v1/market-data/history", params={
            "instrument_id": "NSE:NIFTY:INDEX", "interval": "1d",
            "start": start, "end": end,
        })
    assert response.status_code == 409
    assert "operator-verified" in response.json()["detail"]



def test_dhan_daily_history_splits_long_ranges_into_ninety_day_windows(monkeypatch):
    ist = ZoneInfo("Asia/Kolkata")
    today = datetime.now(ist).date()
    stamp = int(datetime.combine(today, time(9, 15), tzinfo=ist).timestamp())
    calls = []

    class FakeResponse:
        status_code = 200
        headers = {}

        def raise_for_status(self):
            return None

        def json(self):
            return {"status": "success", "data": {
                "timestamp": [stamp], "open": [25000], "high": [25020],
                "low": [24990], "close": [25010], "volume": [0],
            }}

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers, json):
            calls.append((url, headers, json))
            return FakeResponse()

    monkeypatch.setattr(
        "app.main.get_enabled_underlyings",
        lambda: [SimpleNamespace(exchange="NSE", symbol="NIFTY", display_name="NIFTY 50")],
    )
    monkeypatch.setattr(
        "app.main.DhanSettings.from_env",
        lambda: SimpleNamespace(enabled=False, data_api_subscribed=True, client_id=None, access_token="test-token", auto_start=False),
    )
    monkeypatch.setattr(
        "app.main.ProviderInstrumentMappingRepository",
        lambda: SimpleNamespace(list_for_instrument=lambda instrument_id: [{
            "provider_id": "DHAN", "exchange_segment": "IDX_I",
            "provider_security_id": "13", "is_active": True,
            "verified_at": "2026-12-25T00:00:00Z",
        }]),
    )
    monkeypatch.setattr("app.main.httpx.AsyncClient", FakeAsyncClient)

    start = datetime.combine(today - timedelta(days=370), time(0), tzinfo=ist)
    end = datetime.combine(today + timedelta(days=1), time(0), tzinfo=ist)
    with TestClient(app) as client:
        response = client.get("/api/v1/market-data/history", params={
            "instrument_id": "NSE:NIFTY:INDEX", "interval": "1d",
            "start": start.isoformat(), "end": end.isoformat(),
        })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source_interval"] == "1d"
    assert body["request_batches"] == len(calls)
    assert len(calls) >= 5
    for _, _, payload in calls:
        first = datetime.fromisoformat(payload["fromDate"]).date()
        exclusive_end = datetime.fromisoformat(payload["toDate"]).date()
        assert 0 < (exclusive_end - first).days <= 90
    for previous, current in zip(calls, calls[1:]):
        assert previous[2]["toDate"] == current[2]["fromDate"]



def test_dhan_three_month_daily_history_keeps_valid_candles_when_trailing_weekend_is_rejected(monkeypatch):
    ist = ZoneInfo("Asia/Kolkata")
    valid_stamp = int(datetime(2026, 12, 24, 9, 15, tzinfo=ist).timestamp())
    calls = []

    class FakeResponse:
        def __init__(self, payload, status_code=200):
            self.payload = payload
            self.status_code = status_code
            self.headers = {}

        def raise_for_status(self):
            if self.status_code >= 400:
                import httpx
                request = httpx.Request("POST", "https://api.dhan.co/v2/charts/historical")
                response = httpx.Response(self.status_code, request=request, json=self.payload)
                raise httpx.HTTPStatusError("Dhan no-data response", request=request, response=response)

        def json(self):
            return self.payload

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers, json):
            calls.append(json)
            if json["fromDate"] == "2026-09-26":
                return FakeResponse({"status": "success", "data": {
                    "timestamp": [valid_stamp], "open": [25000], "high": [25020],
                    "low": [24990], "close": [25010], "volume": [0],
                }})
            return FakeResponse({"status": "failure", "remarks": {
                "error_code": "DH-907", "error_message": "No data present",
            }, "data": ""}, status_code=500)

    monkeypatch.setattr(
        "app.main.get_enabled_underlyings",
        lambda: [SimpleNamespace(exchange="NSE", symbol="NIFTY", display_name="NIFTY 50")],
    )
    monkeypatch.setattr(
        "app.main.DhanSettings.from_env",
        lambda: SimpleNamespace(enabled=False, data_api_subscribed=True, client_id=None, access_token="test-token", auto_start=False),
    )
    monkeypatch.setattr(
        "app.main.ProviderInstrumentMappingRepository",
        lambda: SimpleNamespace(list_for_instrument=lambda instrument_id: [{
            "provider_id": "DHAN", "exchange_segment": "IDX_I",
            "provider_security_id": "13", "is_active": True,
            "verified_at": "2026-12-25T00:00:00Z",
        }]),
    )
    monkeypatch.setattr("app.main.httpx.AsyncClient", FakeAsyncClient)

    with TestClient(app) as client:
        response = client.get("/api/v1/market-data/history", params={
            "instrument_id": "NSE:NIFTY:INDEX", "interval": "1d",
            "start": "2026-09-26T00:00:00+05:30",
            "end": "2026-12-26T23:59:59+05:30",
        })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 1
    assert body["candles"][0]["timestamp"] == datetime.fromtimestamp(valid_stamp, tz=ZoneInfo("UTC")).isoformat()
    assert len(calls) > 2  # rejected trailing range was split to day-level requests


def test_dhan_index_history_supports_native_25_minute_interval(monkeypatch):
    ist = ZoneInfo("Asia/Kolkata")
    today = datetime.now(ist).date()
    stamp = int(datetime.combine(today, time(9, 15), tzinfo=ist).timestamp())
    calls = []

    class FakeResponse:
        status_code = 200
        headers = {}

        def raise_for_status(self):
            return None

        def json(self):
            return {"status": "success", "data": {
                "timestamp": [stamp], "open": [25000], "high": [25020],
                "low": [24990], "close": [25010], "volume": [0],
            }}

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers, json):
            calls.append((url, headers, json))
            return FakeResponse()

    monkeypatch.setattr(
        "app.main.get_enabled_underlyings",
        lambda: [SimpleNamespace(exchange="NSE", symbol="NIFTY", display_name="NIFTY 50")],
    )
    monkeypatch.setattr(
        "app.main.DhanSettings.from_env",
        lambda: SimpleNamespace(enabled=False, data_api_subscribed=True, client_id=None, access_token="test-token", auto_start=False),
    )
    monkeypatch.setattr(
        "app.main.ProviderInstrumentMappingRepository",
        lambda: SimpleNamespace(list_for_instrument=lambda instrument_id: [{
            "provider_id": "DHAN", "exchange_segment": "IDX_I",
            "provider_security_id": "13", "is_active": True,
            "verified_at": "2026-12-25T00:00:00Z",
        }]),
    )
    monkeypatch.setattr("app.main.httpx.AsyncClient", FakeAsyncClient)

    start = datetime.combine(today - timedelta(days=2), time(0), tzinfo=ist)
    end = datetime.combine(today, time(23, 59, 59), tzinfo=ist)
    with TestClient(app) as client:
        response = client.get("/api/v1/market-data/history", params={
            "instrument_id": "NSE:NIFTY:INDEX", "interval": "25m",
            "start": start.isoformat(), "end": end.isoformat(),
        })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "DHAN_HISTORICAL_API"
    assert body["source_interval"] == "25"
    assert body["count"] == 1
    assert body["candles"][0]["close"] == "25010.0"
    assert len(calls) == 1
    assert calls[0][2]["securityId"] == "13"
    assert calls[0][2]["exchangeSegment"] == "IDX_I"
    assert calls[0][2]["instrument"] == "INDEX"
    assert calls[0][2]["interval"] == 25
    assert calls[0][1]["access-token"] == "test-token"

