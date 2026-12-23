-- Provider identifiers are kept separate from canonical instrument identity.
CREATE TABLE IF NOT EXISTS provider_instrument_mappings (
    provider_id VARCHAR(40) NOT NULL,
    instrument_id VARCHAR(100) NOT NULL REFERENCES instruments(instrument_id) ON DELETE CASCADE,
    exchange_segment VARCHAR(30) NOT NULL,
    provider_security_id VARCHAR(40) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    verified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (provider_id, instrument_id),
    UNIQUE (provider_id, exchange_segment, provider_security_id),
    CHECK (provider_id IN ('DHAN', 'GROWW')),
    CHECK (provider_security_id ~ '^[0-9]+$')
);
CREATE INDEX IF NOT EXISTS idx_provider_mappings_instrument
    ON provider_instrument_mappings (instrument_id) WHERE is_active = TRUE;
