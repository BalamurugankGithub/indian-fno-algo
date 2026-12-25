-- Operator review queue for paper positions that remain open after contract expiry.
-- This records a required review; it never settles or closes a position.
CREATE TABLE IF NOT EXISTS paper_position_expiry_reviews (
    review_id BIGSERIAL PRIMARY KEY,
    position_id UUID NOT NULL UNIQUE REFERENCES paper_positions(position_id),
    account_id VARCHAR(64) NOT NULL REFERENCES paper_accounts(account_id),
    contract_id VARCHAR(100) NOT NULL REFERENCES instruments(instrument_id),
    expiry_date DATE NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'OPEN_REVIEW'
        CHECK (status IN ('OPEN_REVIEW', 'RESOLVED')),
    reason VARCHAR(40) NOT NULL DEFAULT 'POSITION_OPEN_AFTER_EXPIRY'
        CHECK (reason IN ('POSITION_OPEN_AFTER_EXPIRY')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    resolved_by VARCHAR(120),
    resolution_note VARCHAR(1000),
    CHECK (
        (status = 'OPEN_REVIEW' AND resolved_at IS NULL AND resolved_by IS NULL)
        OR
        (status = 'RESOLVED' AND resolved_at IS NOT NULL
            AND resolved_by IS NOT NULL AND length(btrim(resolved_by)) > 0)
    )
);
CREATE INDEX IF NOT EXISTS idx_paper_expiry_reviews_account_status
    ON paper_position_expiry_reviews (account_id, status, created_at DESC);
