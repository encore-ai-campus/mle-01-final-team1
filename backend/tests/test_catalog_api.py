from datetime import date

import pytest
from fastapi.testclient import TestClient

import api.catalog as catalog_api
from api.auth import get_current_user
from api.catalog_data import CatalogCache, build_catalog, build_policy, build_product, policy_status
from api.main import app

TODAY = "2026-12-23"


def product_row(pid, kind, name, institution, rates, restriction="1"):
    return {
        "product": {"product_id": pid, "product_name": name, "eligible_member": "제한없음",
                    "join_method": ["영업점", "스마트폰"], "join_restriction_code": restriction,
                    "special_condition": "없음"},
        "product_type": kind, "institution": institution,
        "disclosure": {"disclosure_month": "202610", "disclosure_start_date": date(2026, 10, 1),
                       "disclosure_end_date": None},
        "rates": rates,
    }


def rate(term, base, max_, rate_type="단리", saving_type="정액적립식"):
    return {"term_months": term, "base_rate": base, "max_rate": max_, "rate_type": rate_type, "saving_type": saving_type}


def policy_row(pid, name, *, code="0057001", end=None, sidos=("11",), income=None, updated="2026-12-01"):
    return {
        "policy": {"policy_id": pid, "policy_name": name, "policy_description": f"{name} 설명",
                   "min_age": 19, "max_age": 34, "application_period_code": code,
                   "application_start_date": date(2026, 12, 1) if end else None,
                   "application_end_date": end, "business_end_date": None,
                   "income_condition_note": income, "application_url": None, "reference_url_1": None,
                   "updated_at": updated},
        "institutions": ["서울특별시"], "benefits": [{"benefit_index": 1, "description": "월 20만원 지원"}],
        "sidos": list(sidos),
    }


PRODUCTS = [
    product_row("s1", "savings", "단비 정기적금", "청주저축은행", [rate(12, 6.0, 6.0), rate(24, 5.0, 5.0)]),
    product_row("s2", "savings", "청년 우대적금", "한빛은행", [rate(12, 3.0, 7.5), rate(36, 3.5, 4.0)], restriction="2"),
    product_row("d1", "deposit", "정기예금", "한빛은행", [rate(12, 3.1, 3.3, saving_type=None)]),
    product_row("l1", "loan", "전세자금대출", "부림저축은행",
                [{"rate_type": "고정금리", "repayment_type": "분할상환방식", "min_rate": 3.08, "max_rate": 17.0}]),
]
POLICIES = [
    policy_row("p-open", "청년 월세 지원", end=date(2026, 12, 31)),
    policy_row("p-closed", "청년 자격증 응시료", end=date(2026, 11, 15), sidos=("12",)),
    policy_row("p-always", "청년 마음건강 지원", code="0057002", sidos=tuple(f"{n}" for n in range(11, 27)),
               income="중위소득 150% 이하"),
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(catalog_api, "cache", CatalogCache(lambda: (PRODUCTS, POLICIES), today=lambda: TODAY))
    monkeypatch.setattr(catalog_api, "_basic_profile", lambda user_id: None)  # 테스트에서 DB 조회 안 함
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "u-test"}
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_current_user, None)


# ------------------------------------------------------------------ 변환
def test_saving_uses_best_12_month_rate():
    entry = build_product(PRODUCTS[0], TODAY)
    item = entry["item"]
    assert item["category"] == "saving"
    assert item["highlight"] == "최고 연 6% (12개월)"
    assert {"label": "가입기간", "value": "12개월 / 24개월"} in item["conditions"]
    assert any("예금자보호" in c for c in item["cautions"])
    assert [o["term"] for o in entry["rate_options"]] == [12, 24]


def test_restricted_product_is_tagged():
    item = build_product(PRODUCTS[1], TODAY)["item"]
    assert "가입제한" in item["tags"]
    assert any("가입 대상이 제한" in c for c in item["cautions"])


def test_loan_shows_rate_range_without_limit():
    item = build_product(PRODUCTS[3], TODAY)["item"]
    assert item["highlight"] == "연 3.08~17.0%"
    assert not any("한도" == c["label"] for c in item["conditions"])


def test_policy_status_by_period_code():
    assert policy_status({"application_period_code": "0057001", "application_end_date": "2026-12-31"}, TODAY) == "모집중"
    assert policy_status({"application_period_code": "0057001", "application_end_date": "2026-11-15"}, TODAY) == "마감"
    assert policy_status({"application_period_code": "0057002"}, TODAY) == "상시"
    assert policy_status({"application_period_code": "0057002", "business_end_date": "20261130"}, TODAY) == "마감"
    assert policy_status({"application_period_code": "0057003"}, TODAY) == "마감"


def test_policy_rule_and_region_labels():
    closed = build_policy(POLICIES[1], TODAY)
    assert {"label": "거주지역", "value": "전남광주"} in closed["item"]["conditions"]
    assert closed["policy_rule"] == {"minAge": 19, "maxAge": 34, "sidos": ["12"], "nationwide": False,
                                     "incomeLimited": False}
    nationwide = build_policy(POLICIES[2], TODAY)
    assert nationwide["policy_rule"]["nationwide"] is True
    assert nationwide["policy_rule"]["incomeLimited"] is True
    assert {"label": "지원내용", "value": "월 20만원 지원"} in nationwide["item"]["conditions"]


def test_zero_age_range_means_no_age_limit():
    row = policy_row("p-any", "청년 문화패스")
    row["policy"]["min_age"] = row["policy"]["max_age"] = 0
    entry = build_policy(row, TODAY)
    assert {"label": "연령", "value": "제한 없음"} in entry["item"]["conditions"]
    assert entry["policy_rule"]["minAge"] is None and entry["policy_rule"]["maxAge"] is None


def test_catalog_order_and_rate_options():
    catalog = build_catalog(PRODUCTS, POLICIES, TODAY)
    assert [e["item"]["id"] for e in catalog.entries] == ["s2", "s1", "d1", "l1", "p-open", "p-always", "p-closed"]
    options = catalog.rate_options("saving", 12, 10)
    assert [(o["productId"], o["max"]) for o in options] == [("s2", 7.5), ("s1", 6.0)]


def test_cache_reloads_after_ttl_or_new_day():
    calls, now, day = [], [0.0], [TODAY]

    def loader():
        calls.append(1)
        return PRODUCTS, POLICIES

    cache = CatalogCache(loader, ttl=600, clock=lambda: now[0], today=lambda: day[0])
    cache.get(); cache.get()
    assert len(calls) == 1
    now[0] = 601
    cache.get()
    assert len(calls) == 2
    day[0] = "2026-12-24"
    cache.get()
    assert len(calls) == 3


# ------------------------------------------------------------------ API
def test_requires_login():
    with TestClient(app) as anonymous:
        assert anonymous.get("/api/catalog/items").status_code == 401
        assert anonymous.get("/api/catalog/rate-options").status_code == 401


def test_list_counts_and_pagination(client):
    data = client.get("/api/catalog/items", params={"size": 3, "page": 2}).json()
    assert data["total"] == 7
    assert data["counts"] == {"saving": 2, "deposit": 1, "loan": 1, "policy": 3, "all": 7}
    assert [i["id"] for i in data["items"]] == ["l1", "p-open", "p-always"]
    assert data["as_of"] == TODAY
    assert data["disclosure"] == "2026.10 공시"


def test_search_category_and_open_only(client):
    data = client.get("/api/catalog/items", params={"q": "청년", "category": "policy", "open_only": True}).json()
    assert [i["id"] for i in data["items"]] == ["p-open", "p-always"]
    assert data["counts"]["saving"] == 1  # '청년 우대적금'은 다른 탭 개수에 반영
    assert data["counts"]["all"] == 3


def test_detail_and_404(client):
    data = client.get("/api/catalog/items/s1").json()
    assert data["item"]["name"] == "단비 정기적금"
    assert [i["id"] for i in data["related"]] == ["s2"]
    assert data["policy_rule"] is None
    assert client.get("/api/catalog/items/p-open").json()["policy_rule"]["sidos"] == ["11"]
    assert client.get("/api/catalog/items/none").status_code == 404


def test_rate_options_endpoint(client):
    data = client.get("/api/catalog/rate-options", params={"kind": "saving", "term": 24}).json()
    assert [o["productId"] for o in data["options"]] == ["s1"]
    assert client.get("/api/catalog/rate-options", params={"kind": "loan"}).status_code == 422


def test_unavailable_graph_returns_503(client, monkeypatch):
    def broken():
        raise RuntimeError("bolt://secret-host refused")

    monkeypatch.setattr(catalog_api, "cache", CatalogCache(broken))
    response = client.get("/api/catalog/items")
    assert response.status_code == 503
    assert "secret-host" not in response.text


# ------------------------------------------------------------------ 정책 자격 비교
from api.catalog_data import assess_policy, korean_age  # noqa: E402

RULE = {"minAge": 19, "maxAge": 34, "sidos": ["12"], "nationwide": False, "incomeLimited": True}


def test_korean_age_counts_birthday():
    assert korean_age("2000-12-24", TODAY) == 25
    assert korean_age("2000-12-23", TODAY) == 26
    assert korean_age(None, TODAY) is None


def test_assess_policy_with_merged_sido_and_income_check():
    rows = assess_policy(RULE, {"birth_date": date(2000, 1, 1), "region_sido": "광주", "region_sigungu": "북구"}, TODAY)
    assert [(r["label"], r["m"]) for r in rows] == [("만 19~34세", "ok"), ("거주지역", "ok"), ("소득 기준", "check")]
    assert rows[1]["note"] == "광주 북구"
    rows = assess_policy(RULE, {"birth_date": "1980-01-01", "region_sido": "서울"}, TODAY)
    assert [r["m"] for r in rows[:2]] == ["fail", "fail"]


def test_assess_policy_without_profile_or_rule():
    assert [r["m"] for r in assess_policy(RULE, None, TODAY)] == ["unknown", "unknown", "check"]
    assert assess_policy({**RULE, "nationwide": True}, None, TODAY)[1] == {"label": "거주지역 전국", "m": "ok"}
    assert assess_policy(None, None, TODAY)[0]["m"] == "unknown"


def test_detail_includes_eligibility_for_policies_only(client, monkeypatch):
    monkeypatch.setattr(catalog_api, "_basic_profile", lambda user_id: {"birth_date": "2000-01-01", "region_sido": "서울특별시"})
    rows = client.get("/api/catalog/items/p-open").json()["eligibility"]
    assert [(r["label"], r["m"]) for r in rows] == [("만 19~34세", "ok"), ("거주지역", "ok")]
    assert client.get("/api/catalog/items/s1").json()["eligibility"] is None


def test_profile_failure_shows_unknown(client):
    rows = client.get("/api/catalog/items/p-open").json()["eligibility"]
    assert [r["m"] for r in rows] == ["unknown", "unknown"]
