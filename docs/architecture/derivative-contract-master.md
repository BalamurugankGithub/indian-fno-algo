# Derivative contract master

The initial enabled underlyings are NIFTY and BANKNIFTY on NSE. SENSEX remains
disabled until its universe configuration is deliberately changed. Contract
rows are supplied by an authorized exchange or market-data provider; the
application does not invent expiry dates, trading symbols, strike grids, lot
sizes or tick sizes.

## Canonical CSV

The canonical contract CSV upload remains available for controlled registration. Contract metadata used by the application must originate from Dhan; the retired NSE-specific raw contract-master importer is not part of this workflow.

The contract-master upload uses these exact columns:

`instrument_id,exchange,segment,instrument_type,trading_symbol,underlying_symbol,expiry_date,strike_price,option_type,lot_size,tick_size,is_active`

- `instrument_id` is a stable internal canonical identifier and must be unique.
- Derivative rows use `segment=DERIVATIVES` and `instrument_type=FUTURE|OPTION`.
- Options require expiry, positive strike and CE/PE; futures require expiry.
- All derivatives require positive lot size and tick size.
- Underlying must be enabled and its exchange must match universe configuration.
- `is_active=true` registers/activates a contract; `false` deactivates that exact
  canonical ID so it is excluded from lookup and future candle imports.
- Contracts omitted from an uploaded file are not automatically deactivated;
  send explicit inactive rows for contracts that should be retired.
- Refresh contract metadata from Dhan's instrument master and retain its source,
  retrieval timestamp and checksum in the provider-master import records.

## API

`POST /api/v1/contracts/import/validate` validates a CSV without database writes.
`POST /api/v1/contracts/import` validates the complete file and upserts it in
one PostgreSQL transaction.
`GET /api/v1/contracts` filters registered active contracts by underlying,
expiry, instrument type, option type and exact strike price. For example,
`?underlying=NIFTY&expiry=2027-01-28&instrument_type=OPTION&option_type=CE&strike_price=25000`.
Exact canonical instrument IDs are returned; the platform never guesses a
missing contract.

Synthetic contract fixtures in automated tests are not market data and must
not be used for trading or performance claims. Contract candles can be imported
through the existing canonical candle CSV endpoint only after their contracts
are registered. Live order execution remains disabled.
