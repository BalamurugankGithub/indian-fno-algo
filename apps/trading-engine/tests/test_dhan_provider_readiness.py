import pytest

from app.providers.dhan import DhanSettings, build_subscription_message


def test_dhan_disabled_by_default(monkeypatch):
    for key in ("DHAN_MARKET_DATA_ENABLED", "DHAN_DATA_API_SUBSCRIBED", "DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    settings = DhanSettings.from_env()
    assert settings.readiness == "DISABLED"
    assert settings.credentials_ready is False


def test_dhan_requires_subscription_before_credentials(monkeypatch):
    monkeypatch.setenv("DHAN_MARKET_DATA_ENABLED", "true")
    monkeypatch.setenv("DHAN_DATA_API_SUBSCRIBED", "false")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "secret")
    assert DhanSettings.from_env().readiness == "SUBSCRIPTION_REQUIRED"


def test_dhan_requires_credentials_after_subscription(monkeypatch):
    monkeypatch.setenv("DHAN_MARKET_DATA_ENABLED", "true")
    monkeypatch.setenv("DHAN_DATA_API_SUBSCRIBED", "true")
    monkeypatch.delenv("DHAN_CLIENT_ID", raising=False)
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    assert DhanSettings.from_env().readiness == "CREDENTIALS_REQUIRED"


def test_dhan_connection_url_is_only_available_when_ready(monkeypatch):
    settings = DhanSettings(False, False, None, None)
    with pytest.raises(RuntimeError):
        settings.websocket_url()
    ready = DhanSettings(True, True, "client-1", "token-1")
    assert "clientId=client-1" in ready.websocket_url()
    assert "token=token-1" in ready.websocket_url()


def test_dhan_subscription_message_uses_authoritative_security_id():
    assert build_subscription_message("NSE_FNO", "12345") == {
        "RequestCode": 15,
        "InstrumentCount": 1,
        "InstrumentList": [{"ExchangeSegment": "NSE_FNO", "SecurityId": "12345"}],
    }


@pytest.mark.parametrize("segment,security_id", [("INVALID", "123"), ("NSE_FNO", "NIFTY"), ("NSE_FNO", "")])
def test_dhan_subscription_message_rejects_invalid_mapping(segment, security_id):
    with pytest.raises(ValueError):
        build_subscription_message(segment, security_id)


def test_dhan_feed_auto_start_is_explicit_and_disabled_by_default(monkeypatch):
    monkeypatch.setenv("DHAN_MARKET_DATA_ENABLED", "true")
    monkeypatch.setenv("DHAN_DATA_API_SUBSCRIBED", "true")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "token")
    monkeypatch.delenv("DHAN_MARKET_FEED_AUTO_START", raising=False)
    assert DhanSettings.from_env().auto_start is False

    monkeypatch.setenv("DHAN_MARKET_FEED_AUTO_START", "true")
    assert DhanSettings.from_env().auto_start is True
