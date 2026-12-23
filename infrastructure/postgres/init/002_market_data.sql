-- Canonical, provider-neutral market-data storage foundation.
CREATE TABLE IF NOT EXISTS instruments (
    instrument_id       VARCHAR(100) PRIMARY KEY,
    exchange            VARCHAR(10) NOT NULL,
    segment             VARCHAR(20) NOT NULL,
    instrument_type     VARCHAR(20) NOT NULL,
    trading_symbol      VARCHAR(100) NOT NULL,
    underlying_symbol   VARCHAR(100),
    expiry_date         DATE,
    strike_price        NUMERIC(18, 4),
    option_type         VARCHAR(2),
    lot_size            INTEGER,
    tick_size           NUMERIC(18, 6) NOT NULL CHECK (tick_size > 0),
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (segment IN ('EQUITY', 'DERIVATIVES')),
    CHECK (instrument_type IN ('INDEX', 'EQUITY', 'FUTURE', 'OPTION')),
    CHECK (option_type IS NULL OR option_type IN ('CE', 'PE')),
    CHECK (lot_size IS NULL OR lot_size > 0),
    CHECK (instrument_type <> 'OPTION' OR
           (expiry_date IS NOT NULL AND strike_price > 0 AND option_type IS NOT NULL)),
    CHECK (instrument_type <> 'FUTURE' OR expiry_date IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_instruments_symbol ON instruments (trading_symbol);
CREATE INDEX IF NOT EXISTS idx_instruments_underlying_expiry
    ON instruments (underlying_symbol, expiry_date) WHERE is_active = TRUE;

CREATE TABLE IF NOT EXISTS candles (
    instrument_id       VARCHAR(100) NOT NULL REFERENCES instruments(instrument_id),
    interval            VARCHAR(5) NOT NULL,
    candle_time         TIMESTAMPTZ NOT NULL,
    open                NUMERIC(18, 6) NOT NULL CHECK (open >= 0),
    high                NUMERIC(18, 6) NOT NULL CHECK (high >= 0),
    low                 NUMERIC(18, 6) NOT NULL CHECK (low >= 0),
    close               NUMERIC(18, 6) NOT NULL CHECK (close >= 0),
    volume              BIGINT NOT NULL CHECK (volume >= 0),
    source              VARCHAR(30) NOT NULL,
    ingested_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (instrument_id, interval, candle_time),
    CHECK (interval IN ('1m', '3m', '5m', '15m', '30m', '1h', '1d')),
    CHECK (source IN ('BROKER', 'MARKET_DATA_VENDOR', 'FILE_IMPORT', 'SIMULATED')),
    CHECK (high >= GREATEST(open, close, low)),
    CHECK (low <= LEAST(open, close, high))
);

CREATE INDEX IF NOT EXISTS idx_candles_time_range
    ON candles (interval, candle_time DESC);
