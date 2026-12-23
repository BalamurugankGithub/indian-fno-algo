# Historical candle CSV ingestion

The trading engine accepts a canonical, provider-neutral CSV format. This first
iteration validates and previews records; it does not write to PostgreSQL.

## CSV schema

The header must contain exactly these columns, in any order:

| Column | Meaning |
|---|---|
| instrument_id | Canonical internal ID, e.g. `NSE:NIFTY:INDEX` |
| interval | One of `1m`, `3m`, `5m`, `15m`, `30m`, `1h`, `1d` |
| timestamp | Candle-open timestamp with an explicit timezone offset |
| open, high, low, close | Decimal OHLC prices |
| volume | Non-negative integer volume |
| source | `FILE_IMPORT`, `SIMULATED`, `BROKER` or `MARKET_DATA_VENDOR` |

Timestamps are normalized to UTC after parsing. For Indian exchange data, an
offset such as `+05:30` is recommended. Timezone-naive timestamps are rejected.

## Validation behavior

- Missing or unexpected columns reject the file.
- Unknown/disabled instrument IDs are rejected when an allow-list is supplied.
- Invalid intervals, timestamps, numbers, volumes and OHLC relationships reject
  the affected row.
- Duplicate instrument/interval/timestamp keys are rejected.
- Out-of-order rows are accepted with a warning; consumers must sort by time.
- Rejected rows are reported with their CSV line number and an error code.
- No missing-candle inference is performed. Session calendars, holidays and
  instrument-specific trading hours must be considered before flagging gaps.

## API preview

Send the CSV body as `text/csv` to
`POST /api/v1/market-data/import/validate`. The endpoint returns accepted
candles, row-level errors and warnings. It is a validation preview only; no
database writes or orders occur.

## Sample data

`apps/trading-engine/samples/market-data/nifty-5m-simulated.csv` contains
synthetic values solely for parser and API testing. It is not historical market
data and must never be used to evaluate a strategy's performance.
