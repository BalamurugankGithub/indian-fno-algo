# Historical candle CSV ingestion

The trading engine accepts a canonical, provider-neutral CSV format. It supports
validation preview, transactional PostgreSQL import, and historical retrieval.

## CSV schema

The header must contain exactly these columns, in any order:

| Column | Meaning |
|---|---|
| instrument_id | Registered canonical ID, e.g. `NSE:NIFTY:INDEX` or an ID from the contract master |
| interval | One of `1m`, `3m`, `5m`, `15m`, `30m`, `1h`, `1d` |
| timestamp | Candle-open timestamp with an explicit timezone offset |
| open, high, low, close | Decimal OHLC prices |
| volume | Non-negative integer volume |
| source | `FILE_IMPORT`, `SIMULATED`, `BROKER` or `MARKET_DATA_VENDOR` |

Timestamps are normalized to UTC. For Indian exchange data, an offset such as
`+05:30` is recommended. Timezone-naive timestamps are rejected.

## Validation behavior

- Missing or unexpected columns reject the file.
- Only enabled index IDs and active registered derivatives of enabled underlyings are accepted.
- Invalid intervals, timestamps, numbers, volumes and OHLC relationships reject
  the affected row.
- Duplicate instrument/interval/timestamp keys in the same file are rejected.
- Out-of-order rows are accepted with a warning; storage returns sorted candles.
- Rejected rows include their CSV line number and an error code.
- Missing-candle inference is not performed; exchange sessions, holidays and
  instrument trading hours must be considered before flagging gaps.

## API

### Validate only

`POST /api/v1/market-data/import/validate`

Send the CSV body with `Content-Type: text/csv`. Returns parsed candles,
row-level errors and warnings. No database writes occur.

### Import to PostgreSQL

`POST /api/v1/market-data/import`

The import is all-or-nothing: if any row fails validation, the API returns
HTTP 422 and writes nothing. Configured index records are registered on demand;
derivative candles require the contract to have been registered first through
the contract-master import. Existing candle primary keys are skipped, making
repeat imports idempotent.

### Retrieve candles

`GET /api/v1/market-data/candles?instrument_id=...&interval=5m&start=...&end=...`

The range is start-inclusive and end-exclusive. Results are sorted oldest first.
The endpoint defaults to a maximum of 50,000 rows per request.

## Database and sample data

The trading engine connects using `DATABASE_URL`. Docker Compose configures
this automatically and waits for PostgreSQL health before starting the engine.
The candle primary key is (instrument_id, interval, candle_time).

`apps/trading-engine/samples/market-data/nifty-5m-simulated.csv` contains
synthetic values for tests only. It is not real historical market data.
