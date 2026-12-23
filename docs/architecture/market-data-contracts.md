# Broker-neutral market-data contracts

## Purpose
The platform uses canonical instrument and candle models. Provider-specific names, instrument tokens, authentication and API payloads stay inside each broker or data-vendor adapter. Strategies consume canonical `instrument_id` values and normalized candles.

## Canonical instrument
`instrument_id` is the platform's stable identity, not a broker token. Each adapter maps its provider instrument key to this ID. The instrument master captures exchange, segment, type, symbol, expiry, strike, option side, lot size and tick size. Options require expiry, strike and CE/PE; futures require expiry.

## Canonical candle
A candle contains `instrument_id`, interval, timezone-aware bar-open timestamp, OHLC, volume and source. Timestamps are normalized to UTC at ingestion. The ingestion layer must also validate exchange sessions, duplicate bars, missing intervals, stale data and instrument-master consistency before data is eligible for strategies or backtests.

## Adapter boundary
Each adapter resolves provider instrument keys, fetches or streams data where permitted, normalizes timestamps/intervals/prices/volumes, and reports source metadata and errors without leaking provider payloads into strategy code.

Dhan, Groww, Lemonn and INDmoney are candidate integrations because the user currently uses these apps. Their API availability, F&O coverage, historical-data access, streaming permissions and automated-order terms have not been verified. App availability does not imply API support. Verify official documentation and account eligibility before implementing an adapter.

## Initial implementation boundary
The Python engine currently defines validated Pydantic contracts only. It does not yet ingest, persist or serve market data. PostgreSQL schema and integration will be introduced in a later increment. Live order placement remains out of scope.
