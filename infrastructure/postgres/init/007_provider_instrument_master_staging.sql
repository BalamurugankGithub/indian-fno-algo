-- Instrument-master uploads are evidence candidates, never verified mappings.
-- Only a separately controlled verification process may promote mappings.
CREATE TABLE IF NOT EXISTS provider_instrument_master_imports (
    import_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id VARCHAR(40) NOT NULL,
    source_label VARCHAR(200) NOT NULL,
    source_uri TEXT,
    source_sha256 CHAR(64) NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    imported_by VARCHAR(120) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK (status IN ('PENDING_REVIEW', 'REJECTED', 'SUPERSEDED')),
    total_rows INTEGER NOT NULL CHECK (total_rows >= 0),
    accepted_rows INTEGER NOT NULL CHECK (accepted_rows >= 0),
    rejected_rows INTEGER NOT NULL CHECK (rejected_rows >= 0),
    CHECK (accepted_rows + rejected_rows = total_rows),
    CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (length(btrim(provider_id)) > 0),
    CHECK (length(btrim(source_label)) > 0),
    CHECK (length(btrim(imported_by)) > 0)
);
CREATE INDEX IF NOT EXISTS idx_provider_master_imports_provider_time
    ON provider_instrument_master_imports (provider_id, imported_at DESC);

CREATE TABLE IF NOT EXISTS provider_instrument_master_rows (
    import_id UUID NOT NULL REFERENCES provider_instrument_master_imports(import_id) ON DELETE CASCADE,
    row_number INTEGER NOT NULL CHECK (row_number >= 2),
    exchange_segment VARCHAR(30) NOT NULL,
    provider_security_id VARCHAR(80) NOT NULL,
    trading_symbol VARCHAR(100) NOT NULL,
    underlying_symbol VARCHAR(100),
    expiry_date DATE,
    strike_price NUMERIC(18, 4),
    option_type VARCHAR(2) CHECK (option_type IS NULL OR option_type IN ('CE', 'PE')),
    lot_size INTEGER CHECK (lot_size IS NULL OR lot_size > 0),
    tick_size NUMERIC(18, 6) CHECK (tick_size IS NULL OR tick_size > 0),
    raw_record JSONB NOT NULL,
    PRIMARY KEY (import_id, row_number),
    CHECK (length(btrim(exchange_segment)) > 0),
    CHECK (length(btrim(provider_security_id)) > 0),
    CHECK (length(btrim(trading_symbol)) > 0)
);
CREATE INDEX IF NOT EXISTS idx_provider_master_rows_token
    ON provider_instrument_master_rows (exchange_segment, provider_security_id);
