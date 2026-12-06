from fastapi.testclient import TestClient

from omnivex.api import app
from omnivex.auth import Principal, get_current_principal

client = TestClient(app)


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


def test_verified_tenant_context_is_used_for_risk_evaluation():
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        subject="user-123", tenant_id="tenant-alpha", issuer="https://issuer.example"
    )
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
        app.dependency_overrides.clear()


def test_unknown_strategy_is_rejected_after_authentication():
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        subject="user-123", tenant_id="tenant-alpha", issuer="https://issuer.example"
    )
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
        app.dependency_overrides.clear()
