import pytest
from fastapi.testclient import TestClient

from api.auth import get_current_user
from api.main import app
from agent.node_agents.fund_agent.tools.deposits import calculate_savings_maturity


@pytest.fixture
def client():
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "u-test"}
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_current_user, None)


def post(client, **body):
    return client.post("/api/simulation/savings", json=body)


def test_requires_login():
    with TestClient(app) as anonymous:
        response = anonymous.post("/api/simulation/savings", json={
            "monthly_contribution_krw": 500000, "term_months": 24, "annual_rate_pct": 5})
    assert response.status_code == 401


def test_default_is_simple_interest_paid_on_signup_date(client):
    response = post(client, monthly_contribution_krw=500000, term_months=24, annual_rate_pct=5)
    assert response.status_code == 200
    data = response.json()
    assert data["maturity"]["principal_krw"] == 12_000_000
    assert data["maturity"]["gross_interest_krw"] == 625_000
    assert data["maturity"]["net_maturity_krw"] is None
    assert data["inputs"]["interest_type"] == "simple"
    assert data["inputs"]["contribution_timing"] == "beginning"
    assert "세전" in data["assumptions"][0]


def test_matches_fund_agent_for_every_option(client):
    for interest_type in ("simple", "compound"):
        for timing in ("beginning", "end"):
            body = dict(monthly_contribution_krw=300000, term_months=12, annual_rate_pct=4.2,
                        interest_type=interest_type, contribution_timing=timing, tax_rate_pct=15.4)
            data = post(client, **body).json()
            expected = calculate_savings_maturity({
                **{k: v for k, v in body.items() if k != "tax_rate_pct"},
                "annual_rate_pct": "4.2", "tax_rate_pct": "15.4",
                "compounds_per_year": 12 if interest_type == "compound" else None,
            })
            for key in ("principal_krw", "gross_interest_krw", "tax_krw", "net_maturity_krw"):
                assert data["maturity"][key] == expected[key], (interest_type, timing, key)


def test_series_ends_at_maturity_and_adds_current_savings(client):
    data = post(client, monthly_contribution_krw=100000, term_months=6, annual_rate_pct=3,
                current_savings_krw=1_000_000).json()
    series = data["series"]
    assert [p["month"] for p in series] == list(range(7))
    assert series[0] == {"month": 0, "principal_krw": 1_000_000, "balance_krw": 1_000_000}
    assert series[-1]["balance_krw"] == data["total_with_current_krw"]
    assert data["total_with_current_krw"] == 1_000_000 + data["maturity"]["gross_maturity_krw"]
    assert all(a["balance_krw"] <= b["balance_krw"] for a, b in zip(series, series[1:]))
    assert any("이자 없이" in note for note in data["assumptions"])


@pytest.mark.parametrize("body", [
    {"monthly_contribution_krw": 500000, "term_months": 0, "annual_rate_pct": 5},
    {"monthly_contribution_krw": 500000, "term_months": 121, "annual_rate_pct": 5},
    {"monthly_contribution_krw": 500000, "term_months": 12, "annual_rate_pct": 25},
    {"monthly_contribution_krw": -1, "term_months": 12, "annual_rate_pct": 5},
    {"monthly_contribution_krw": "50만", "term_months": 12, "annual_rate_pct": 5},
    {"monthly_contribution_krw": 500000, "term_months": 12, "annual_rate_pct": 5, "interest_type": "daily"},
    {"monthly_contribution_krw": 500000, "term_months": 12, "annual_rate_pct": 5, "unknown": 1},
])
def test_rejects_invalid_input(client, body):
    assert post(client, **body).status_code == 422
