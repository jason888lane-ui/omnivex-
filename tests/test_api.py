from fastapi.testclient import TestClient

from omnivex.api import app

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


def test_unknown_strategy_is_rejected():
    response = client.post(
        "/risk/evaluate?strategy=untrusted",
        json={
            "portfolio_id": "test",
            "net_asset_value": 100000,
            "peak_value": 100000,
            "cash_value": 10000,
            "holdings": {"broad_equity": 90000},
        },
    )
    assert response.status_code == 422


def test_risk_endpoint_never_enables_execution():
    response = client.post(
        "/risk/evaluate?strategy=passive",
        json={
            "portfolio_id": "test",
            "net_asset_value": 100000,
            "peak_value": 100000,
            "cash_value": 10000,
            "holdings": {"broad_equity": 90000},
        },
    )
    assert response.status_code == 200
    assert response.json()["execution"] == "disabled"
