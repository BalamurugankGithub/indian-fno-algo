from datetime import datetime, timezone

import pytest

from app.jobs.contract_lifecycle import INDIA, next_run_at


def test_next_contract_maintenance_run_uses_india_timezone():
    before = datetime(2026, 12, 25, 0, 20, tzinfo=timezone.utc)  # 05:50 IST
    assert next_run_at(before) == datetime(2026, 12, 25, 6, 0, tzinfo=INDIA)


def test_next_contract_maintenance_run_rolls_to_next_day_after_scheduled_time():
    after = datetime(2026, 12, 25, 0, 30, tzinfo=timezone.utc)  # 06:00 IST
    assert next_run_at(after) == datetime(2026, 12, 26, 6, 0, tzinfo=INDIA)


def test_next_contract_maintenance_run_rejects_naive_datetime():
    with pytest.raises(ValueError, match="timezone-aware"):
        next_run_at(datetime(2026, 12, 25, 6, 0))
