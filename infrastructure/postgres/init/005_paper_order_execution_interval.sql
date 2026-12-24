-- Strategy-originated paper orders are bound to both the eligible timestamp and bar interval.
ALTER TABLE paper_orders
    ADD COLUMN IF NOT EXISTS execution_interval VARCHAR(5)
    CHECK (execution_interval IS NULL OR execution_interval IN ('1m', '3m', '5m', '15m', '30m', '1h', '1d'));

CREATE INDEX IF NOT EXISTS idx_paper_orders_scheduled_interval
    ON paper_orders (contract_id, execution_interval, execution_timestamp)
    WHERE status = 'PENDING' AND execution_timestamp IS NOT NULL;
