# DhanHQ market-data adapter readiness

## Decision

Dhan is the first candidate live market-data provider because it is already among the user's broker accounts. The rest of the platform remains broker-independent: canonical instrument IDs and candles are used outside the adapter.

## Subscription and eligibility

Dhan's official support page currently lists its Data API at ₹499 plus GST per month. It includes live WebSocket market prices and historical intraday data (up to five years). Trading APIs are listed separately as free. Subscription must be activated by the account holder in Dhan Web under Profile / DhanHQ Trading APIs. See [Dhan API plans](https://blog.dhan.co/support/platforms/dhanhq-api/what-are-the-available-api-subscription-plans-and-how-can-i-subscribe-to-them/) and [Dhan live-data access](https://dhan.co/support/platforms/dhanhq-api/how-can-i-access-live-market-data-through-dhan/).

The project currently has no active Data API subscription or credentials. Therefore:

- `DHAN_MARKET_DATA_ENABLED=false` by default.
- `DHAN_DATA_API_SUBSCRIBED=false` by default.
- No WebSocket connection is opened.
- No credentials are needed for development or CI.
- Provider status never returns credentials or token fragments.

## Configuration after subscription

Set these environment variables only after subscribing and generating an access token:

- `DHAN_MARKET_DATA_ENABLED=true`
- `DHAN_DATA_API_SUBSCRIBED=true`
- `DHAN_CLIENT_ID`
- `DHAN_ACCESS_TOKEN`

Do not put credentials in Git, Docker images, logs, screenshots, or issue descriptions. Use local environment variables or a secret manager. Access tokens must be rotated according to Dhan's current token policy.

## Provider instrument mapping

Canonical instrument IDs are not Dhan security IDs. The new `provider_instrument_mappings` table stores the mapping separately, including Dhan exchange segment and numeric security ID. Values must be imported from an authoritative, current Dhan instrument master and verified against the canonical contract master. No NIFTY or BANKNIFTY security ID is hard-coded or guessed.

## Feed protocol preparation

The adapter helper prepares the Dhan v2 WebSocket URL and subscription message only when configuration is ready. It validates supported exchange segments and numeric security IDs. Dhan v2 subscription request codes used by the helper are ticker (15), quote (17), and full (21). Subscription batches must respect the provider's current documented message limits.

The pure binary packet decoder for Dhan v2 ticker, quote and full packets is implemented and covered by synthetic unit fixtures. It resolves provider identifiers through an explicit mapping and emits canonical `MarketTick` objects. The live runtime subscribes in Full mode (request code 21), which is required for the five-level depth payload parsed by the adapter. The feed is event/snapshot based; do not assume that every exchange trade produces a separate tick.

## Safety

This adapter is market-data-only. It has no order-placement code. The separate paper-trading engine remains the only execution simulator. Live order execution remains disabled.


## Protocol references

- [DhanHQ live market feed guide](https://docs.dhanhq.co/api/v2/guides/live-market-feed)
- [DhanHQ official Python SDK market-feed implementation](https://github.com/dhan-oss/DhanHQ-py/blob/main/src/dhanhq/marketfeed.py)


## Live feed runtime

The runtime uses the official stable DhanHQ Python SDK (pinned to 2.3.0) for
WebSocket connection, subscription batching and reconnect handling. The adapter
overrides the SDK's packet conversion to retain raw binary frames, then sends
them through the existing pure parser, verified-mapping resolver and tick
quality gate. It subscribes to Full packets for active canonical NIFTY and BANKNIFTY
instruments only. It exposes two independent bounded queues: one for canonical
ticks used by candle aggregation, and one for two-sided top-of-book quotes
with positive bid/ask quantities for future paper-execution consumers. Queue
overflow is counted rather than blocking the feed. Provider `timestamp` is the
last-trade time (LTT); local `received_at` is tracked separately so an old LTT
does not make a newly received order-book snapshot appear stale. The candle
worker does not create new candles from LTT values older than ten seconds.

The runtime is disabled by default and requires all of:

- `DHAN_MARKET_DATA_ENABLED=true`
- `DHAN_DATA_API_SUBSCRIBED=true`
- `DHAN_MARKET_FEED_AUTO_START=true`
- `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`
- At least one active, operator-verified provider-to-canonical mapping

The application reports feed readiness, connection state, subscription count,
accepted/rejected packets and last error without exposing credentials. Shutdown
closes the WebSocket and joins its worker thread. Live data has not been tested because the account holder's Data API subscription
and credentials are not yet configured. An optional paper-only quote worker can consume the independent quote queue
when `DHAN_PAPER_QUOTE_EXECUTION_AUTO_START=true`; it processes only accounts
whose `live_quote_enabled` flag was explicitly enabled. The worker is off by
default and exposes non-secret processing counters in provider status.
