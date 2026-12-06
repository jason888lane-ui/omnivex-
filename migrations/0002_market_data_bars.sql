-- OMNIVEX market-data persistence migration.
-- Run after tenants and memberships exist. Application data is tenant-isolated.
CREATE TABLE IF NOT EXISTS market_data_bars (
    id varchar(36) PRIMARY KEY,
    tenant_id varchar(36) NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source_id varchar(120) NOT NULL,
    source_version varchar(80) NOT NULL,
    symbol varchar(20) NOT NULL,
    interval varchar(4) NOT NULL,
    currency varchar(3) NOT NULL,
    adjustment_basis varchar(32) NOT NULL,
    observed_at timestamptz NOT NULL,
    open numeric(24, 8) NOT NULL CHECK (open > 0),
    high numeric(24, 8) NOT NULL CHECK (high > 0),
    low numeric(24, 8) NOT NULL CHECK (low > 0),
    close numeric(24, 8) NOT NULL CHECK (close > 0),
    volume numeric(28, 8) NOT NULL CHECK (volume >= 0),
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_market_bar_source_observation
        UNIQUE (tenant_id, source_id, symbol, interval, observed_at, adjustment_basis),
    CONSTRAINT ck_market_bar_ohlc_range
        CHECK (high >= open AND high >= low AND high >= close
               AND low <= open AND low <= close),
    CONSTRAINT ck_market_bar_interval
        CHECK (interval IN ('1m', '5m', '15m', '30m', '1h', '4h', '1d', '1w', '1mo')),
    CONSTRAINT ck_market_bar_adjustment_basis
        CHECK (adjustment_basis IN ('raw', 'split_adjusted', 'dividend_adjusted', 'total_return_adjusted', 'split_and_dividend_adjusted'))
);

CREATE INDEX IF NOT EXISTS ix_market_bars_tenant_symbol_time
    ON market_data_bars (tenant_id, symbol, interval, observed_at);

ALTER TABLE market_data_bars ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_data_bars FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation_market_data_bars ON market_data_bars;
CREATE POLICY tenant_isolation_market_data_bars ON market_data_bars
    USING (tenant_id = current_setting('omnivex.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('omnivex.tenant_id', true));

CREATE OR REPLACE FUNCTION omnivex_reject_market_data_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'market_data_bars are immutable';
END;
$$;

DROP TRIGGER IF EXISTS omnivex_market_data_no_update ON market_data_bars;
CREATE TRIGGER omnivex_market_data_no_update
BEFORE UPDATE OR DELETE ON market_data_bars
FOR EACH ROW EXECUTE FUNCTION omnivex_reject_market_data_mutation();
