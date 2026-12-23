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


# ------------------------------------------------------------------ 가입 상품 비교
HELD = dict(monthly_contribution_krw=300000, annual_rate_pct=3.5, contract_term_months=24, paid_months=10,
            early_termination_rate_pct=1.0, new_rate_pct=5.0, horizon_months=14)


def held(client, **override):
    return client.post("/api/simulation/held-comparison", json={**HELD, **override})


def test_held_comparison_requires_login():
    with TestClient(app) as anonymous:
        assert anonymous.post("/api/simulation/held-comparison", json=HELD).status_code == 401


def test_held_comparison_matches_fund_agent_at_maturity(client):
    data = held(client).json()
    keep, swap, cancel = data["scenarios"]
    assert [s["key"] for s in data["scenarios"]] == ["keep", "swap", "cancel"]
    # 유지: 24개월 단리 월초 3.5% 적금 만기금 (평가 기간 = 남은 기간)
    assert keep["total_krw"] == calculate_savings_maturity({
        "monthly_contribution_krw": 300000, "annual_rate_pct": 3.5, "term_months": 24,
        "interest_type": "simple", "contribution_timing": "beginning"})["gross_maturity_krw"]
    assert keep["principal_krw"] == swap["principal_krw"] == 300000 * 24
    assert cancel["principal_krw"] == 300000 * 10
    # 해지 환급액: 납입원금 + 가정 해지이율 1% 단리 이자
    assert data["refund_krw"] == 3_013_750
    assert data["remaining_months"] == 14


def test_break_even_rate_makes_keep_and_swap_meet(client):
    data = held(client).json()
    rate = data["break_even_rate_pct"]
    keep, swap, _ = held(client, new_rate_pct=rate).json()["scenarios"]
    assert 0 <= swap["total_krw"] - keep["total_krw"] < 1_000  # 손익분기 금리는 0.01%p 올림
    keep, swap, _ = held(client, new_rate_pct=rate - 0.05).json()["scenarios"]
    assert swap["total_krw"] < keep["total_krw"]


def test_longer_horizon_keeps_same_principal(client):
    keep, swap, _ = held(client, horizon_months=30).json()["scenarios"]
    assert keep["principal_krw"] == swap["principal_krw"] == 300000 * 40


def test_held_comparison_rejects_invalid_periods(client):
    assert held(client, horizon_months=6).status_code == 422
    assert held(client, paid_months=24).status_code == 422
    assert held(client, monthly_contribution_krw=0).status_code == 422
