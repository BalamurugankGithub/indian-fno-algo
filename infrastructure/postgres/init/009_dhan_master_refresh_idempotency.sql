-- Dhan public master refreshes are content-idempotent.
-- The same official file is staged only once; later checks reuse its evidence.
CREATE UNIQUE INDEX IF NOT EXISTS uq_dhan_master_import_source_fingerprint
    ON provider_instrument_master_imports (provider_id, source_sha256)
    WHERE provider_id = 'DHAN';
