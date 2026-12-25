from datetime import datetime, timezone

import pytest

from app.providers.dhan_historical import normalize_chart_payload, aggregate_candles, split_date_range


def test_normalize_dhan_parallel_arrays_to_canonical_candles():
    payload = {
        "status": "success",
        "data": {
            "timestamp": [int(datetime(2026, 12, 24, 9, 15, tzinfo=timezone.utc).timestamp())],
            "open": [26000], "high": [26020], "low": [25990],
            "close": [26010], "volume": [1200],
        },
    }
    rows = normalize_chart_payload(payload, instrument_id="NSE:NIFTY:INDEX", interval="1m")
    assert len(rows) == 1
    assert rows[0]["instrument_id"] == "NSE:NIFTY:INDEX"
    assert rows[0]["interval"] == "1m"
    assert rows[0]["open"] == "26000.0"
    assert rows[0]["volume"] == 1200


def test_normalize_rejects_misaligned_ohlcv_arrays():
    payload = {"data": {
        "timestamp": [1, 2], "open": [1], "high": [2],
        "low": [1], "close": [2], "volume": [10],
    }}
    with pytest.raises(ValueError, match="inconsistent lengths"):
        normalize_chart_payload(payload, instrument_id="NSE:NIFTY:INDEX", interval="1m")


def test_aggregate_3m_ohlcv_uses_first_open_extremes_last_close_and_volume_sum():
    base = int(datetime(2026, 12, 24, 9, 15, tzinfo=timezone.utc).timestamp())
    rows = [
        {"instrument_id": "NSE:NIFTY:INDEX", "interval": "1m",
         "timestamp": datetime.fromtimestamp(base + i * 60, timezone.utc).isoformat(),
         "open": str(100 + i), "high": str(103 + i), "low": str(99 + i),
         "close": str(102 + i), "volume": 10, "source": "BROKER"}
        for i in range(3)
    ]
    result = aggregate_candles(rows, interval="3m")
    assert len(result) == 1
    assert result[0]["interval"] == "3m"
    assert result[0]["open"] == "100"
    assert float(result[0]["high"]) == 105
    assert float(result[0]["low"]) == 99
    assert float(result[0]["close"]) == 104
    assert result[0]["volume"] == 30


def test_aggregate_returns_original_rows_for_native_interval():
    row = {"timestamp": "2026-12-24T09:15:00+00:00", "close": "1"}
    assert aggregate_candles([row], interval="5m") == [row]


def test_aggregate_30m_bars_anchor_to_nse_session_open():
    from zoneinfo import ZoneInfo
    ist = ZoneInfo("Asia/Kolkata")
    base = datetime(2026, 12, 24, 9, 15, tzinfo=ist)
    rows = [
        {"instrument_id": "NSE:NIFTY:INDEX", "interval": "5m",
         "timestamp": datetime.fromtimestamp(base.timestamp() + i * 300, timezone.utc).isoformat(),
         "open": str(100 + i), "high": str(105 + i), "low": str(99 + i),
         "close": str(104 + i), "volume": 5, "source": "BROKER"}
        for i in range(7)
    ]
    result = aggregate_candles(rows, interval="30m")
    assert len(result) == 2
    assert datetime.fromisoformat(result[0]["timestamp"]).astimezone(ist).strftime("%H:%M") == "09:15"
    assert datetime.fromisoformat(result[1]["timestamp"]).astimezone(ist).strftime("%H:%M") == "09:45"
    assert result[0]["volume"] == 30
    assert result[1]["volume"] == 5


def test_split_date_range_creates_contiguous_non_overlapping_batches():
    from datetime import date
    chunks = split_date_range(date(2026, 1, 1), date(2026, 1, 20), max_days=7)
    assert chunks == [
        (date(2026, 1, 1), date(2026, 1, 7)),
        (date(2026, 1, 8), date(2026, 1, 14)),
        (date(2026, 1, 15), date(2026, 1, 20)),
    ]


def test_aggregate_weekly_daily_candles_uses_first_open_extremes_last_close():
    from zoneinfo import ZoneInfo
    ist = ZoneInfo("Asia/Kolkata")
    rows = []
    for day, values in [(5, (100, 110, 95, 108)), (6, (108, 115, 105, 112))]:
        stamp = datetime(2026, 1, day, 9, 15, tzinfo=ist).astimezone(timezone.utc).isoformat()
        rows.append({"instrument_id": "NSE:NIFTY:INDEX", "interval": "1d", "timestamp": stamp,
            "open": str(values[0]), "high": str(values[1]), "low": str(values[2]),
            "close": str(values[3]), "volume": 100, "source": "BROKER"})
    result = aggregate_candles(rows, interval="1w")
    assert len(result) == 1
    assert result[0]["open"] == "100"
    assert float(result[0]["high"]) == 115
    assert float(result[0]["low"]) == 95
    assert result[0]["close"] == "112"
    assert result[0]["volume"] == 200


def test_aggregate_monthly_daily_candles_groups_by_calendar_month():
    from zoneinfo import ZoneInfo
    ist = ZoneInfo("Asia/Kolkata")
    rows = []
    for day, close in [(2, 101), (30, 120)]:
        stamp = datetime(2026, 1, day, 9, 15, tzinfo=ist).astimezone(timezone.utc).isoformat()
        rows.append({"instrument_id": "NSE:NIFTY:INDEX", "interval": "1d", "timestamp": stamp,
            "open": str(close - 1), "high": str(close + 2), "low": str(close - 3),
            "close": str(close), "volume": 50, "source": "BROKER"})
    result = aggregate_candles(rows, interval="1M")
    assert len(result) == 1
    assert result[0]["open"] == "100"
    assert float(result[0]["high"]) == 122
    assert float(result[0]["low"]) == 98
    assert result[0]["close"] == "120"
    assert result[0]["volume"] == 100
