# Market-data provider pipeline

## Purpose

The application consumes canonical candles rather than broker-specific payloads. Provider adapters are isolated under `app/providers` and implement the `MarketDataProvider` protocol. An adapter must normalize provider symbols, timestamps, intervals, OHLCV values and source metadata into the shared `Candle` contract before data reaches strategies, backtests or paper trading.

## Current implementation

- `MarketDataProvider` defines the provider identity and chronological candle iterator.
- `PostgresCandleReplayProvider` is the first adapter. It replays previously validated candles from PostgreSQL in ascending timestamp order.
- `POST /api/v1/market-data/replay/paper` sends each replayed candle through the existing paper-trading repository for the selected account.
- The paper repository enforces its account/contract/interval watermark and processes risk checks, queued fills and protective exits.
- The endpoint returns `PAPER_ONLY` and never calls a broker or places a live order.
- Provider instrument mappings can be stored as candidates, but the repository does not let ordinary callers mark them verified. Unverified mappings cannot resolve feed events.

## API request

```json
{
  "account_id": "research-account",
  "instrument_id": "NSE:NIFTY:INDEX",
  "interval": "5m",
  "start": "2026-01-05T09:15:00+05:30",
  "end": "2026-01-05T15:30:00+05:30",
  "limit": 50000
}
```

The time range is start-inclusive and end-exclusive. Both timestamps must include timezone offsets. Only enabled and registered instruments are accepted. The selected paper account must already exist. Replaying the same candles is not a reset operation: duplicate and out-of-order candles are rejected by the paper-trading watermark.

## Adding a live provider later

A future Dhan or other authorized provider adapter must:

1. Verify official API eligibility, market-data subscription, F&O coverage, rate limits and terms before implementation.
2. Keep credentials in environment/secret storage; never commit tokens.
3. Map provider instrument tokens to canonical registered instrument IDs using an authoritative instrument master. Only a trusted ingestion/verification workflow may set `verified_at`; API callers and ordinary candidate-mapping writes must not be able to assert verification.
4. Normalize exchange timestamps to timezone-aware UTC and validate tick/candle quality.
5. Handle reconnects, stale feeds, sequence gaps, duplicate messages and subscription limits.
6. Emit only canonical market-data contracts. Strategies must not import provider SDKs or reference provider token formats.

The current adapter is historical replay only. It is not a websocket client, does not fetch current market prices and does not establish broker connectivity.

## Safety boundary

The replay endpoint can advance paper accounts only. Live execution remains unimplemented and disabled. Historical replay is only as reliable as the imported data and does not imply that a strategy is profitable.
