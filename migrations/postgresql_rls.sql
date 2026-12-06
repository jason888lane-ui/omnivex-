-- OMNIVEX PostgreSQL row-level security baseline.
-- Apply after migrations 0001_initial_schema.sql, 0002_market_data_bars.sql, and 0003_portfolio_positions.sql.
-- The application must set this transaction-local variable from verified membership:
--   SELECT set_config('omnivex.tenant_id', :tenant_id, true);
-- Never set it from an untrusted request field.
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE portfolios ENABLE ROW LEVEL SECURITY;
ALTER TABLE portfolio_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_data_bars ENABLE ROW LEVEL SECURITY;
ALTER TABLE portfolio_positions ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
ALTER TABLE memberships FORCE ROW LEVEL SECURITY;
ALTER TABLE portfolios FORCE ROW LEVEL SECURITY;
ALTER TABLE portfolio_snapshots FORCE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;
ALTER TABLE market_data_bars FORCE ROW LEVEL SECURITY;
ALTER TABLE portfolio_positions FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_tenants ON tenants
  USING (id = current_setting('omnivex.tenant_id', true))
  WITH CHECK (id = current_setting('omnivex.tenant_id', true));

CREATE POLICY tenant_isolation_memberships ON memberships
  USING (tenant_id = current_setting('omnivex.tenant_id', true))
  WITH CHECK (tenant_id = current_setting('omnivex.tenant_id', true));

CREATE POLICY tenant_isolation_portfolios ON portfolios
  USING (tenant_id = current_setting('omnivex.tenant_id', true))
  WITH CHECK (tenant_id = current_setting('omnivex.tenant_id', true));

CREATE POLICY tenant_isolation_snapshots ON portfolio_snapshots
  USING (tenant_id = current_setting('omnivex.tenant_id', true))
  WITH CHECK (tenant_id = current_setting('omnivex.tenant_id', true));

CREATE POLICY tenant_isolation_audit ON audit_events
  USING (tenant_id = current_setting('omnivex.tenant_id', true))
  WITH CHECK (tenant_id = current_setting('omnivex.tenant_id', true));

DROP POLICY IF EXISTS tenant_isolation_market_data_bars ON market_data_bars;
CREATE POLICY tenant_isolation_market_data_bars ON market_data_bars
  USING (tenant_id = current_setting('omnivex.tenant_id', true))
  WITH CHECK (tenant_id = current_setting('omnivex.tenant_id', true));

DROP POLICY IF EXISTS tenant_isolation_portfolio_positions ON portfolio_positions;
CREATE POLICY tenant_isolation_portfolio_positions ON portfolio_positions
  USING (tenant_id = current_setting('omnivex.tenant_id', true))
  WITH CHECK (tenant_id = current_setting('omnivex.tenant_id', true));

-- Audit events and market-data observations are append-only for the application role.
CREATE OR REPLACE FUNCTION omnivex_reject_audit_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_events are append-only';
END;
$$;

DROP TRIGGER IF EXISTS omnivex_audit_no_update ON audit_events;
CREATE TRIGGER omnivex_audit_no_update
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION omnivex_reject_audit_mutation();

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
