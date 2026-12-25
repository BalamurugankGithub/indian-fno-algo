-- Auditable lifecycle state changes for canonical derivative contracts.
-- Audit rows are intentionally not FK-cascaded so the event history survives
-- any future archival of canonical instrument rows.
CREATE TABLE IF NOT EXISTS instrument_lifecycle_audit (
    audit_id BIGSERIAL PRIMARY KEY,
    instrument_id VARCHAR(100) NOT NULL,
    action VARCHAR(20) NOT NULL CHECK (action IN ('DEACTIVATED', 'REACTIVATED')),
    reason VARCHAR(40) NOT NULL CHECK (reason IN ('CONTRACT_EXPIRED', 'CONTRACT_MASTER_CORRECTION')),
    as_of_date DATE NOT NULL,
    performed_by VARCHAR(120) NOT NULL,
    previous_state JSONB NOT NULL,
    new_state JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_instrument_lifecycle_audit_instrument_time
    ON instrument_lifecycle_audit (instrument_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_instrument_lifecycle_audit_action_date
    ON instrument_lifecycle_audit (action, as_of_date DESC);
