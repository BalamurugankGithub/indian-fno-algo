-- Auditable raw staging for the NSE F&O contract master.
-- This does not activate canonical contracts or create provider mappings.
CREATE TABLE IF NOT EXISTS nse_fo_contract_master_imports (
    import_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_file_name VARCHAR(255) NOT NULL,
    source_sha256 CHAR(64) NOT NULL UNIQUE,
    header_sha256 CHAR(64) NOT NULL,
    imported_by VARCHAR(100) NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status VARCHAR(24) NOT NULL DEFAULT 'STAGED'
        CHECK (status IN ('STAGED', 'REVIEWED', 'REJECTED')),
    total_rows INTEGER NOT NULL CHECK (total_rows >= 0),
    accepted_rows INTEGER NOT NULL CHECK (accepted_rows >= 0),
    rejected_rows INTEGER NOT NULL CHECK (rejected_rows >= 0),
    supported_rows INTEGER NOT NULL CHECK (supported_rows >= 0),
    unsupported_underlying_rows INTEGER NOT NULL CHECK (unsupported_underlying_rows >= 0)
);
CREATE TABLE IF NOT EXISTS nse_fo_contract_master_rows (
    import_id UUID NOT NULL REFERENCES nse_fo_contract_master_imports(import_id) ON DELETE RESTRICT,
    source_row_number INTEGER NOT NULL CHECK (source_row_number >= 2),
    source_instrument_id BIGINT NOT NULL,
    underlying_symbol VARCHAR(100),
    is_in_initial_universe BOOLEAN NOT NULL DEFAULT FALSE,
    normalized_record JSONB,
    raw_record JSONB NOT NULL,
    PRIMARY KEY (import_id, source_row_number),
    UNIQUE (import_id, source_instrument_id)
);
CREATE INDEX IF NOT EXISTS idx_nse_fo_contract_rows_source_id
    ON nse_fo_contract_master_rows (source_instrument_id);
CREATE INDEX IF NOT EXISTS idx_nse_fo_contract_rows_underlying
    ON nse_fo_contract_master_rows (underlying_symbol, is_in_initial_universe);
