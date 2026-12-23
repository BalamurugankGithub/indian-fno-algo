# Configurable instrument universe

The supported underlying universe is configuration-driven in `apps/trading-engine/config/instrument-universe.json`. Strategies must not hard-code an allow-list of index symbols.

## Initial configuration

| Underlying | Exchange | Initial state |
|---|---|---|
| NIFTY | NSE | Enabled |
| BANKNIFTY | NSE | Enabled |
| SENSEX | BSE | Disabled (future expansion) |

The schema records the exchange, enabled flag, supported segments and instrument types. The Python loader validates the JSON against typed Pydantic models. Canonical instrument contracts support both NSE and BSE.

## Adding an underlying

1. Confirm the exchange, derivative segment, contract specifications and current instrument master from authoritative exchange/provider data.
2. Add an entry to the JSON universe configuration and set `enabled` only when the data pipeline supports it.
3. Import and validate its actual futures/options contracts, lot sizes, tick sizes and expiries. Do not hard-code these values because contract specifications can change.
4. Run universe, ingestion, strategy and backtest tests for that exchange and underlying.
5. Enable it in paper trading only after data quality and risk checks pass.

Enabling a symbol in this configuration does not itself create a broker connection, fetch data, or authorize order placement. Provider-specific instrument tokens remain in adapter mappings. Strategies continue to consume canonical instrument IDs.
