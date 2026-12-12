import pytest
from datetime import datetime, timedelta, timezone
from omnivex.providers.alpaca import ProviderNotConfiguredError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from omnivex.api import app
from omnivex.auth import Principal, get_current_principal
from omnivex.database import get_session
from omnivex.merkle import hash_audit_event, verify_merkle_proof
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
            "timestamp": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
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
        payload = market_data_payload()
        first = client.post("/v1/market-data/ingest", json=payload)
        second = client.post("/v1/market-data/ingest", json=payload)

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
    response = client.post(
        "/v1/market-data/providers/alpaca/SPY/sync"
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
        staticmethod(lambda adjustment=None: fake),
    )
    try:
        response = client.post(
            "/v1/market-data/providers/alpaca/SPY/sync"
            "?start=2026-12-01T00:00:00Z&end=2026-12-07T00:00:00Z&adjustment=all"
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

        repeated = client.post(
            "/v1/market-data/providers/alpaca/SPY/sync"
            "?start=2026-12-01T00:00:00Z&end=2026-12-07T00:00:00Z&adjustment=all"
        )
        assert repeated.status_code == 200
        assert repeated.json()["report"]["stored_observations"] == 0
        assert repeated.json()["report"]["duplicates_skipped"] == 1
    finally:
        clear_overrides()



def test_alpaca_provider_route_returns_503_when_credentials_are_missing(monkeypatch):
    factory = install_test_database()
    seed_membership(factory)
    install_principal()

    def missing_credentials():
        raise ProviderNotConfiguredError("provider credentials are not configured")

    monkeypatch.setattr(
        "omnivex.api.AlpacaMarketDataClient.from_env",
        staticmethod(lambda adjustment=None: missing_credentials()),
    )
    try:
        response = client.post(
            "/v1/market-data/providers/alpaca/SPY/sync"
            "?start=2026-12-01T00:00:00Z&end=2026-12-07T00:00:00Z"
        )
        assert response.status_code == 503
    finally:
        clear_overrides()



def test_portfolio_positions_and_valuation_use_persisted_raw_market_data():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        created = client.post(
            "/v1/portfolios",
            json={"name": "Equity Core", "base_currency": "USD", "cash_balance": 1000},
        )
        assert created.status_code == 201
        portfolio_id = created.json()["id"]
        assert created.json()["cash_balance"] == pytest.approx(1000)

        raw_payload = market_data_payload()
        raw_payload["bars"][0]["adjustment"] = "raw"
        ingested = client.post("/v1/market-data/ingest", json=raw_payload)
        assert ingested.status_code == 201
        saved = client.put(
            f"/v1/portfolios/{portfolio_id}/positions/SPY",
            json={"quantity": 2, "average_cost": 90, "currency": "USD"},
        )
        assert saved.status_code == 200
        assert saved.json()["symbol"] == "SPY"
        assert saved.json()["quantity"] == pytest.approx(2)

        positions = client.get(f"/v1/portfolios/{portfolio_id}/positions")
        assert positions.status_code == 200
        assert len(positions.json()) == 1

        valuation = client.get(f"/v1/portfolios/{portfolio_id}/valuation")
        assert valuation.status_code == 200
        body = valuation.json()
        assert body["valuation_complete"] is True
        assert body["data_fresh"] is True
        assert body["market_value"] == pytest.approx(206)
        assert body["total_value"] == pytest.approx(1206)
        assert body["unrealized_pnl"] == pytest.approx(26)
        assert body["positions"][0]["adjustment_basis"] == "raw"
    finally:
        clear_overrides()


def test_portfolio_position_upsert_updates_existing_position_and_audits():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        created = client.post("/v1/portfolios", json={"name": "Core"})
        portfolio_id = created.json()["id"]
        url = f"/v1/portfolios/{portfolio_id}/positions/SPY"

        first = client.put(url, json={"quantity": 1, "average_cost": 100})
        second = client.put(url, json={"quantity": 3, "average_cost": 95})

        assert first.status_code == 200
        assert second.status_code == 200
        assert second.json()["id"] == first.json()["id"]
        assert second.json()["quantity"] == pytest.approx(3)

        actions = [event["action"] for event in client.get("/v1/audit").json()]
        assert "position.created" in actions
        assert "position.updated" in actions
    finally:
        clear_overrides()


def test_portfolio_position_rejects_currency_mismatch():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        created = client.post(
            "/v1/portfolios",
            json={"name": "USD portfolio", "base_currency": "USD"},
        )
        portfolio_id = created.json()["id"]
        response = client.put(
            f"/v1/portfolios/{portfolio_id}/positions/SPY",
            json={"quantity": 1, "average_cost": 100, "currency": "EUR"},
        )
        assert response.status_code == 422
    finally:
        clear_overrides()


def test_portfolio_valuation_is_incomplete_when_raw_price_is_missing():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        created = client.post("/v1/portfolios", json={"name": "Core"})
        portfolio_id = created.json()["id"]
        position = client.put(
            f"/v1/portfolios/{portfolio_id}/positions/SPY",
            json={"quantity": 1, "average_cost": 100},
        )
        assert position.status_code == 200

        adjusted_payload = market_data_payload()
        adjusted_payload["bars"][0]["adjustment"] = "split_adjusted"
        assert client.post("/v1/market-data/ingest", json=adjusted_payload).status_code == 201

        valuation = client.get(f"/v1/portfolios/{portfolio_id}/valuation")
        assert valuation.status_code == 200
        body = valuation.json()
        assert body["valuation_complete"] is False
        assert body["missing_symbols"] == ["SPY"]
        assert body["positions"][0]["market_value"] is None
    finally:
        clear_overrides()


def test_portfolio_position_requires_authentication():
    response = client.put(
        "/v1/portfolios/portfolio-123/positions/SPY",
        json={"quantity": 1, "average_cost": 100},
    )
    assert response.status_code == 401



def test_portfolio_positions_are_not_visible_to_other_tenants():
    factory = install_test_database()
    seed_membership(factory, tenant_id="tenant-alpha", subject="alice")
    seed_membership(factory, tenant_id="tenant-beta", subject="bob")
    install_principal(subject="alice", tenant_id="tenant-alpha")
    try:
        created = client.post("/v1/portfolios", json={"name": "Alice private"})
        portfolio_id = created.json()["id"]
        saved = client.put(
            f"/v1/portfolios/{portfolio_id}/positions/SPY",
            json={"quantity": 1, "average_cost": 100},
        )
        assert saved.status_code == 200

        app.dependency_overrides[get_current_principal] = lambda: Principal(
            subject="bob", tenant_id="tenant-beta", issuer="https://issuer.example"
        )
        positions = client.get(f"/v1/portfolios/{portfolio_id}/positions")
        valuation = client.get(f"/v1/portfolios/{portfolio_id}/valuation")
        assert positions.status_code == 404
        assert valuation.status_code == 404
    finally:
        clear_overrides()



def test_portfolio_agent_recommendations_use_aligned_raw_history():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        created = client.post(
            "/v1/portfolios",
            json={"name": "Research Portfolio", "cash_balance": 1000},
        )
        portfolio_id = created.json()["id"]

        now = datetime.now(timezone.utc).replace(microsecond=0)
        bars = []
        for index in range(252):
            price = 100.0 + index * 0.1
            bars.append({
                "symbol": "SPY",
                "timestamp": (now - timedelta(days=251 - index)).isoformat(),
                "interval": "1d",
                "currency": "USD",
                "adjustment": "raw",
                "open": price,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1000 + index,
            })
        ingested = client.post(
            "/v1/market-data/ingest",
            json={
                "source_id": "alpaca:iex",
                "source_version": "market-data-v2",
                "bars": bars,
            },
        )
        assert ingested.status_code == 201
        adjusted_bars = [
            {**bar, "adjustment": "split_and_dividend_adjusted"}
            for bar in bars
        ]
        adjusted_ingested = client.post(
            "/v1/market-data/ingest",
            json={
                "source_id": "alpaca:iex",
                "source_version": "market-data-v2",
                "bars": adjusted_bars,
            },
        )
        assert adjusted_ingested.status_code == 201


        saved = client.put(
            f"/v1/portfolios/{portfolio_id}/positions/SPY",
            json={"quantity": 1, "average_cost": 100},
        )
        assert saved.status_code == 200

        aggressive = client.get(
            f"/v1/portfolios/{portfolio_id}/recommendations/aggressive"
        )
        passive = client.get(
            f"/v1/portfolios/{portfolio_id}/recommendations/passive"
        )
        assert aggressive.status_code == 200
        assert passive.status_code == 200

        aggressive_body = aggressive.json()
        passive_body = passive.json()
        assert aggressive_body["history"]["observations"] == 252
        assert aggressive_body["recommendation"]["strategy"] == "aggressive"
        assert passive_body["recommendation"]["strategy"] == "passive"
        assert aggressive_body["execution"] == "disabled"
        assert aggressive_body["recommendation"]["constraints"]["max_asset_weight"] == 0.55
        assert passive_body["recommendation"]["constraints"]["max_asset_weight"] == 0.35
        assert aggressive_body["audit_event_id"]
        assert passive_body["audit_event_id"]
        assert aggressive_body["snapshot_id"]
        assert aggressive_body["risk_decision"]["approved"] is True
        assert passive_body["risk_decision"]["approved"] is True
        actions = [event["action"] for event in client.get("/v1/audit").json()]
        assert actions.count("agent.recommendation.generated") == 2
    finally:
        clear_overrides()


def test_portfolio_agent_recommendation_requires_authentication():
    response = client.get(
        "/v1/portfolios/portfolio-123/recommendations/aggressive"
    )
    assert response.status_code == 401



def test_audit_merkle_root_and_event_inclusion_proof():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        created = client.post("/v1/portfolios", json={"name": "Merkle test"})
        assert created.status_code == 201

        events = client.get("/v1/audit").json()
        event_id = events[0]["id"]
        root_response = client.get("/v1/audit/merkle")
        proof_response = client.get(f"/v1/audit/{event_id}/proof")

        assert root_response.status_code == 200
        assert proof_response.status_code == 200
        root = root_response.json()
        proof = proof_response.json()
        assert root["root"] == proof["root"]
        assert root["leaf_count"] == proof["leaf_count"]
        assert proof["externally_anchored"] is False

        leaf = hash_audit_event(proof["event"])
        assert leaf == proof["leaf_hash"]
        assert verify_merkle_proof(leaf, proof["proof"], proof["root"])
    finally:
        clear_overrides()


def test_audit_merkle_proof_is_tenant_scoped():
    factory = install_test_database()
    seed_membership(factory, tenant_id="tenant-alpha", subject="alice")
    seed_membership(factory, tenant_id="tenant-beta", subject="bob")
    install_principal(subject="alice", tenant_id="tenant-alpha")
    try:
        created = client.post("/v1/portfolios", json={"name": "Alice audit"})
        event_id = client.get("/v1/audit").json()[0]["id"]

        app.dependency_overrides[get_current_principal] = lambda: Principal(
            subject="bob", tenant_id="tenant-beta", issuer="https://issuer.example"
        )
        response = client.get(f"/v1/audit/{event_id}/proof")
        assert response.status_code == 404
    finally:
        clear_overrides()



def test_owner_can_anchor_tenant_merkle_root(monkeypatch):
    factory = install_test_database()
    seed_membership(factory)
    with factory() as session:
        membership = session.query(Membership).filter_by(
            tenant_id="tenant-alpha", subject="user-123"
        ).one()
        membership.role = "owner"
        session.commit()
    install_principal()

    class FakeAnchor:
        def __init__(self):
            self.record = None

        def write_root(self, record):
            self.record = record
            return {
                "bucket": "audit-bucket",
                "object": "omnivex/audit-roots/tenant-alpha/root.json",
                "generation": "123",
                "uri": "gs://audit-bucket/omnivex/audit-roots/tenant-alpha/root.json",
                "anchored_at": "2026-12-06T12:00:00+00:00",
            }

    fake_anchor = FakeAnchor()
    monkeypatch.setattr(
        "omnivex.api.GCSMerkleAnchor.from_env",
        staticmethod(lambda: fake_anchor),
    )
    try:
        assert client.post("/v1/portfolios", json={"name": "Anchor test"}).status_code == 201
        response = client.post("/v1/audit/merkle/anchor")
        assert response.status_code == 200
        body = response.json()
        assert body["externally_anchored"] is True
        assert body["anchor"]["generation"] == "123"
        assert fake_anchor.record["root"] == body["root"]
        actions = [event["action"] for event in client.get("/v1/audit").json()]
        assert "audit.merkle.anchored" in actions
    finally:
        clear_overrides()


def test_regular_member_cannot_anchor_merkle_root(monkeypatch):
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post("/v1/audit/merkle/anchor")
        assert response.status_code == 403
    finally:
        clear_overrides()


def test_walk_forward_forecast_endpoint_returns_out_of_sample_diagnostics():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    prices = [100.0]
    for index in range(1, 81):
        daily_return = 0.001 + (index % 5) * 0.0002
        prices.append(prices[-1] * (1.0 + daily_return))
    try:
        response = client.post(
            "/v1/forecast/walk-forward",
            json={
                "prices": {"AAA": prices},
                "method": "historical_mean",
                "training_window": 40,
                "test_window": 10,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["tenant_id"] == "tenant-alpha"
        assert body["method"] == "historical_mean"
        assert body["assets"]["AAA"]["observations"] == 10
        assert body["aggregate"]["asset_observations"] == 10
        assert body["execution"] == "disabled"
        assert "out-of-sample" in body["methodology"]
    finally:
        clear_overrides()


def test_walk_forward_forecast_endpoint_rejects_insufficient_history():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        response = client.post(
            "/v1/forecast/walk-forward",
            json={
                "prices": {"AAA": [100.0] * 30},
                "training_window": 40,
                "test_window": 10,
            },
        )
        assert response.status_code == 422
    finally:
        clear_overrides()


def test_portfolio_walk_forward_uses_tenant_scoped_adjusted_market_history():
    factory = install_test_database()
    seed_membership(factory)
    install_principal()
    try:
        created = client.post(
            "/v1/portfolios",
            json={"name": "Forecast validation", "base_currency": "USD"},
        )
        assert created.status_code == 201
        portfolio_id = created.json()["id"]
        saved = client.put(
            f"/v1/portfolios/{portfolio_id}/positions/AAA",
            json={"quantity": 1, "average_cost": 100, "currency": "USD"},
        )
        assert saved.status_code == 200

        now = datetime.now(timezone.utc)
        base = now - timedelta(days=30)
        bars = []
        close = 100.0
        for index in range(31):
            if index:
                close *= 1.0 + 0.001 + (index % 4) * 0.0001
            bars.append({
                "symbol": "AAA",
                "timestamp": (base + timedelta(days=index)).isoformat(),
                "interval": "1d",
                "currency": "USD",
                "adjustment": "split_and_dividend_adjusted",
                "open": close,
                "high": close * 1.01,
                "low": close * 0.99,
                "close": close,
                "volume": 1000,
            })
        ingested = client.post(
            "/v1/market-data/ingest",
            json={
                "source_id": "walk-forward-source",
                "source_version": "test-v1",
                "bars": bars,
                "max_age_seconds": 86400,
            },
        )
        assert ingested.status_code == 201

        response = client.post(
            f"/v1/portfolios/{portfolio_id}/forecast/walk-forward",
            json={
                "method": "ewma",
                "training_window": 20,
                "test_window": 5,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["source_id"] == "walk-forward-source"
        assert body["history"]["symbols"] == ["AAA"]
        assert body["assets"]["AAA"]["observations"] == 5
        assert body["execution"] == "disabled"
    finally:
        clear_overrides()
