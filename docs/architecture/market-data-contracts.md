# Broker-neutral market-data contracts

## Purpose

The platform uses canonical instrument and candle models. Provider-specific names, instrument tokens, authentication and API payloads must stay inside each broker or data-vendor adapter. Strategies consume only canonical `instrument_id` values and normalized candles.

## Canonical instrument

`instrument_id` is the platform's stable identity, not a broker token. Each adapter maintains a mapping from its provider instrument key to this ID. The instrument master captures exchange, segment, type, symbol, expiry, strike, option side, lot size and tick size. Option contracts must include expiry, strike and CE/PE; futures must include expiry.

## Canonical candle

A candle contains `instrument_id`, interval, timezone-aware bar-open timestamp, OHLC, volume and source. Timestamps are normalized to UTC at ingestion. The market-data ingestion layer must additionally validate exchange sessions, duplicate bars, missing intervals, stale data and instrument-master consistency before data is eligible for a strategy or backtest.

## Provider adapter boundary

Each future adapter implements the same conceptual operations:

- Resolve provider instrument keys to canonical instrument IDs.
- Fetch or stream market data where the provider permits it.
- Normalize provider timestamps, intervals, prices and volumes.
- Report provider/data-source metadata and errors without leaking provider payloads into strategy code.

Dhan, Groww, Lemonn and INDmoney are candidate integrations because the user currently uses these apps. Their API availability, F&O coverage, historical-data access, streaming permissions and automated-order terms have not yet been verified. Do not infer API support from app availability. Add an adapter only after official documentation and account eligibility are checked.

## Initial implementation boundary

The Python engine currently defines validated Pydantic contracts only. It does not yet ingest, persist or serve live/historical market data. PostgreSQL schema and integration will be introduced in the next increment. Live order placement remains out of scope.
