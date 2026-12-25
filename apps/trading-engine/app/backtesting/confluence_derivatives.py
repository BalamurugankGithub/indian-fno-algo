"""Lot-sized derivative wrapper for the confluence strategy backtest."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.backtesting.confluence import run_confluence_backtest
from app.contracts.backtesting import ConfluenceBacktestRequest
from app.contracts.derivative_backtesting import ConfluenceDerivativeBacktestRequest
from app.contracts.market_data import CandleInterval, Instrument, InstrumentType

INDIA = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
INTRADAY_INTERVALS = {
    CandleInterval.ONE_MINUTE: timedelta(minutes=1),
    CandleInterval.THREE_MINUTES: timedelta(minutes=3),
    CandleInterval.FIVE_MINUTES: timedelta(minutes=5),
    CandleInterval.FIFTEEN_MINUTES: timedelta(minutes=15),
    CandleInterval.THIRTY_MINUTES: timedelta(minutes=30),
    CandleInterval.ONE_HOUR: timedelta(hours=1),
}


def _validate_derivative_candle_session(request: ConfluenceDerivativeBacktestRequest) -> None:
    """Validate intraday bar-open timestamps against regular India market hours.

    Daily bars are intentionally exempt because vendors use different daily-bar
    timestamp conventions. This validates clock boundaries, not exchange holidays
    or special sessions.
    """
    interval = request.strategy.interval
    duration = INTRADAY_INTERVALS.get(interval)
    if duration is None:
        return

    for candle in request.strategy.candles:
        local_start = candle.timestamp.astimezone(INDIA)
        local_end = local_start + duration
        if local_start.time() < SESSION_OPEN:
            raise ValueError(
                "Intraday derivative candles must start at or after 09:15 Asia/Kolkata"
            )
        if local_end.time() > SESSION_CLOSE or (
            local_end.date() != local_start.date()
        ):
            raise ValueError(
                "Intraday derivative candles must finish by 15:30 Asia/Kolkata"
            )


def run_confluence_derivative_backtest(
    request: ConfluenceDerivativeBacktestRequest,
    contract: Instrument,
) -> dict:
    if contract.instrument_type != InstrumentType.OPTION:
        raise ValueError("Confluence derivative backtesting currently supports OPTION contracts only")
    if contract.segment.value != "DERIVATIVES":
        raise ValueError("Backtesting requires a registered derivative contract")
    if contract.lot_size is None or contract.lot_size <= 0:
        raise ValueError("Registered contract must have a valid lot_size")
    if contract.expiry_date is None:
        raise ValueError("Registered option contract is missing expiry_date")
    if contract.instrument_id != request.contract_id:
        raise ValueError("Requested contract does not match canonical contract metadata")

    latest_candle_date = max(
        candle.timestamp.astimezone(INDIA).date()
        for candle in request.strategy.candles
    )
    if latest_candle_date > contract.expiry_date:
        raise ValueError(
            "Backtest candles must not extend beyond registered contract expiry; expiry settlement is not simulated"
        )
    _validate_derivative_candle_session(request)

    quantity = request.lots * contract.lot_size
    result = run_confluence_backtest(ConfluenceBacktestRequest(
        strategy=request.strategy,
        starting_capital=request.starting_capital,
        quantity=quantity,
        costs=request.costs,
    ))
    result["contract"] = {
        "instrument_id": contract.instrument_id,
        "trading_symbol": contract.trading_symbol,
        "underlying_symbol": contract.underlying_symbol,
        "expiry_date": contract.expiry_date.isoformat(),
        "strike_price": str(contract.strike_price) if contract.strike_price is not None else None,
        "option_type": contract.option_type.value if contract.option_type else None,
        "lot_size": contract.lot_size,
    }
    result["strategy"]["lots"] = request.lots
    result["strategy"]["lot_size"] = contract.lot_size
    result["strategy"]["quantity"] = quantity
    result["execution_assumptions"]["position"] = "long option; buy to open and sell to close"
    result["execution_assumptions"]["expiry"] = (
        "historical contract candles are bounded by expiry date; no expiry settlement is simulated"
    )
    result["execution_assumptions"]["session"] = (
        "intraday bar-open timestamps validated against 09:15–15:30 Asia/Kolkata; "
        "daily bars exempt; holidays and special sessions are not modelled"
    )
    return result
