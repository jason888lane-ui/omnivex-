-- OMNIVEX portfolio cash and position persistence migration.
-- Run after the tenant, portfolio, and market_data_bars tables exist.
ALTER TABLE portfolios
    ADD COLUMN IF NOT EXISTS cash_balance numeric(24, 8) NOT NULL DEFAULT 0
    CONSTRAINT ck_portfolio_cash_nonnegative CHECK (cash_balance >= 0);

CREATE TABLE IF NOT EXISTS portfolio_positions (
    id varchar(36) PRIMARY KEY,
    tenant_id varchar(36) NOT NULL,
    portfolio_id varchar(36) NOT NULL,
    symbol varchar(20) NOT NULL,
    quantity numeric(28, 10) NOT NULL CHECK (quantity > 0),
    average_cost numeric(24, 8) NOT NULL CHECK (average_cost > 0),
    currency varchar(3) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_position_tenant_portfolio
        FOREIGN KEY (tenant_id, portfolio_id)
        REFERENCES portfolios (tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT uq_portfolio_position_symbol
        UNIQUE (tenant_id, portfolio_id, symbol)
);

CREATE INDEX IF NOT EXISTS ix_positions_tenant_portfolio_symbol
    ON portfolio_positions (tenant_id, portfolio_id, symbol);

ALTER TABLE portfolio_positions ENABLE ROW LEVEL SECURITY;
ALTER TABLE portfolio_positions FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation_portfolio_positions ON portfolio_positions;
CREATE POLICY tenant_isolation_portfolio_positions ON portfolio_positions
    USING (tenant_id = current_setting('omnivex.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('omnivex.tenant_id', true));
