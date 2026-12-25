"""Daily idempotent staging of Dhan's public instrument reference file."""
import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.ingestion.dhan_instrument_master import (
    DhanInstrumentMasterError,
    fetch_dhan_instrument_master,
)
from app.ingestion.provider_instrument_master import parse_provider_instrument_master
from app.storage.provider_instrument_master import ProviderInstrumentMasterRepository

LOGGER = logging.getLogger(__name__)
INDIA = ZoneInfo("Asia/Kolkata")
RUN_HOUR = 5
RUN_MINUTE = 45


def next_run_at(now: datetime) -> datetime:
    """Return the next 05:45 Asia/Kolkata refresh boundary."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    local_now = now.astimezone(INDIA)
    target = local_now.replace(
        hour=RUN_HOUR, minute=RUN_MINUTE, second=0, microsecond=0
    )
    if target <= local_now:
        target += timedelta(days=1)
    return target


def run_dhan_master_refresh_once() -> dict:
    """Download and stage official public reference data; never verify mappings."""
    csv_content, source_uri, source_sha256 = fetch_dhan_instrument_master()
    report = parse_provider_instrument_master(csv_content)
    if report.errors or report.rejected_rows or not report.records:
        raise ValueError("Downloaded Dhan instrument master failed normalized validation")
    report.source_sha256 = source_sha256
    result = ProviderInstrumentMasterRepository().save_import(
        provider_id="DHAN",
        source_label="Dhan official compact instrument master",
        source_uri=source_uri,
        imported_by="scheduled-dhan-master-refresh",
        report=report,
    )
    duplicate = bool(result.get("duplicate_source"))
    return {
        **result,
        "status": "UNCHANGED" if duplicate else "PENDING_REVIEW",
        "staged_new_import": not duplicate,
        "trust_status": "UNVERIFIED_SOURCE",
        "source_signature_verified": False,
        "verification_performed": False,
    }


async def daily_dhan_master_refresh_scheduler() -> None:
    """Run at startup and daily at 05:45 IST; failures do not stop the API."""
    while True:
        try:
            result = await asyncio.to_thread(run_dhan_master_refresh_once)
            LOGGER.info("Dhan public instrument-master refresh completed: %s", result)
        except Exception:
            LOGGER.exception("Dhan public instrument-master refresh failed; retrying next schedule")

        now = datetime.now(INDIA)
        target = next_run_at(now)
        await asyncio.sleep(max(1.0, (target - now).total_seconds()))
