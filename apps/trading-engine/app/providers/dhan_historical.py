"""Read-only Dhan historical candle retrieval for verified index mappings."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any


DHAN_CHARTS_URL = "https://api.dhan.co/v2/charts"


def normalize_chart_payload(payload: dict[str, Any], *, instrument_id: str, interval: str) -> list[dict[str, Any]]:
    """Normalize Dhan's parallel OHLCV arrays into canonical candle rows."""
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise ValueError("Dhan historical response has no data object")
    fields = ("timestamp", "open", "high", "low", "close", "volume")
    arrays = {field: data.get(field) for field in fields}
    if any(not isinstance(value, list) for value in arrays.values()):
        raise ValueError("Dhan historical response is missing OHLCV arrays")
    lengths = {len(value) for value in arrays.values()}
    if len(lengths) != 1:
        raise ValueError("Dhan historical OHLCV arrays have inconsistent lengths")
    rows = []
    for stamp, open_, high, low, close, volume in zip(*(arrays[field] for field in fields)):
        timestamp = datetime.fromtimestamp(float(stamp), tz=timezone.utc)
        o, h, l, c = map(float, (open_, high, low, close))
        if h < max(o, c, l) or l > min(o, c, h):
            continue
        rows.append({
            "instrument_id": instrument_id,
            "interval": interval,
            "timestamp": timestamp.isoformat(),
            "open": str(o), "high": str(h), "low": str(l), "close": str(c),
            "volume": max(0, int(volume or 0)),
            "source": "BROKER",
        })
    return rows


def split_date_range(start: date, end: date, *, max_days: int) -> list[tuple[date, date]]:
    """Split an inclusive date range into bounded, non-overlapping API windows."""
    if max_days < 1 or end < start:
        raise ValueError("Invalid historical date range")
    chunks = []
    cursor = start
    while cursor <= end:
        chunk_end = min(end, cursor + timedelta(days=max_days - 1))
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


def aggregate_candles(candles: list[dict[str, Any]], *, interval: str) -> list[dict[str, Any]]:
    """Aggregate bars on NSE session or calendar boundaries."""
    if interval in {"1w", "1M"}:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for candle in candles:
            local = datetime.fromisoformat(candle["timestamp"]).astimezone(ZoneInfo("Asia/Kolkata"))
            if interval == "1w":
                bucket_date = local.date() - timedelta(days=local.weekday())
            else:
                bucket_date = local.date().replace(day=1)
            buckets.setdefault(bucket_date.isoformat(), []).append(candle)
        result = []
        for key, rows in sorted(buckets.items()):
            rows.sort(key=lambda item: item["timestamp"])
            bucket_local = datetime.combine(date.fromisoformat(key), time(9, 15), tzinfo=ZoneInfo("Asia/Kolkata"))
            result.append({**rows[0],
                "timestamp": bucket_local.astimezone(timezone.utc).isoformat(),
                "high": str(max(float(row["high"]) for row in rows)),
                "low": str(min(float(row["low"]) for row in rows)),
                "close": rows[-1]["close"],
                "volume": sum(int(row.get("volume") or 0) for row in rows),
                "interval": interval})
        return result
    minutes = {"3m": 3, "30m": 30}.get(interval)
    if minutes is None:
        return candles
    buckets: dict[int, list[dict[str, Any]]] = {}
    seconds = minutes * 60
    market_tz = ZoneInfo("Asia/Kolkata")
    for candle in candles:
        timestamp = datetime.fromisoformat(candle["timestamp"]).astimezone(market_tz)
        session_open = datetime.combine(timestamp.date(), time(9, 15), tzinfo=market_tz)
        elapsed = int((timestamp - session_open).total_seconds())
        bucket_local = session_open + timedelta(seconds=(elapsed // seconds) * seconds)
        bucket = int(bucket_local.astimezone(timezone.utc).timestamp())
        buckets.setdefault(bucket, []).append(candle)
    result = []
    for bucket, rows in sorted(buckets.items()):
        rows.sort(key=lambda item: item["timestamp"])
        result.append({
            **rows[0],
            "timestamp": datetime.fromtimestamp(bucket, tz=timezone.utc).isoformat(),
            "high": str(max(float(row["high"]) for row in rows)),
            "low": str(min(float(row["low"]) for row in rows)),
            "close": rows[-1]["close"],
            "volume": sum(int(row["volume"]) for row in rows),
            "interval": interval,
        })
    return result


# Dhan's current maintained reference describes up to five years of active-
# instrument intraday history, while the SDK docstring still mentions five
# trading days. Requests are deliberately bounded to avoid oversized payloads.
INTRADAY_HISTORY_YEARS = 5
INTRADAY_REQUEST_WINDOW_DAYS = 90
DAILY_REQUEST_WINDOW_DAYS = 365
NIFTY_HISTORY_START = date(1990, 7, 3)
