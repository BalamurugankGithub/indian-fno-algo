"""Fail-closed Dhan v2 WebSocket runner using verified canonical mappings."""
import asyncio
from datetime import datetime, timezone
from queue import Full, Queue, Empty
from threading import RLock, Thread
from typing import Callable
import struct

from dhanhq import DhanContext, MarketFeed

from app.providers.dhan import DhanSettings
from app.providers.dhan_tick_ingestion import DhanTickIngestionService
from app.storage.provider_mappings import ProviderInstrumentMappingRepository
from app.storage.postgres_candles import PostgresCandleRepository
from app.universe import get_live_feed_underlyings


DHAN_REQUEST_CODES = {"LTP": MarketFeed.Ticker, "QUOTE": MarketFeed.Quote, "FULL": MarketFeed.Full}


class RawDhanMarketFeed(MarketFeed):
    """Use the official SDK's connection/subscription lifecycle but retain raw packets."""

    def process_data(self, data):
        # Close the socket on Dhan's server-disconnection frame so the SDK's
        # run loop sees a closed transport and reconnects on its next cycle.
        if isinstance(data, (bytes, bytearray)) and data and data[0] == 50:
            try:
                asyncio.create_task(self.ws.close())
            except (AttributeError, RuntimeError):
                pass
        return data


class DhanMarketFeedRunner:
    """Start/stop the Dhan quote stream and emit quality-checked canonical ticks.

    No order API is imported or invoked. Connection startup requires explicit
    enablement, a confirmed Data API subscription, credentials, and at least
    one active verified canonical mapping.
    """

    MAX_SUBSCRIPTIONS = 1000
    TICK_FRESHNESS_SECONDS = 15

    def __init__(
        self,
        *,
        settings: DhanSettings | None = None,
        mapping_repository: ProviderInstrumentMappingRepository | None = None,
        instrument_repository: PostgresCandleRepository | None = None,
        feed_factory: Callable = RawDhanMarketFeed,
        context_factory: Callable = DhanContext,
        tick_service: DhanTickIngestionService | None = None,
        queue_size: int = 10000,
    ) -> None:
        self.settings = settings or DhanSettings.from_env()
        self.mapping_repository = mapping_repository or ProviderInstrumentMappingRepository()
        self.instrument_repository = instrument_repository or PostgresCandleRepository()
        self.feed_factory = feed_factory
        self.context_factory = context_factory
        self.tick_service = tick_service or DhanTickIngestionService(self.mapping_repository)
        self._ticks: Queue = Queue(maxsize=queue_size)
        self._quote_ticks: Queue = Queue(maxsize=queue_size)
        self._lock = RLock()
        self._feed = None
        self._thread: Thread | None = None
        self._status = "NOT_STARTED"
        self._last_error: str | None = None
        self._last_message_at: datetime | None = None
        self._last_accepted_tick_at: datetime | None = None
        self._accepted_ticks = 0
        self._rejected_packets = 0
        self._dropped_ticks = 0
        self._dropped_quote_ticks = 0
        self._subscribed_count = 0
        self._connection_count = 0
        self._reconnect_count = 0
        self._latest_ticks = {}
        self._base_instrument_ids: set[str] = set()
        self._base_request_codes: dict[str, int] = {}
        self._option_chain_instrument_ids: set[str] = set()

    def start(self) -> bool:
        with self._lock:
            if self._status in {"CONNECTING", "CONNECTED"}:
                return True
            if not self.settings.enabled:
                self._status = "DISABLED"
                return False
            if not self.settings.data_api_subscribed:
                self._status = "SUBSCRIPTION_REQUIRED"
                return False
            if not self.settings.credentials_ready:
                self._status = "CREDENTIALS_REQUIRED"
                return False
            if not self.settings.auto_start:
                self._status = "AUTO_START_DISABLED"
                return False

        enabled = get_live_feed_underlyings()
        active_ids = self.instrument_repository.get_active_instrument_ids(enabled)
        self.tick_service.refresh_verified_mappings(active_ids)
        base_request_codes = {
            f"{item.exchange}:{item.symbol}:INDEX": DHAN_REQUEST_CODES[getattr(item, "market_data_mode", "LTP")]
            for item in enabled
        }
        base_instrument_ids = set(base_request_codes)
        instruments = self.tick_service.subscription_instruments(
            instrument_ids=base_instrument_ids,
            request_codes=base_request_codes,
        )
        if len(instruments) != len(base_instrument_ids):
            with self._lock:
                self._status = "WAITING_FOR_VERIFIED_INDEX_MAPPINGS"
                self._subscribed_count = len(instruments)
            return False
        if len(instruments) > self.MAX_SUBSCRIPTIONS:
            with self._lock:
                self._status = "SUBSCRIPTION_LIMIT_EXCEEDED"
                self._last_error = (
                    f"Verified active instrument count {len(instruments)} exceeds "
                    f"the configured safe limit {self.MAX_SUBSCRIPTIONS}"
                )
            return False

        context = self.context_factory(self.settings.client_id, self.settings.access_token)
        feed = self.feed_factory(
            context,
            instruments,
            version="v2",
            on_connect=self._on_connect,
            on_message=self._on_message,
            on_close=self._on_close,
            on_error=self._on_error,
        )
        with self._lock:
            self._feed = feed
            self._base_instrument_ids = set(base_instrument_ids)
            self._base_request_codes = dict(base_request_codes)
            self._option_chain_instrument_ids.clear()
            self._subscribed_count = len(instruments)
            self._status = "CONNECTING"
            self._last_error = None
        thread = feed.start()
        with self._lock:
            self._thread = thread
        return True

    def _on_connect(self, _feed) -> None:
        with self._lock:
            if self._connection_count > 0:
                self._reconnect_count += 1
            self._connection_count += 1
            self._last_accepted_tick_at = None
            self._status = "CONNECTED"
            self._last_error = None

    def _on_close(self, _feed) -> None:
        with self._lock:
            if self._status != "STOPPED":
                self._status = "DISCONNECTED"

    def _on_error(self, _feed, error: Exception) -> None:
        message = str(error)
        if self.settings.access_token:
            message = message.replace(self.settings.access_token, "[REDACTED]")
        if self.settings.client_id:
            message = message.replace(self.settings.client_id, "[REDACTED]")
        with self._lock:
            self._last_error = message[:500]
            if self._status != "STOPPED":
                self._status = "ERROR"

    def _on_message(self, _feed, packet) -> None:
        with self._lock:
            self._last_message_at = datetime.now(timezone.utc)
        if not isinstance(packet, (bytes, bytearray)):
            with self._lock:
                self._rejected_packets += 1
                self._last_error = "Dhan SDK returned a non-binary market packet"
            return
        raw = bytes(packet)
        if raw and raw[0] == 50:
            error_code = struct.unpack_from("<H", raw, 8)[0] if len(raw) >= 10 else None
            labels = {
                805: "Dhan active WebSocket connection limit exceeded",
                806: "Dhan Data API subscription is required",
                807: "Dhan access token expired",
                808: "Dhan client ID is invalid",
                809: "Dhan feed authentication failed",
            }
            with self._lock:
                self._status = "DISCONNECTED"
                self._last_error = labels.get(error_code, "Dhan server disconnected the feed")
                self._rejected_packets += 1
            return
        try:
            tick = self.tick_service.ingest_packet(
                raw, observed_at=datetime.now(timezone.utc)
            )
        except (ValueError, struct.error) as exc:
            with self._lock:
                self._rejected_packets += 1
                self._last_error = str(exc)[:500]
            return
        # Cache every quality-gated tick for the read-only quote API even if
        # a downstream bounded worker queue is temporarily full.
        with self._lock:
            self._latest_ticks[tick.instrument_id] = tick
            self._last_accepted_tick_at = datetime.now(timezone.utc)
        # Keep an independent bounded stream for quote-based paper execution.
        # Candle aggregation consumes the ordinary tick queue and may ignore
        # an old last-trade timestamp while the received bid/ask is still fresh.
        if (tick.bid_price is not None and tick.ask_price is not None
                and tick.bid_quantity is not None and tick.ask_quantity is not None
                and tick.bid_quantity > 0 and tick.ask_quantity > 0):
            try:
                self._quote_ticks.put_nowait(tick)
            except Full:
                with self._lock:
                    self._dropped_quote_ticks += 1
        try:
            self._ticks.put_nowait(tick)
        except Full:
            with self._lock:
                self._dropped_ticks += 1
            return
        with self._lock:
            self._accepted_ticks += 1

    def latest_ticks(self) -> list[dict]:
        """Return the latest accepted normalized tick per canonical instrument."""
        with self._lock:
            return [tick.model_dump(mode="json") for tick in self._latest_ticks.values()]

    def set_option_chain_instruments(self, instrument_ids: set[str]) -> list[str]:
        """Replace the active option-chain subscription with verified canonical IDs."""
        requested = {value.strip() for value in instrument_ids if isinstance(value, str) and value.strip()}
        if not requested:
            raise ValueError("At least one option contract is required")
        with self._lock:
            if self._status != "CONNECTED" or self._feed is None:
                raise RuntimeError("Dhan market feed is not connected")
            if requested & self._base_instrument_ids:
                raise ValueError("Index instruments are managed by the base feed")
            if len(self._base_instrument_ids) + len(requested) > self.MAX_SUBSCRIPTIONS:
                raise ValueError(
                    f"Option chain would exceed the safe subscription limit of {self.MAX_SUBSCRIPTIONS}"
                )
            current = set(self._option_chain_instrument_ids)
            if requested == current:
                return sorted(requested)

        additions = self.tick_service.subscription_instruments(
            request_code=MarketFeed.Full, instrument_ids=requested
        )
        if len(additions) != len(requested):
            raise ValueError("One or more option contracts have no active verified Dhan mapping")

        removals = self.tick_service.subscription_instruments(
            request_code=MarketFeed.Full, instrument_ids=current
        ) if current else []
        with self._lock:
            feed = self._feed
            if feed is None or self._status != "CONNECTED":
                raise RuntimeError("Dhan market feed disconnected during option-chain subscription")
            if removals:
                feed.unsubscribe_symbols(removals)
            feed.subscribe_symbols(additions)
            self._option_chain_instrument_ids = requested
            self._subscribed_count = len(self._base_instrument_ids) + len(requested)
        return sorted(requested)

    @property
    def option_chain_instrument_ids(self) -> set[str]:
        with self._lock:
            return set(self._option_chain_instrument_ids)

    def get_tick(self, timeout: float | None = None):
        try:
            return self._ticks.get(timeout=timeout)
        except Empty:
            return None

    def get_quote_tick(self, timeout: float | None = None):
        """Read the independent bounded stream of executable two-sided quotes."""
        try:
            return self._quote_ticks.get(timeout=timeout)
        except Empty:
            return None

    def status(self) -> dict:
        with self._lock:
            if self._status != "CONNECTED":
                market_data_status = self._status
            elif self._last_accepted_tick_at is None:
                market_data_status = "AWAITING_FIRST_TICK"
            else:
                tick_age = (datetime.now(timezone.utc) - self._last_accepted_tick_at).total_seconds()
                market_data_status = (
                    "RECEIVING" if tick_age <= self.TICK_FRESHNESS_SECONDS else "STALE"
                )
            return {
                "provider_id": "DHAN",
                "status": self._status,
                "market_data_status": market_data_status,
                "readiness": self.settings.readiness,
                "auto_start_enabled": self.settings.auto_start,
                "subscribed_instruments": self._subscribed_count,
                "base_index_subscriptions": len(self._base_instrument_ids),
                "option_chain_subscriptions": len(self._option_chain_instrument_ids),
                "subscription_mode": (
                    next((name for name, code in DHAN_REQUEST_CODES.items()
                          if code in set(self._base_request_codes.values())), "UNKNOWN")
                    if len(set(self._base_request_codes.values())) == 1
                    else ("MIXED" if self._base_request_codes else "NONE")
                ),
                "connection_count": self._connection_count,
                "reconnect_count": self._reconnect_count,
                "verified_mapping_count": self.tick_service.verified_mapping_count,
                "accepted_ticks": self._accepted_ticks,
                "rejected_packets": self._rejected_packets,
                "dropped_ticks": self._dropped_ticks,
                "quote_queue_size": self._quote_ticks.qsize(),
                "dropped_quote_ticks": self._dropped_quote_ticks,
                "last_message_at": self._last_message_at,
                "last_accepted_tick_at": self._last_accepted_tick_at,
                "last_error": self._last_error,
                "credentials_exposed": False,
                "order_execution": "DISABLED",
            }

    def stop(self, timeout: float = 5.0) -> None:
        with self._lock:
            feed, thread = self._feed, self._thread
            self._status = "STOPPED"
        if feed is not None:
            try:
                feed.close_connection()
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
