from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.backtesting.confluence_derivatives import run_confluence_derivative_backtest
from app.contracts.derivative_backtesting import ConfluenceDerivativeBacktestRequest
from app.contracts.market_data import Instrument
from app.contracts.strategy_signals import ConfluenceStrategyRequest


CONTRACT_ID = "NSE:NIFTY:2027-01-28:25000:CE"


def make_candles(values):
    start = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    from app.contracts.market_data import Candle
    return [
        Candle(
            instrument_id=CONTRACT_ID,
            interval="5m",
            timestamp=start + timedelta(minutes=5 * index),
            open=Decimal(value),
            high=Decimal(value) + 1,
            low=Decimal(value) - 1,
            close=Decimal(value),
            volume=1000,
            source="SIMULATED",
        )
        for index, value in enumerate(values)
    ]


def make_contract(**overrides):
    values = {
        "instrument_id": CONTRACT_ID,
        "exchange": "NSE",
        "segment": "DERIVATIVES",
        "instrument_type": "OPTION",
        "trading_symbol": "NIFTY27JAN25000CE",
        "underlying_symbol": "NIFTY",
        "expiry_date": date(2027, 1, 28),
        "strike_price": Decimal("25000"),
        "option_type": "CE",
        "lot_size": 25,
        "tick_size": Decimal("0.05"),
        "is_active": True,
    }
    values.update(overrides)
    return Instrument(**values)


def make_request():
    candles = make_candles([
        "100", "101", "100.5", "102", "101.5", "103",
        "102.5", "104", "103.5", "105", "90", "89",
    ])
    strategy = ConfluenceStrategyRequest(
        instrument_id=CONTRACT_ID,
        interval="5m",
        candles=candles,
        fast_period=2,
        slow_period=4,
        rsi_period=3,
        atr_period=3,
        entry_rsi_min=Decimal("50"),
        entry_rsi_max=Decimal("90"),
        exit_rsi_below=Decimal("45"),
        target_atr_multiple=Decimal("20"),
    )
    return ConfluenceDerivativeBacktestRequest(
        contract_id=CONTRACT_ID,
        strategy=strategy,
        starting_capital=Decimal("100000"),
        lots=2,
    )


def test_confluence_derivative_backtest_uses_registered_lot_size():
    result = run_confluence_derivative_backtest(make_request(), make_contract())

    assert result["contract"]["lot_size"] == 25
    assert result["strategy"]["lots"] == 2
    assert result["strategy"]["quantity"] == 50
    assert result["summary"]["trade_count"] == 1
    assert result["trades"][0]["quantity"] == 50
    assert result["execution_assumptions"]["expiry"].startswith("historical contract candles")


def test_confluence_derivative_backtest_rejects_non_option_contract():
    request = make_request()
    contract = make_contract(instrument_type="FUTURE", option_type=None, strike_price=None)
    with pytest.raises(ValueError, match="OPTION contracts only"):
        run_confluence_derivative_backtest(request, contract)


def test_confluence_derivative_backtest_rejects_candles_after_expiry():
    request = make_request()
    expired_candles = [
        candle.model_copy(update={
            "timestamp": datetime(2027, 1, 29, 3, 45, tzinfo=timezone.utc)
                + timedelta(minutes=5 * index)
        })
        for index, candle in enumerate(request.strategy.candles)
    ]
    strategy = request.strategy.model_copy(update={"candles": expired_candles})
    request = request.model_copy(update={"strategy": strategy})
    with pytest.raises(ValueError, match="must not extend beyond registered contract expiry"):
        run_confluence_derivative_backtest(request, make_contract())


def test_confluence_derivative_backtest_rejects_intraday_candles_before_session_open():
    request = make_request()
    invalid_candles = [
        candle.model_copy(update={
            "timestamp": datetime(2026, 12, 1, 3, 40, tzinfo=timezone.utc)
                + timedelta(minutes=5 * index)
        })
        for index, candle in enumerate(request.strategy.candles)
    ]
    request = request.model_copy(update={
        "strategy": request.strategy.model_copy(update={"candles": invalid_candles})
    })
    with pytest.raises(ValueError, match="start at or after 09:15"):
        run_confluence_derivative_backtest(request, make_contract())


def test_confluence_derivative_backtest_rejects_intraday_candles_ending_after_close():
    request = make_request()
    invalid_candles = [
        candle.model_copy(update={
            "timestamp": datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
                + timedelta(minutes=5 * index)
        })
        for index, candle in enumerate(request.strategy.candles)
    ]
    request = request.model_copy(update={
        "strategy": request.strategy.model_copy(update={"candles": invalid_candles})
    })
    with pytest.raises(ValueError, match="finish by 15:30"):
        run_confluence_derivative_backtest(request, make_contract())


def test_confluence_derivative_backtest_accepts_expiry_day_last_full_five_minute_bar():
    request = make_request()
    expiry_day_candles = [
        candle.model_copy(update={
            "timestamp": datetime(2027, 1, 28, 9, 0, tzinfo=timezone.utc)
                + timedelta(minutes=5 * index)
        })
        for index, candle in enumerate(request.strategy.candles)
    ]
    request = request.model_copy(update={
        "strategy": request.strategy.model_copy(update={"candles": expiry_day_candles})
    })

    result = run_confluence_derivative_backtest(request, make_contract())

    assert result["execution_assumptions"]["session"].startswith(
        "intraday bar-open timestamps validated"
    )


def test_confluence_derivative_backtest_rejects_weekend_candles():
    request = make_request()
    weekend_candles = [
        candle.model_copy(update={
            "timestamp": datetime(2026, 12, 5, 3, 45, tzinfo=timezone.utc)
                + timedelta(minutes=5 * index)
        })
        for index, candle in enumerate(request.strategy.candles)
    ]
    request = request.model_copy(update={
        "strategy": request.strategy.model_copy(update={"candles": weekend_candles})
    })
    with pytest.raises(ValueError, match="weekends are not trading days"):
        run_confluence_derivative_backtest(request, make_contract())
