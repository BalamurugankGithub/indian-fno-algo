from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.backtesting.derivatives import run_long_option_backtest
from app.contracts.derivative_backtesting import DerivativeBacktestRequest
from app.contracts.market_data import Candle, Instrument


def option_contract():
    return Instrument(
        instrument_id="NSE:NIFTY:2026-01-29:25000:CE",
        exchange="NSE",
        segment="DERIVATIVES",
        instrument_type="OPTION",
        trading_symbol="NIFTY26JAN25000CE",
        underlying_symbol="NIFTY",
        expiry_date=date(2026, 1, 29),
        strike_price=Decimal("25000"),
        option_type="CE",
        lot_size=75,
        tick_size=Decimal("0.05"),
        is_active=True,
    )


def candles_from_closes(closes):
    start = datetime(2026, 1, 1, 3, 45, tzinfo=timezone.utc)
    rows = []
    contract = option_contract()
    for i, value in enumerate(closes):
        price = Decimal(str(value))
        rows.append(Candle(
            instrument_id=contract.instrument_id,
            interval="5m",
            timestamp=start + timedelta(minutes=i * 5),
            open=price,
            high=price + Decimal("0.5"),
            low=price - Decimal("0.5"),
            close=price,
            volume=1000,
            source="SIMULATED",
        ))
    return rows


def request(**kwargs):
    return DerivativeBacktestRequest(
        contract_id=option_contract().instrument_id,
        interval="5m",
        start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        end=datetime(2026, 1, 2, tzinfo=timezone.utc),
        starting_capital=Decimal("500000"),
        fast_period=2,
        slow_period=3,
        lots=2,
        **kwargs,
    )


def test_long_option_backtest_uses_registered_lot_size_and_next_bar_fills():
    candles = candles_from_closes([10, 9, 8, 9, 11, 12, 11, 8, 7])
    result = run_long_option_backtest(candles, option_contract(), request())
    assert result["strategy"]["quantity"] == 150
    assert result["trades"]
    assert result["trades"][0]["lots"] == 2
    assert result["trades"][0]["lot_size"] == 75
    assert result["trades"][0]["quantity"] == 150
    assert result["execution_assumptions"]["fill_timing"] == "next candle open"
    assert result["trades"][0]["entry_timestamp"] > candles[0].timestamp


def test_costs_reduce_net_pnl():
    candles = candles_from_closes([10, 9, 8, 9, 11, 12, 11, 8, 7])
    free = run_long_option_backtest(candles, option_contract(), request())
    charged = run_long_option_backtest(
        candles, option_contract(),
        request(costs={"brokerage_per_order": "20", "slippage_bps": "5"}),
    )
    assert Decimal(charged["summary"]["net_pnl"]) < Decimal(free["summary"]["net_pnl"])


def test_rejects_future_contract_until_future_margin_model_exists():
    future = option_contract().model_copy(update={
        "instrument_type": "FUTURE",
        "option_type": None,
        "strike_price": None,
    })
    with pytest.raises(ValueError, match="OPTION contracts only"):
        run_long_option_backtest(candles_from_closes([10, 9, 8, 9, 11]), future, request())


def test_rejects_candles_for_a_different_contract():
    candles = candles_from_closes([10, 9, 8, 9, 11])
    candles[0] = candles[0].model_copy(update={"instrument_id": "NSE:OTHER:OPTION"})
    with pytest.raises(ValueError, match="match the registered contract"):
        run_long_option_backtest(candles, option_contract(), request())


def test_inactive_expired_option_contract_is_valid_for_historical_backtest():
    contract = option_contract().model_copy(update={"is_active": False})
    candles = candles_from_closes([10, 9, 8, 9, 11, 12, 11, 8, 7])
    result = run_long_option_backtest(candles, contract, request())
    assert result["contract"]["instrument_id"] == contract.instrument_id
    assert result["strategy"]["quantity"] == 150
    assert result["execution_assumptions"]["expiry"].startswith("no expiry settlement model")


@pytest.mark.parametrize(
    "timestamp, message",
    [
        (datetime(2026, 1, 3, 3, 45, tzinfo=timezone.utc), "weekends are not trading days"),
        (datetime(2026, 1, 1, 3, 40, tzinfo=timezone.utc), "start at or after 09:15"),
        (datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc), "finish by 15:30"),
    ],
)
def test_legacy_derivative_backtest_rejects_invalid_market_session(timestamp, message):
    candles = [
        candle.model_copy(update={"timestamp": timestamp + timedelta(minutes=5 * index)})
        for index, candle in enumerate(candles_from_closes([10, 9, 8, 9, 11]))
    ]
    with pytest.raises(ValueError, match=message):
        run_long_option_backtest(candles, option_contract(), request())
