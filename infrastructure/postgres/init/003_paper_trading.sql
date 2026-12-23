-- Persistent paper-trading ledger. This schema is isolated from live broker orders.
CREATE TABLE IF NOT EXISTS paper_accounts (
    account_id VARCHAR(64) PRIMARY KEY,
    starting_capital NUMERIC(20, 4) NOT NULL CHECK (starting_capital > 0),
    available_cash NUMERIC(20, 4) NOT NULL CHECK (available_cash >= 0),
    risk_percent NUMERIC(8, 4) NOT NULL DEFAULT 1 CHECK (risk_percent > 0 AND risk_percent <= 5),
    max_daily_loss_percent NUMERIC(8, 4) NOT NULL DEFAULT 3 CHECK (max_daily_loss_percent > 0 AND max_daily_loss_percent <= 10),
    max_total_open_risk_percent NUMERIC(8, 4) NOT NULL DEFAULT 3 CHECK (max_total_open_risk_percent > 0 AND max_total_open_risk_percent <= 10),
    max_capital_usage_percent NUMERIC(8, 4) NOT NULL DEFAULT 50 CHECK (max_capital_usage_percent > 0 AND max_capital_usage_percent <= 100),
    brokerage_per_order NUMERIC(18, 4) NOT NULL DEFAULT 20 CHECK (brokerage_per_order >= 0),
    exchange_transaction_rate NUMERIC(18, 10) NOT NULL DEFAULT 0 CHECK (exchange_transaction_rate >= 0),
    sebi_turnover_rate NUMERIC(18, 10) NOT NULL DEFAULT 0 CHECK (sebi_turnover_rate >= 0),
    stt_sell_rate NUMERIC(18, 10) NOT NULL DEFAULT 0 CHECK (stt_sell_rate >= 0),
    stamp_buy_rate NUMERIC(18, 10) NOT NULL DEFAULT 0 CHECK (stamp_buy_rate >= 0),
    gst_rate NUMERIC(18, 10) NOT NULL DEFAULT 0 CHECK (gst_rate >= 0),
    slippage_bps NUMERIC(8, 4) NOT NULL DEFAULT 5 CHECK (slippage_bps >= 0 AND slippage_bps <= 1000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS paper_orders (
    order_id UUID PRIMARY KEY,
    account_id VARCHAR(64) NOT NULL REFERENCES paper_accounts(account_id),
    client_order_id VARCHAR(100) NOT NULL,
    contract_id VARCHAR(100) NOT NULL REFERENCES instruments(instrument_id),
    position_id UUID,
    side VARCHAR(4) NOT NULL CHECK (side IN ('BUY', 'SELL')),
    lots INTEGER NOT NULL CHECK (lots > 0),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    stop_loss_price NUMERIC(18, 6),
    target_price NUMERIC(18, 6),
    status VARCHAR(12) NOT NULL CHECK (status IN ('PENDING', 'FILLED', 'REJECTED', 'CANCELLED')),
    rejection_reason VARCHAR(100),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    fill_timestamp TIMESTAMPTZ,
    fill_price NUMERIC(18, 6),
    UNIQUE (account_id, client_order_id)
);

CREATE INDEX IF NOT EXISTS idx_paper_orders_pending ON paper_orders (contract_id, requested_at) WHERE status = 'PENDING';
CREATE INDEX IF NOT EXISTS idx_paper_orders_account ON paper_orders (account_id, requested_at DESC);

CREATE TABLE IF NOT EXISTS paper_positions (
    position_id UUID PRIMARY KEY,
    account_id VARCHAR(64) NOT NULL REFERENCES paper_accounts(account_id),
    contract_id VARCHAR(100) NOT NULL REFERENCES instruments(instrument_id),
    entry_order_id UUID NOT NULL UNIQUE REFERENCES paper_orders(order_id),
    lots INTEGER NOT NULL CHECK (lots > 0),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    entry_price NUMERIC(18, 6) NOT NULL CHECK (entry_price > 0),
    stop_loss_price NUMERIC(18, 6) NOT NULL CHECK (stop_loss_price > 0),
    target_price NUMERIC(18, 6) NOT NULL CHECK (target_price > 0),
    open_risk NUMERIC(20, 4) NOT NULL CHECK (open_risk >= 0),
    entry_cost NUMERIC(20, 4) NOT NULL DEFAULT 0 CHECK (entry_cost >= 0),
    opened_at TIMESTAMPTZ NOT NULL,
    status VARCHAR(8) NOT NULL CHECK (status IN ('OPEN', 'CLOSED')),
    exit_price NUMERIC(18, 6),
    closed_at TIMESTAMPTZ,
    realized_pnl NUMERIC(20, 4)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_one_open_position_per_contract
    ON paper_positions (account_id, contract_id) WHERE status = 'OPEN';
CREATE INDEX IF NOT EXISTS idx_paper_positions_open ON paper_positions (account_id, opened_at) WHERE status = 'OPEN';

CREATE TABLE IF NOT EXISTS paper_trades (
    trade_id UUID PRIMARY KEY,
    account_id VARCHAR(64) NOT NULL REFERENCES paper_accounts(account_id),
    order_id UUID NOT NULL UNIQUE REFERENCES paper_orders(order_id),
    position_id UUID NOT NULL REFERENCES paper_positions(position_id),
    contract_id VARCHAR(100) NOT NULL REFERENCES instruments(instrument_id),
    side VARCHAR(4) NOT NULL CHECK (side IN ('BUY', 'SELL')),
    lots INTEGER NOT NULL CHECK (lots > 0),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    fill_price NUMERIC(18, 6) NOT NULL CHECK (fill_price > 0),
    costs NUMERIC(20, 4) NOT NULL DEFAULT 0 CHECK (costs >= 0),
    realized_pnl NUMERIC(20, 4),
    traded_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_paper_trades_account_time ON paper_trades (account_id, traded_at DESC);

-- Per-account candle watermark prevents duplicate and out-of-order processing.
CREATE TABLE IF NOT EXISTS paper_market_watermarks (
    account_id VARCHAR(64) NOT NULL REFERENCES paper_accounts(account_id),
    contract_id VARCHAR(100) NOT NULL REFERENCES instruments(instrument_id),
    interval VARCHAR(5) NOT NULL CHECK (interval IN ('1m', '3m', '5m', '15m', '30m', '1h', '1d')),
    last_candle_time TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (account_id, contract_id, interval)
);
