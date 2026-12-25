-- Audit explicit per-account quote execution enable/disable decisions.
CREATE TABLE IF NOT EXISTS paper_quote_execution_audit (
    audit_id UUID PRIMARY KEY,
    account_id VARCHAR(64) NOT NULL REFERENCES paper_accounts(account_id),
    live_quote_enabled BOOLEAN NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_paper_quote_execution_audit_account_time
    ON paper_quote_execution_audit (account_id, changed_at DESC);
