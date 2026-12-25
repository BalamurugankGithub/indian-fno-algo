"""Daily, database-safe contract lifecycle maintenance."""
import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.storage.postgres_candles import PostgresCandleRepository
from app.storage.paper_trading import PaperTradingRepository
from app.universe import get_enabled_underlyings

LOGGER = logging.getLogger(__name__)
INDIA = ZoneInfo("Asia/Kolkata")
RUN_HOUR = 6
RUN_MINUTE = 0


def next_run_at(now: datetime) -> datetime:
    """Return the next 06:00 Asia/Kolkata maintenance boundary."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    local_now = now.astimezone(INDIA)
    target = local_now.replace(
        hour=RUN_HOUR, minute=RUN_MINUTE, second=0, microsecond=0
    )
    if target <= local_now:
        target += timedelta(days=1)
    return target


def run_expiry_maintenance_once() -> dict:
    """Run the idempotent expiry operation using the current India-local date."""
    now = datetime.now(INDIA)
    enabled = {item.symbol for item in get_enabled_underlyings()}
    contracts = PostgresCandleRepository().deactivate_expired_contracts(
        as_of_date=now.date(),
        enabled_underlyings=enabled,
    )
    reviews = PaperTradingRepository().flag_expired_open_positions(
        as_of_date=now.date(),
        enabled_underlyings=enabled,
    )
    return {"contracts": contracts, "paper_position_expiry_reviews": reviews}


async def daily_contract_lifecycle_scheduler() -> None:
    """Run once at startup, then daily at 06:00 IST; errors never stop the API."""
    while True:
        try:
            result = await asyncio.to_thread(run_expiry_maintenance_once)
            LOGGER.info("Contract expiry maintenance completed: %s", result)
        except Exception:
            LOGGER.exception("Contract expiry maintenance failed; will retry at next scheduled run")

        now = datetime.now(INDIA)
        target = next_run_at(now)
        await asyncio.sleep(max(1.0, (target - now).total_seconds()))
