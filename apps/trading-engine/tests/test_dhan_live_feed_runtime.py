from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from types import SimpleNamespace

from app.contracts.market_tick import MarketTick
from app.providers.dhan import DhanSettings
from app.providers.dhan_live_feed import DhanMarketFeedRunner
from app.universe import UnderlyingConfig


NOW = datetime.now(timezone.utc)


class FakeThread:
    def is_alive(self):
        return False


class FakeFeed:
    instances = []

    def __init__(self, context, instruments, *, version, on_connect, on_message, on_close, on_error):
        self.context = context
        self.instruments = instruments
        self.subscribed = []
        self.unsubscribed = []
        self.version = version
        self.on_connect = on_connect
        self.on_message = on_message
        self.on_close = on_close
        self.on_error = on_error
        self.__class__.instances.append(self)

    def start(self):
        self.on_connect(self)
        return FakeThread()

    def emit(self, packet):
        self.on_message(self, packet)

    def subscribe_symbols(self, instruments):
        self.subscribed.extend(instruments)

    def unsubscribe_symbols(self, instruments):
        self.unsubscribed.extend(instruments)

    def close_connection(self):
        self.on_close(self)


class FakeTickService:
    verified_mapping_count = 3

    def __init__(self):
        self.counter = 0
        self.mapping = {
            "NSE:NIFTY:INDEX": (0, "999"),
            "NSE:NIFTY:OPT:CALL": (2, "56789"),
            "NSE:NIFTY:OPT:PUT": (2, "98765"),
        }

    def refresh_verified_mappings(self, instrument_ids):
        self.instrument_ids = instrument_ids

    def subscription_instruments(self, *, request_code=21, instrument_ids=None, request_codes=None):
        selected = self.instrument_ids if instrument_ids is None else instrument_ids
        return [
            (*self.mapping[canonical_id], (request_codes or {}).get(canonical_id, request_code))
            for canonical_id in sorted(selected)
            if canonical_id in self.mapping
        ]

    def ingest_packet(self, packet, *, observed_at):
        assert packet == b"valid-packet"
        self.counter += 1
        return MarketTick(
            instrument_id="NSE:NIFTY:INDEX",
            timestamp=NOW,
            last_price=str(25100.5 + self.counter),
            bid_price="25100.0",
            ask_price="25100.5",
            bid_quantity=120,
            ask_quantity=140,
        )


def ready_settings(**overrides):
    values = {
        "enabled": True,
        "data_api_subscribed": True,
        "client_id": "client-123",
        "access_token": "secret-token",
        "auto_start": True,
    }
    values.update(overrides)
    return DhanSettings(**values)


def test_live_feed_runner_starts_only_with_verified_instruments_and_emits_ticks(monkeypatch):
    FakeFeed.instances.clear()
    monkeypatch.setattr(
        "app.providers.dhan_live_feed.get_live_feed_underlyings",
        lambda: [UnderlyingConfig(symbol="NIFTY", display_name="NIFTY 50", exchange="NSE")],
    )
    instrument_repository = Mock()
    instrument_repository.get_active_instrument_ids.return_value = {
        "NSE:NIFTY:INDEX", "NSE:NIFTY:OPT:CALL", "NSE:NIFTY:OPT:PUT"
}
    tick_service = FakeTickService()
    runner = DhanMarketFeedRunner(
        settings=ready_settings(),
        instrument_repository=instrument_repository,
        tick_service=tick_service,
        feed_factory=FakeFeed,
        context_factory=lambda client_id, token: (client_id, token),
    )

    assert runner.start() is True
    feed = FakeFeed.instances[-1]
    assert feed.version == "v2"
    assert feed.instruments == [(0, "999", 15)]
    assert runner.status()["subscription_mode"] == "LTP"
    assert runner.status()["status"] == "CONNECTED"
    assert runner.status()["market_data_status"] == "AWAITING_FIRST_TICK"
    assert runner.status()["last_accepted_tick_at"] is None

    feed.emit(b"valid-packet")
    tick = runner.get_tick(timeout=0.1)
    assert tick.instrument_id == "NSE:NIFTY:INDEX"
    quote = runner.get_quote_tick(timeout=0.1)
    assert quote.bid_price == tick.bid_price
    assert quote.bid_quantity == 120 and quote.ask_quantity == 140
    assert runner.status()["accepted_ticks"] == 1
    assert runner.status()["market_data_status"] == "RECEIVING"
    assert runner.status()["last_accepted_tick_at"] is not None
    assert runner.status()["quote_queue_size"] == 0

    subscribed = runner.set_option_chain_instruments({"NSE:NIFTY:OPT:CALL"})
    assert subscribed == ["NSE:NIFTY:OPT:CALL"]
    assert feed.subscribed == [(2, "56789", 21)]
    assert runner.status()["option_chain_subscriptions"] == 1
    assert runner.status()["subscribed_instruments"] == 2

    runner.set_option_chain_instruments({"NSE:NIFTY:OPT:PUT"})
    assert feed.unsubscribed == [(2, "56789", 21)]
    assert feed.subscribed[-1] == (2, "98765", 21)

    runner.stop()
    assert runner.status()["status"] == "STOPPED"


def test_live_feed_runner_fails_closed_without_subscription():
    feed_factory = Mock()
    runner = DhanMarketFeedRunner(
        settings=ready_settings(data_api_subscribed=False),
        feed_factory=feed_factory,
        context_factory=Mock(),
    )
    assert runner.start() is False
    assert runner.status()["status"] == "SUBSCRIPTION_REQUIRED"
    feed_factory.assert_not_called()


def test_live_feed_runner_fails_closed_without_verified_mappings(monkeypatch):
    monkeypatch.setattr(
        "app.providers.dhan_live_feed.get_live_feed_underlyings",
        lambda: [SimpleNamespace(exchange="NSE", symbol="NIFTY")],
    )
    instrument_repository = Mock()
    instrument_repository.get_active_instrument_ids.return_value = {"NSE:NIFTY:INDEX"}
    tick_service = FakeTickService()
    tick_service.verified_mapping_count = 0
    tick_service.subscription_instruments = lambda **kwargs: []
    feed_factory = Mock()

    runner = DhanMarketFeedRunner(
        settings=ready_settings(),
        instrument_repository=instrument_repository,
        tick_service=tick_service,
        feed_factory=feed_factory,
        context_factory=Mock(),
    )
    assert runner.start() is False
    assert runner.status()["status"] == "WAITING_FOR_VERIFIED_INDEX_MAPPINGS"
    feed_factory.assert_not_called()


def test_live_feed_runner_marks_old_market_ticks_stale():
    runner = DhanMarketFeedRunner(settings=ready_settings(), feed_factory=FakeFeed)
    runner._on_connect(None)
    runner._last_accepted_tick_at = datetime.now(timezone.utc) - timedelta(seconds=16)

    assert runner.status()["market_data_status"] == "STALE"


def test_live_feed_runner_redacts_credentials_from_errors():
    runner = DhanMarketFeedRunner(
        settings=ready_settings(),
        feed_factory=FakeFeed,
        context_factory=Mock(),
    )
    runner._on_error(None, RuntimeError("failure token=secret-token client=client-123"))
    status = runner.status()
    assert "secret-token" not in status["last_error"]
    assert "client-123" not in status["last_error"]
    assert status["credentials_exposed"] is False



def test_live_feed_runner_tracks_sdk_reconnect_callbacks():
    runner = DhanMarketFeedRunner(settings=ready_settings(), feed_factory=FakeFeed)
    runner._on_connect(None)
    runner._on_close(None)
    assert runner.status()["status"] == "DISCONNECTED"

    # DhanHQ's SDK invokes on_connect again after its receive loop reconnects.
    runner._on_connect(None)
    status = runner.status()
    assert status["status"] == "CONNECTED"
    assert status["connection_count"] == 2
    assert status["reconnect_count"] == 1
    assert status["market_data_status"] == "AWAITING_FIRST_TICK"


def test_live_feed_runner_does_not_count_initial_connection_as_reconnect():
    runner = DhanMarketFeedRunner(settings=ready_settings(), feed_factory=FakeFeed)
    runner._on_connect(None)
    status = runner.status()
    assert status["connection_count"] == 1
    assert status["reconnect_count"] == 0


def test_latest_verified_tick_is_cached_when_downstream_queue_is_full(monkeypatch):
    FakeFeed.instances.clear()
    monkeypatch.setattr(
        "app.providers.dhan_live_feed.get_live_feed_underlyings",
        lambda: [SimpleNamespace(exchange="NSE", symbol="NIFTY")],
    )
    instrument_repository = Mock()
    instrument_repository.get_active_instrument_ids.return_value = {"NSE:NIFTY:INDEX"}
    runner = DhanMarketFeedRunner(
        settings=ready_settings(),
        instrument_repository=instrument_repository,
        tick_service=FakeTickService(),
        feed_factory=FakeFeed,
        context_factory=lambda client_id, token: (client_id, token),
        queue_size=1,
    )
    assert runner.start() is True
    feed = FakeFeed.instances[-1]
    feed.emit(b"valid-packet")
    feed.emit(b"valid-packet")

    latest = runner.latest_ticks()
    assert latest[0]["last_price"] == "25102.5"
    assert runner.status()["dropped_ticks"] == 1
    assert runner.status()["accepted_ticks"] == 1
    runner.stop()
