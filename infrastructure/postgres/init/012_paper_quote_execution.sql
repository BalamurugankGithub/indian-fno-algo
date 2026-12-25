-- Per-account opt-in and idempotency watermarks for quote-driven paper execution.
ALTER TABLE paper_accounts
    ADD COLUMN IF NOT EXISTS live_quote_enabled BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS paper_quote_watermarks (
    account_id VARCHAR(64) NOT NULL REFERENCES paper_accounts(account_id),
    contract_id VARCHAR(100) NOT NULL REFERENCES instruments(instrument_id),
    last_received_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (account_id, contract_id)
);
