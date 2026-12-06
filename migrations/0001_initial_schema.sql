-- OMNIVEX initial PostgreSQL schema.
-- Apply once to a new database before 0002_market_data_bars.sql and
-- 0003_portfolio_positions.sql. Apply postgresql_rls.sql after all tables exist.

CREATE TABLE IF NOT EXISTS tenants (
    id varchar(36) PRIMARY KEY,
    name varchar(120) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS memberships (
    id varchar(36) PRIMARY KEY,
    tenant_id varchar(36) NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    subject varchar(256) NOT NULL,
    role varchar(32) NOT NULL DEFAULT 'member',
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_membership_tenant_subject UNIQUE (tenant_id, subject)
);
CREATE INDEX IF NOT EXISTS ix_memberships_subject_active
    ON memberships (subject, active);

CREATE TABLE IF NOT EXISTS portfolios (
    id varchar(36) PRIMARY KEY,
    tenant_id varchar(36) NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name varchar(120) NOT NULL,
    base_currency varchar(3) NOT NULL DEFAULT 'USD',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_portfolio_tenant_id UNIQUE (tenant_id, id)
);
CREATE INDEX IF NOT EXISTS ix_portfolios_tenant_created
    ON portfolios (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id varchar(36) PRIMARY KEY,
    tenant_id varchar(36) NOT NULL,
    portfolio_id varchar(36) NOT NULL,
    net_asset_value numeric(24, 8) NOT NULL,
    peak_value numeric(24, 8) NOT NULL,
    cash_value numeric(24, 8) NOT NULL,
    holdings jsonb NOT NULL DEFAULT '{}'::jsonb,
    captured_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_snapshot_tenant_portfolio
        FOREIGN KEY (tenant_id, portfolio_id)
        REFERENCES portfolios (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_snapshots_tenant_portfolio_time
    ON portfolio_snapshots (tenant_id, portfolio_id, captured_at);

CREATE TABLE IF NOT EXISTS audit_events (
    id varchar(36) PRIMARY KEY,
    tenant_id varchar(36) NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    actor_subject varchar(256) NOT NULL,
    action varchar(80) NOT NULL,
    resource_type varchar(80) NOT NULL,
    resource_id varchar(128) NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_audit_tenant_created
    ON audit_events (tenant_id, created_at);
CREATE INDEX IF NOT EXISTS ix_audit_tenant_resource
    ON audit_events (tenant_id, resource_type, resource_id);
