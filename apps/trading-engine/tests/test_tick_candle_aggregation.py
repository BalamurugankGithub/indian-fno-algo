from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.ingestion.tick_candles import TickCandleAggregator
from app.contracts.market_tick import MarketTick


INDIA = ZoneInfo("Asia/Kolkata")


def make_tick(hour, minute, price, cumulative, quantity=1, *, day=24, second=0):
    return MarketTick(
        instrument_id="NSE:NIFTY:INDEX",
        timestamp=datetime(2026, 12, day, hour, minute, second, tzinfo=INDIA),
        last_price=Decimal(str(price)),
        last_quantity=quantity,
        cumulative_volume=cumulative,
    )


def test_five_minute_aggregator_builds_ohlcv_from_cumulative_volume():
    aggregator = TickCandleAggregator("5m")
    assert aggregator.on_tick(make_tick(9, 15, "100", 100, 5)) == []
    assert aggregator.on_tick(make_tick(9, 16, "102", 110, 10)) == []

    completed = aggregator.on_tick(make_tick(9, 20, "101", 115, 5))
    assert len(completed) == 1
    candle = completed[0]
    assert candle.interval == "5m"
    assert candle.open == Decimal("100")
    assert candle.high == Decimal("102")
    assert candle.low == Decimal("100")
    assert candle.close == Decimal("102")
    assert candle.volume == 15
    assert candle.source.value == "BROKER"

    next_bar = aggregator.flush(datetime(2026, 12, 24, 9, 25, tzinfo=INDIA))
    assert len(next_bar) == 1
    assert next_bar[0].open == Decimal("101")
    assert next_bar[0].volume == 5


def test_aggregator_does_not_synthesize_missing_intervals():
    aggregator = TickCandleAggregator("5m")
    aggregator.on_tick(make_tick(9, 15, "100", 100, 1))
    completed = aggregator.on_tick(make_tick(9, 25, "103", 105, 5))

    assert len(completed) == 1
    assert completed[0].timestamp.astimezone(INDIA).time() == time(9, 15)
    assert aggregator.status()["open_bars"] == 1


def test_aggregator_rejects_out_of_session_and_out_of_order_ticks():
    aggregator = TickCandleAggregator("1m")
    assert aggregator.on_tick(make_tick(9, 14, "100", 1)) == []
    aggregator.on_tick(make_tick(9, 15, "100", 1))
    aggregator.on_tick(make_tick(9, 16, "101", 2))
    assert aggregator.on_tick(make_tick(9, 15, "99", 3, second=30)) == []
    assert aggregator.on_tick(make_tick(15, 30, "102", 4)) == []

    status = aggregator.status()
    assert status["out_of_session_ticks"] == 2
    assert status["out_of_order_ticks"] == 1


def test_aggregator_drops_incomplete_terminal_thirty_minute_interval():
    aggregator = TickCandleAggregator("30m")
    assert aggregator.on_tick(make_tick(15, 20, "100", 1)) == []
    assert aggregator.status()["open_bars"] == 0
    assert aggregator.status()["out_of_session_ticks"] == 0


def test_daily_aggregator_flushes_only_after_market_close():
    aggregator = TickCandleAggregator("1d")
    aggregator.on_tick(make_tick(9, 15, "100", 100, 5))
    assert aggregator.flush(datetime(2026, 12, 24, 15, 29, tzinfo=INDIA)) == []
    candles = aggregator.flush(datetime(2026, 12, 24, 15, 30, tzinfo=INDIA))
    assert len(candles) == 1
    assert candles[0].interval == "1d"
    assert candles[0].volume == 5


def test_aggregator_rejects_weekends_and_nse_fo_holidays():
    aggregator = TickCandleAggregator("1m")

    # Saturday is never a regular NSE trading day.
    weekend = make_tick(9, 15, "100", 1, day=26)
    assert aggregator.on_tick(weekend) == []

    # Christmas is a published NSE F&O weekday closure in the bundled calendar.
    holiday = make_tick(9, 15, "100", 1, day=25)
    assert aggregator.on_tick(holiday) == []

    # The published 2027 Diwali Muhurat date is a special session, not a
    # regular session supported by this aggregator.
    muhurat = MarketTick(
        instrument_id="NSE:NIFTY:INDEX",
        timestamp=datetime(2027, 10, 29, 9, 15, tzinfo=INDIA),
        last_price=Decimal("100"),
        last_quantity=1,
        cumulative_volume=1,
    )
    assert aggregator.on_tick(muhurat) == []

    status = aggregator.status()
    assert status["closed_market_ticks"] == 3
    assert status["accepted_ticks"] == 0
    assert status["open_bars"] == 0



def test_aggregator_exposes_forming_candle_without_closing_it():
    aggregator = TickCandleAggregator("1m")
    aggregator.on_tick(make_tick(9, 15, "100", 100, 5))
    aggregator.on_tick(make_tick(9, 15, "102", 110, 5, second=30))

    forming = aggregator.open_candles()

    assert len(forming) == 1
    assert forming[0].interval == "1m"
    assert forming[0].open == Decimal("100")
    assert forming[0].high == Decimal("102")
    assert forming[0].low == Decimal("100")
    assert forming[0].close == Decimal("102")
    assert forming[0].volume == 15
    assert aggregator.status()["open_bars"] == 1
