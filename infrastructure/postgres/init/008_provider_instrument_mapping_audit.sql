-- Controlled operator review and immutable history for provider mapping verification.
ALTER TABLE provider_instrument_master_imports
    DROP CONSTRAINT IF EXISTS provider_instrument_master_imports_status_check;
ALTER TABLE provider_instrument_master_imports
    ADD CONSTRAINT provider_instrument_master_imports_status_check
    CHECK (status IN ('PENDING_REVIEW', 'REJECTED', 'SUPERSEDED', 'REVIEWED'));

CREATE TABLE IF NOT EXISTS provider_instrument_mapping_audit (
    audit_id BIGSERIAL PRIMARY KEY,
    provider_id VARCHAR(40) NOT NULL,
    instrument_id VARCHAR(100) NOT NULL,
    import_id UUID NOT NULL REFERENCES provider_instrument_master_imports(import_id),
    source_sha256 CHAR(64) NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    row_number INTEGER NOT NULL CHECK (row_number >= 2),
    action VARCHAR(16) NOT NULL CHECK (action IN ('VERIFIED', 'REVERIFIED', 'REVOKED')),
    reviewed_by VARCHAR(120) NOT NULL CHECK (length(btrim(reviewed_by)) > 0),
    rationale VARCHAR(1000) NOT NULL CHECK (length(btrim(rationale)) > 0),
    trust_status VARCHAR(40) NOT NULL,
    verification_method VARCHAR(40) NOT NULL,
    old_mapping JSONB,
    new_mapping JSONB,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_provider_mapping_audit_mapping_time
    ON provider_instrument_mapping_audit (provider_id, instrument_id, reviewed_at DESC);
CREATE INDEX IF NOT EXISTS idx_provider_mapping_audit_import
    ON provider_instrument_mapping_audit (import_id, row_number);
