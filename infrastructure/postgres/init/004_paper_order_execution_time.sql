-- Strategy-originated paper orders may be bound to one exact eligible contract candle.
-- NULL preserves the existing manual "next processed candle" behavior.
ALTER TABLE paper_orders
    ADD COLUMN IF NOT EXISTS execution_timestamp TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_paper_orders_scheduled_pending
    ON paper_orders (contract_id, execution_timestamp)
    WHERE status = 'PENDING' AND execution_timestamp IS NOT NULL;
