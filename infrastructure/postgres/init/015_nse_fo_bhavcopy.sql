-- Daily NSE F&O EOD BhavCopy is separate from intraday candles/ticks.
-- Exchange FinInstrmId is scoped to a trading date, never a permanent instrument key.
CREATE TABLE IF NOT EXISTS nse_fo_bhavcopy_imports (
    import_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_file_name VARCHAR(255) NOT NULL,
    source_sha256 CHAR(64) NOT NULL UNIQUE,
    imported_by VARCHAR(100) NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    trading_date DATE NOT NULL,
    total_rows INTEGER NOT NULL CHECK (total_rows > 0),
    contract_master_import_id UUID REFERENCES nse_fo_contract_master_imports(import_id) ON DELETE RESTRICT
);
CREATE TABLE IF NOT EXISTS nse_fo_bhavcopy_rows (
    import_id UUID NOT NULL REFERENCES nse_fo_bhavcopy_imports(import_id) ON DELETE RESTRICT,
    trading_date DATE NOT NULL,
    exchange_instrument_id BIGINT NOT NULL,
    source_row_number INTEGER NOT NULL CHECK (source_row_number >= 2),
    same_day_master_match BOOLEAN NOT NULL DEFAULT FALSE,
    raw_record JSONB NOT NULL,
    PRIMARY KEY (import_id, exchange_instrument_id),
    UNIQUE (import_id, source_row_number)
);
CREATE INDEX IF NOT EXISTS idx_nse_fo_bhavcopy_date_symbol
    ON nse_fo_bhavcopy_rows (trading_date, (raw_record->>'TckrSymb'));
CREATE INDEX IF NOT EXISTS idx_nse_fo_bhavcopy_import
    ON nse_fo_bhavcopy_rows (import_id);
CREATE INDEX IF NOT EXISTS idx_nse_fo_bhavcopy_date_instrument
    ON nse_fo_bhavcopy_rows (trading_date, exchange_instrument_id);
