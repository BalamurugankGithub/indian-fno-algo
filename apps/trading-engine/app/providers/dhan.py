"""DhanHQ readiness and subscription-packet helpers.

This module deliberately does not open a network connection. A paid Data API
subscription, credentials, and authoritative security-id mappings are required
before a live feed can be enabled.
"""
from dataclasses import dataclass
from urllib.parse import urlencode
import os


DHAN_FEED_URL = "wss://api-feed.dhan.co"
DHAN_SEGMENTS = {
    "IDX_I", "NSE_EQ", "NSE_FNO", "NSE_CURRENCY",
    "BSE_EQ", "MCX_COMM", "BSE_CURRENCY", "BSE_FNO",
}


@dataclass(frozen=True)
class DhanSettings:
    enabled: bool
    data_api_subscribed: bool
    client_id: str | None
    access_token: str | None
    auto_start: bool = False

    @classmethod
    def from_env(cls) -> "DhanSettings":
        return cls(
            enabled=os.getenv("DHAN_MARKET_DATA_ENABLED", "false").lower() == "true",
            data_api_subscribed=os.getenv("DHAN_DATA_API_SUBSCRIBED", "false").lower() == "true",
            client_id=os.getenv("DHAN_CLIENT_ID") or None,
            access_token=os.getenv("DHAN_ACCESS_TOKEN") or None,
            auto_start=os.getenv("DHAN_MARKET_FEED_AUTO_START", "false").lower() == "true",
        )

    @property
    def readiness(self) -> str:
        if not self.enabled:
            return "DISABLED"
        if not self.data_api_subscribed:
            return "SUBSCRIPTION_REQUIRED"
        if not self.client_id or not self.access_token:
            return "CREDENTIALS_REQUIRED"
        return "READY_FOR_CONNECTION"

    @property
    def credentials_ready(self) -> bool:
        return self.readiness == "READY_FOR_CONNECTION"

    def websocket_url(self) -> str:
        if not self.credentials_ready:
            raise RuntimeError(f"Dhan market data is not ready: {self.readiness}")
        query = urlencode({
            "version": "2",
            "token": self.access_token,
            "clientId": self.client_id,
            "authType": "2",
        })
        return f"{DHAN_FEED_URL}?{query}"


def build_subscription_message(exchange_segment: str, security_id: str, request_code: int = 15) -> dict:
    """Build one documented Dhan v2 subscription message.

    Security IDs must come from the authoritative Dhan instrument master and
    be mapped to our canonical instrument ID. They must never be guessed.
    """
    if exchange_segment not in DHAN_SEGMENTS:
        raise ValueError("Unsupported Dhan exchange segment")
    if not security_id or not security_id.isdigit():
        raise ValueError("Dhan security_id must be a numeric provider identifier")
    if request_code not in {15, 17, 21}:
        raise ValueError("Dhan v2 supports request codes 15 (ticker), 17 (quote), and 21 (full)")
    return {
        "RequestCode": request_code,
        "InstrumentCount": 1,
        "InstrumentList": [{
            "ExchangeSegment": exchange_segment,
            "SecurityId": security_id,
        }],
    }
