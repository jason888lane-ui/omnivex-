import pytest
from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from omnivex.api import app
from omnivex.auth import Principal, get_current_principal
from omnivex.database import get_session
from omnivex.db_models import Base, Membership, Tenant

client = TestClient(app)


def install_test_database():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    def override_session():
        with factory() as session:
            yield session
    app.dependency_overrides[get_session] = override_session
    return factory


def install_principal(subject="user-123", tenant_id="tenant-alpha"):
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        subject=subject, tenant_id=tenant_id, issuer="https://issuer.example"
    )


def seed_membership(factory, tenant_id="tenant-alpha", subject="user-123", active=True):
    with factory() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(Tenant(id=tenant_id, name=tenant_id))
        session.add(Membership(
            tenant_id=tenant_id, subject=subject, role="member", active=active
        ))
        session.commit()


def clear_overrides():
    app.dependency_overrides.clear()


def market_data_payload():
    return {
        "source_id": "external-feed",
        "source_version": "v1",
        "bars": [{
            "symbol": "SPY",
            "timestamp": "2026-12-06T14:00:00Z",
            "interval": "1d",
            "currency": "USD",
            "adjustment": "split_adjusted",
            "open": 100,
            "high": 105,
            "low": 99,
            "close": 103,
            "volume": 1000
        }]
    }


def test_health_reports_execution_disabled():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["execution"] == "disabled"


def test_strategy_endpoint_returns_separate_agents():
    response = client.get("/strategies")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"aggressive", "passive"}
    assert body["aggressive"]["strategy"] == "aggressive"
    assert body["passive"]["strategy"] == "passive"


def test_private_identity_endpoint_requires_bearer_token():
    response = client.get("/v1/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_private_endpoint_rejects_missing_membership():
    install_test_database()
    install_principal()
    try:
        response = client.get("/v1/me")
        assert response.status_code == 403
        assert response.json()["detail"] == "Active tenant membership required"
    finally:
        clear_overrides()


def test_verified_active_membership_authorizes_private_identity():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.get("/v1/me")
        assert response.status_code == 200
        assert response.json() == {"subject": "user-123", "tenant_id": "tenant-alpha"}
    finally:
        clear_overrides()


def test_portfolio_create_list_and_audit_are_tenant_scoped():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        created = client.post("/v1/portfolios", json={"name": "Core", "base_currency": "usd"})
        assert created.status_code == 201
        assert created.json()["base_currency"] == "USD"
        portfolio_id = created.json()["id"]

        listed = client.get("/v1/portfolios")
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()] == [portfolio_id]

        audit = client.get("/v1/audit")
        assert audit.status_code == 200
        assert len(audit.json()) == 1
        assert audit.json()[0]["action"] == "portfolio.created"
    finally:
        clear_overrides()


def test_portfolio_data_is_not_visible_to_other_tenant():
    factory = install_test_database()
    seed_membership(factory, tenant_id="tenant-alpha", subject="alice")
    seed_membership(factory, tenant_id="tenant-beta", subject="bob")
    install_principal(subject="alice", tenant_id="tenant-alpha")
    try:
        created = client.post("/v1/portfolios", json={"name": "Private"})
        assert created.status_code == 201
        app.dependency_overrides[get_current_principal] = lambda: Principal(
            subject="bob", tenant_id="tenant-beta", issuer="https://issuer.example"
        )
        assert client.get("/v1/portfolios").json() == []
        assert client.get("/v1/audit").json() == []
    finally:
        clear_overrides()


def test_inactive_membership_is_denied():
    factory = install_test_database()
    seed_membership(factory, active=False)
    install_principal()
    try:
        response = client.get("/v1/me")
        assert response.status_code == 403
    finally:
        clear_overrides()


def test_risk_evaluation_requires_authentication():
    response = client.post(
        "/v1/risk/evaluate?strategy=passive",
        json={
            "portfolio_id": "test",
            "net_asset_value": 100000,
            "peak_value": 100000,
            "cash_value": 10000,
            "holdings": {"broad_equity": 90000},
        },
    )
    assert response.status_code == 401


def test_risk_evaluation_requires_active_membership():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post(
            "/v1/risk/evaluate?strategy=passive",
            json={
                "portfolio_id": "portfolio-alpha",
                "net_asset_value": 100000,
                "peak_value": 100000,
                "cash_value": 10000,
                "holdings": {"broad_equity": 90000},
            },
        )
        assert response.status_code == 200
        assert response.json()["tenant_id"] == "tenant-alpha"
        assert response.json()["execution"] == "disabled"
    finally:
        clear_overrides()


def test_unknown_strategy_is_rejected_after_authorization():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post(
            "/v1/risk/evaluate?strategy=untrusted",
            json={
                "portfolio_id": "test",
                "net_asset_value": 100000,
                "peak_value": 100000,
                "cash_value": 10000,
                "holdings": {"broad_equity": 90000},
            },
        )
        assert response.status_code == 422
    finally:
        clear_overrides()


def test_audit_limit_is_validated():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        assert client.get("/v1/audit?limit=999").status_code == 422
    finally:
        clear_overrides()


def test_historical_analytics_requires_authentication():
    response = client.post(
        "/v1/analytics/historical",
        json={"prices": {"AAA": [100, 101, 102]}, "weights": {"AAA": 1.0}},
    )
    assert response.status_code == 401


def test_historical_analytics_requires_active_membership_and_returns_metrics():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post(
            "/v1/analytics/historical",
            json={
                "prices": {"AAA": [100, 101, 102], "BBB": [100, 99, 101]},
                "weights": {"AAA": 0.6, "BBB": 0.3},
                "cash_weight": 0.1,
                "annual_risk_free_rate": 0.03,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["tenant_id"] == "tenant-alpha"
        assert body["observations"] == 3
        assert "annualized_volatility" in body
        assert body["historical_tail_risk_95"] is None
        assert body["execution"] == "disabled"
    finally:
        clear_overrides()


def test_historical_analytics_rejects_invalid_weights():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post(
            "/v1/analytics/historical",
            json={"prices": {"AAA": [100, 101, 102]}, "weights": {"AAA": 0.5}},
        )
        assert response.status_code == 422
    finally:
        clear_overrides()


def test_optimizer_endpoint_requires_authentication():
    response = client.post(
        "/v1/optimization/mean-variance",
        json={
            "expected_returns": {"AAA": 0.10},
            "covariance": {"AAA": {"AAA": 0.04}},
        },
    )
    assert response.status_code == 401


def test_optimizer_endpoint_requires_membership_and_keeps_execution_disabled():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post(
            "/v1/optimization/mean-variance",
            json={
                "expected_returns": {"AAA": 0.12, "BBB": 0.08},
                "covariance": {
                    "AAA": {"AAA": 0.04, "BBB": 0.01},
                    "BBB": {"AAA": 0.01, "BBB": 0.03},
                },
                "max_asset_weight": 0.50,
                "min_cash_weight": 0.10,
            },
        )
        assert response.status_code == 200
        body = response.json()
        weights = body["optimization"]["weights"]
        cash = body["optimization"]["cash_weight"]
        assert sum(weights.values()) + cash == pytest.approx(1.0)
        assert body["execution"] == "disabled"
    finally:
        clear_overrides()


def test_market_data_validation_requires_authentication():
    response = client.post("/v1/market-data/validate", json=market_data_payload())
    assert response.status_code == 401


def test_market_data_validation_reports_provenance_without_persisting():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post("/v1/market-data/validate", json=market_data_payload())
        assert response.status_code == 200
        report = response.json()["report"]
        assert report["validated"] is True
        assert report["persisted"] is False
        assert report["provider_authenticated"] is False
        assert response.json()["execution"] == "disabled"
    finally:
        clear_overrides()


def test_backtest_endpoint_requires_authentication():
    response = client.post(
        "/v1/backtests/fixed-allocation",
        json={
            "asset_returns": {"AAA": [0.01, -0.01]},
            "target_weights": {"AAA": 1.0},
        },
    )
    assert response.status_code == 401


def test_backtest_endpoint_runs_historical_research_only():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post(
            "/v1/backtests/fixed-allocation",
            json={
                "asset_returns": {"AAA": [0.01, -0.01] * 10},
                "target_weights": {"AAA": 0.9},
                "cash_weight": 0.1,
                "rebalance_every": 5,
                "transaction_cost_bps": 10,
                "slippage_bps": 5,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["result_type"] == "historical_research"
        assert body["execution"] == "disabled"
        assert body["backtest"]["observations"] == 20
    finally:
        clear_overrides()


def test_market_data_ingest_requires_authentication():
    response = client.post("/v1/market-data/ingest", json=market_data_payload())
    assert response.status_code == 401


def test_market_data_ingest_persists_and_can_be_retrieved():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        ingested = client.post("/v1/market-data/ingest", json=market_data_payload())
        assert ingested.status_code == 201
        report = ingested.json()["report"]
        assert report["persisted"] is True
        assert report["stored_observations"] == 1

        retrieved = client.get("/v1/market-data/SPY?interval=1d")
        assert retrieved.status_code == 200
        assert len(retrieved.json()["observations"]) == 1
        assert retrieved.json()["observations"][0]["close"] == pytest.approx(103.0)

        audit = client.get("/v1/audit")
        assert any(event["action"] == "market_data.ingested" for event in audit.json())
    finally:
        clear_overrides()


def test_market_data_ingest_rejects_duplicate_observations():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        first = client.post("/v1/market-data/ingest", json=market_data_payload())
        second = client.post("/v1/market-data/ingest", json=market_data_payload())

        assert first.status_code == 201
        assert second.status_code == 409
        assert len(client.get("/v1/market-data/SPY").json()["observations"]) == 1
    finally:
        clear_overrides()


def test_market_data_is_isolated_between_tenants():
    factory = install_test_database()
    seed_membership(factory, tenant_id="tenant-alpha", subject="alice")
    seed_membership(factory, tenant_id="tenant-beta", subject="bob")
    install_principal(subject="alice", tenant_id="tenant-alpha")
    try:
        assert client.post("/v1/market-data/ingest", json=market_data_payload()).status_code == 201

        app.dependency_overrides[get_current_principal] = lambda: Principal(
            subject="bob", tenant_id="tenant-beta", issuer="https://issuer.example"
        )
        assert client.get("/v1/market-data/SPY").json()["observations"] == []
    finally:
        clear_overrides()



def test_alpaca_provider_route_requires_authentication():
    response = client.get(
        "/v1/market-data/providers/alpaca/SPY"
        "?start=2026-12-01T00:00:00Z&end=2026-12-07T00:00:00Z"
    )
    assert response.status_code == 401


def test_alpaca_provider_route_fetches_and_persists_data(monkeypatch):
    factory = install_test_database()
    seed_membership(factory)
    install_principal()

    class FakeProvider:
        feed = "iex"

        def fetch_bars(self, symbol, *, timeframe, start, end, limit):
            assert symbol == "SPY"
            assert timeframe == "1Day"
            return [{
                "symbol": "SPY",
                "timestamp": datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc),
                "interval": "1d",
                "currency": "USD",
                "adjustment": "split_and_dividend_adjusted",
                "open": 100,
                "high": 105,
                "low": 99,
                "close": 103,
                "volume": 1000,
            }]

        def close(self):
            self.closed = True

    fake = FakeProvider()
    monkeypatch.setattr(
        "omnivex.api.AlpacaMarketDataClient.from_env",
        staticmethod(lambda: fake),
    )
    try:
        response = client.get(
            "/v1/market-data/providers/alpaca/SPY"
            "?start=2026-12-01T00:00:00Z&end=2026-12-07T00:00:00Z"
        )
        assert response.status_code == 200
        report = response.json()["report"]
        assert report["provider"] == "alpaca"
        assert report["feed"] == "iex"
        assert report["provider_authenticated"] is True
        assert report["persisted"] is True
        assert report["stored_observations"] == 1
        assert fake.closed is True
        assert len(client.get("/v1/market-data/SPY").json()["observations"]) == 1
    finally:
        clear_overrides()



def test_alpaca_provider_route_requires_authentication():
    response = client.get(
        "/v1/market-data/providers/alpaca/SPY"
        "?start=2026-12-01T00:00:00Z&end=2026-12-07T00:00:00Z"
    )
    assert response.status_code == 401


def test_alpaca_provider_route_fetches_and_persists_data(monkeypatch):
    factory = install_test_database()
    seed_membership(factory)
    install_principal()

    class FakeProvider:
        feed = "iex"

        def fetch_bars(self, symbol, *, timeframe, start, end, limit):
            assert symbol == "SPY"
            assert timeframe == "1Day"
            return [{
                "symbol": "SPY",
                "timestamp": datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc),
                "interval": "1d",
                "currency": "USD",
                "adjustment": "split_and_dividend_adjusted",
                "open": 100,
                "high": 105,
                "low": 99,
                "close": 103,
                "volume": 1000,
            }]

        def close(self):
            self.closed = True

    fake = FakeProvider()
    monkeypatch.setattr(
        "omnivex.api.AlpacaMarketDataClient.from_env",
        staticmethod(lambda: fake),
    )
    try:
        response = client.get(
            "/v1/market-data/providers/alpaca/SPY"
            "?start=2026-12-01T00:00:00Z&end=2026-12-07T00:00:00Z"
        )
        assert response.status_code == 200
        report = response.json()["report"]
        assert report["provider"] == "alpaca"
        assert report["feed"] == "iex"
        assert report["provider_authenticated"] is True
        assert report["persisted"] is True
        assert report["stored_observations"] == 1
        assert fake.closed is True
        assert len(client.get("/v1/market-data/SPY").json()["observations"]) == 1
    finally:
        clear_overrides()
