"""금융상품·청년정책 조회용 데이터 변환.

상담과 같은 Neo4j 그래프를 읽기 전용으로 조회해 정보 화면 형식(InfoItem)으로 바꾼다.
전체 규모가 작아(상품 약 830건, 정책 약 4천 건) 한 번 읽어 메모리에 두고 검색·정렬·페이지를 처리한다.
그래프에 없는 필드(대출 한도, 제출서류 등)는 임의 값으로 채우지 않고 생략한다.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
CACHE_TTL_SECONDS = 600
CATEGORIES = ("saving", "deposit", "loan", "policy")
TYPE_TO_CATEGORY = {"savings": "saving", "deposit": "deposit", "loan": "loan"}
CATEGORY_LABEL = {"deposit": "예금", "saving": "적금", "loan": "전세대출"}
FINLIFE = {"name": "금융감독원 금융상품한눈에", "url": "https://finlife.fss.or.kr"}
YOUTH_CENTER_URL = "https://www.youthcenter.go.kr"
SIDO = {
    "11": "서울", "12": "전남광주", "26": "부산", "27": "대구", "28": "인천", "29": "광주", "30": "대전", "31": "울산",
    "36": "세종", "41": "경기", "42": "강원", "51": "강원", "43": "충북", "44": "충남", "45": "전북",
    "52": "전북", "46": "전남", "47": "경북", "48": "경남", "50": "제주",
}
STATUS_RANK = {"모집중": 0, "상시": 1, "마감": 2}

PRODUCT_QUERY = """
MATCH (p:FinancialProduct)-[:HAS_PRODUCT_TYPE]->(t:ProductType)
OPTIONAL MATCH (p)-[:OFFERED_BY]->(i:Institution)
OPTIONAL MATCH (p)-[:HAS_DISCLOSURE]->(d:ProductDisclosure)
OPTIONAL MATCH (d)-[:HAS_RATE_OPTION]->(r:RateOption)
WITH p, t, i, d, collect(r {.rate_option_id, .term_months, .base_rate, .max_rate, .min_rate, .average_rate,
                            .rate_type, .saving_type, .repayment_type}) AS rates
RETURN p {.product_id, .product_name, .eligible_member, .join_method, .join_restriction_code,
          .special_condition, .min_subscription_amount_krw} AS product,
       t.product_type_code AS product_type, i.institution_name AS institution,
       d {.disclosure_month, .disclosure_start_date, .disclosure_end_date} AS disclosure, rates
"""

POLICY_QUERY = """
MATCH (p:YouthPolicy)
OPTIONAL MATCH (p)-[:OPERATED_BY]->(i:Institution)
OPTIONAL MATCH (p)-[:HAS_BENEFIT]->(b:Benefit)
WITH p, collect(DISTINCT i.institution_name) AS institutions,
     collect(DISTINCT b {.benefit_index, .description}) AS benefits
OPTIONAL MATCH (p)-[:APPLIES_TO]->(g:Region)
WITH p, institutions, benefits, collect(DISTINCT substring(g.region_code, 0, 2)) AS sidos
RETURN p {.policy_id, .policy_name, .policy_description, .min_age, .max_age, .application_method,
          .application_period_code, .application_start_date, .application_end_date,
          .business_end_date, .income_condition_note, .application_url, .reference_url_1, .updated_at} AS policy,
       institutions, benefits, sidos
"""


def today_kst() -> str:
    return datetime.now(KST).date().isoformat()


def _text(value) -> str:
    return re.sub(r"\s+", " ", str(value)).strip() if value is not None else ""


def clip(value, n: int = 160) -> str:
    text = _text(value)
    return text if len(text) <= n else text[: n - 1] + "…"


def _day(value) -> str:
    """Neo4j Date·ISO 문자열·'20261115' 형식을 YYYY-MM-DD로 맞춘다. 알 수 없으면 빈 문자열."""
    if value is None:
        return ""
    text = str(value).strip()
    if re.fullmatch(r"\d{8}", text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return ""


def pct(value) -> str:
    if value is None:
        return "-"
    return f"연 {float(value):.2f}%".replace(".00%", "%")


def _month_doc(month) -> str:
    month = str(month or "")
    return f"{month[:4]}.{month[4:]} 공시" if len(month) == 6 else "공시"


def region_label(sidos: list[str]) -> str:
    names = sorted({SIDO.get(code, code) for code in sidos if code})
    if len(names) >= 15:
        return "전국"
    return ", ".join(names) if names else "-"


# ------------------------------------------------------------------ 예금·적금·대출
def _rate_option(product_id: str, name: str, provider: str, category: str, rate: dict) -> dict:
    return {
        "productId": product_id, "name": name, "provider": provider, "kind": category,
        "term": rate.get("term_months"), "base": rate.get("base_rate"), "max": rate.get("max_rate"),
        "compound": rate.get("rate_type") == "복리",
    }


def build_product(row: dict, today: str) -> dict | None:
    product = row.get("product") or {}
    category = TYPE_TO_CATEGORY.get(row.get("product_type"))
    product_id, raw_name = product.get("product_id"), product.get("product_name")
    if not category or not product_id or not raw_name:
        return None
    name = _text(raw_name)
    provider = _text(row.get("institution")) or "-"
    disclosure = row.get("disclosure") or {}
    rates = [r for r in row.get("rates") or [] if r]
    end = _day(disclosure.get("disclosure_end_date"))
    restricted = product.get("join_restriction_code") not in (None, "1")
    base = {
        "id": product_id, "category": category, "name": name, "provider": provider,
        "source": {**FINLIFE, "doc": _month_doc(disclosure.get("disclosure_month"))},
        "baseDate": _day(disclosure.get("disclosure_start_date")),
        "collectedAt": _day(disclosure.get("disclosure_start_date")),
        "freshness": "stale" if end and end < today else "ok",
        "status": "상시",
    }
    methods = ", ".join(product.get("join_method") or []) or "-"
    if category == "loan":
        priced = [r for r in rates if r.get("min_rate") is not None and r.get("max_rate") is not None]
        lo = min((r["min_rate"] for r in priced), default=None)
        hi = max((r["max_rate"] for r in priced), default=None)
        conditions = [{"label": f"{r.get('rate_type') or '금리'} · {r.get('repayment_type') or '-'}",
                       "value": f"연 {r['min_rate']}~{r['max_rate']}%"} for r in priced]
        conditions.append({"label": "가입방법", "value": methods})
        item = {
            **base,
            "summary": f"{provider} 전세자금대출 · 가입방법 {methods}",
            "tags": ["전세대출"] + sorted({r["rate_type"] for r in priced if r.get("rate_type")}),
            "highlight": f"연 {lo}~{hi}%" if lo is not None else "금리 공시 확인",
            "conditions": conditions,
            "cautions": ["금리·한도는 개인 신용과 심사 결과에 따라 달라져요. 승인 여부는 금융회사가 확정해요."],
        }
        return {"item": item, "rate_options": [], "sort_rate": -(lo if lo is not None else 99)}

    termed = sorted((r for r in rates if r.get("term_months") is not None), key=lambda r: r["term_months"])
    with_max = [r for r in termed if r.get("max_rate") is not None]
    best12 = [r for r in with_max if r["term_months"] == 12]
    best = max(best12 or with_max, key=lambda r: r["max_rate"], default=None)
    terms = sorted({r["term_months"] for r in termed})
    label = CATEGORY_LABEL[category]
    bank = "저축은행" if "저축은행" in provider else "은행"
    term_note = f" ({best['term_months']}개월)" if best else ""
    conditions = []
    if best:
        conditions += [
            {"label": f"기본금리{term_note}", "value": pct(best.get("base_rate"))},
            {"label": f"최고금리{term_note}", "value": pct(best.get("max_rate"))},
            {"label": "이자 계산", "value": (best.get("rate_type") or "-") + (f" · {best['saving_type']}" if best.get("saving_type") else "")},
        ]
    if terms:
        conditions.append({"label": "가입기간", "value": " / ".join(f"{t}개월" for t in terms)})
    conditions += [
        {"label": "가입대상", "value": clip(product.get("eligible_member"), 60) or "-"},
        {"label": "가입방법", "value": methods},
    ]
    special = _text(product.get("special_condition"))
    if special and "없음" not in special:
        conditions.append({"label": "우대조건", "value": clip(special, 220)})
    cautions = ["최고금리는 우대조건을 모두 충족했을 때 기준이에요."]
    if restricted:
        cautions.append("가입 대상이 제한된 상품이에요. 가입대상 조건을 확인하세요.")
    if bank == "저축은행":
        cautions.append("저축은행 상품이에요. 예금자보호 한도(1인당 5천만원)를 확인하세요.")
    summary = f"{provider}의 {label} 상품"
    if best and best.get("rate_type"):
        summary += f" · {best['rate_type']}"
    if terms:
        summary += f" · 가입기간 {terms[0]}~{terms[-1]}개월"
    item = {
        **base,
        "summary": summary,
        "tags": [label, bank] + ([best["rate_type"]] if best and best.get("rate_type") else [])
                + ([best["saving_type"]] if best and best.get("saving_type") else [])
                + (["가입제한"] if restricted else []),
        "highlight": f"최고 {pct(best['max_rate'])}{term_note}" if best else "금리 공시 확인",
        "conditions": conditions,
        "cautions": cautions,
    }
    options = [_rate_option(product_id, name, provider, category, r) for r in termed]
    return {"item": item, "rate_options": options, "sort_rate": best["max_rate"] if best else -1}


# ------------------------------------------------------------------ 청년정책
def policy_status(policy: dict, today: str) -> str:
    code = policy.get("application_period_code")
    if code == "0057002":  # 상시
        end = _day(policy.get("business_end_date"))
        return "상시" if not end or end >= today else "마감"
    if code == "0057003":  # 마감
        return "마감"
    end = _day(policy.get("application_end_date"))
    return "모집중" if end and end >= today else "마감"


def build_policy(row: dict, today: str) -> dict | None:
    policy = row.get("policy") or {}
    policy_id, raw_name = policy.get("policy_id"), policy.get("policy_name")
    if not policy_id or not raw_name:
        return None
    sidos = sorted({s for s in row.get("sidos") or [] if s})
    region = region_label(sidos)
    status = policy_status(policy, today)
    start, end = _day(policy.get("application_start_date")), _day(policy.get("application_end_date"))
    period = f"{start or '?'} ~ {end}" if end else "상시" if policy.get("application_period_code") == "0057002" else "-"
    benefits = sorted((b for b in row.get("benefits") or [] if b and b.get("description")),
                      key=lambda b: b.get("benefit_index") or 0)
    support = " ".join(_text(b["description"]) for b in benefits)
    income_note = _text(policy.get("income_condition_note"))
    min_age, max_age = policy.get("min_age"), policy.get("max_age")
    if not max_age:  # 원천 자료에서 0~0세는 연령 제한 없음
        min_age = max_age = None
    conditions = [
        {"label": "연령", "value": f"만 {min_age}~{max_age}세" if min_age is not None and max_age is not None else "제한 없음"},
        {"label": "거주지역", "value": region},
        # 원천 자료에서 소득 조건 메모가 없는 정책은 대부분 '소득 무관'이지만, 일부는 공고 확인이 필요하다.
        {"label": "소득", "value": clip(income_note, 140) if income_note else "별도 소득 조건 없음 (공고 확인)"},
        {"label": "신청기간", "value": period},
        {"label": "지원내용", "value": clip(support, 220) or "-"},
    ]
    if policy.get("application_method"):
        conditions.append({"label": "신청방법", "value": clip(policy["application_method"], 140)})
    first = clip(benefits[0]["description"], 48) if benefits else ""
    institutions = [_text(x) for x in row.get("institutions") or [] if _text(x)]
    updated = _day(policy.get("updated_at"))
    item = {
        "id": policy_id, "category": "policy", "name": _text(raw_name),
        "provider": institutions[0] if institutions else "-",
        "summary": clip(policy.get("policy_description"), 120),
        "tags": [region] if region != "-" else [],
        "highlight": first,
        "conditions": conditions,
        "cautions": ["세부 자격은 공식 공고에서 확인하세요."],
        "source": {"name": "온통청년", "url": policy.get("application_url") or policy.get("reference_url_1") or YOUTH_CENTER_URL,
                   "doc": f"정책 ID {policy_id}"},
        "baseDate": updated, "collectedAt": updated,
        "freshness": "stale" if status == "마감" else "ok",
        "status": status,
    }
    rule = {"minAge": min_age, "maxAge": max_age, "sidos": sidos, "nationwide": region == "전국",
            "incomeLimited": bool(income_note)}
    return {"item": item, "policy_rule": rule, "updated": policy.get("updated_at") or ""}


# ------------------------------------------------------------------ 정책 자격 비교(내 조건과 비교)
PROFILE_SIDO = [
    ("전남광주", "12"), ("서울", "11"), ("부산", "26"), ("대구", "27"), ("인천", "28"), ("광주", "29"), ("대전", "30"),
    ("울산", "31"), ("세종", "36"), ("경기", "41"), ("강원", "51"), ("충청북", "43"), ("충북", "43"), ("충청남", "44"),
    ("충남", "44"), ("전북", "52"), ("전라북", "52"), ("전라남", "46"), ("전남", "46"), ("경상북", "47"), ("경북", "47"),
    ("경상남", "48"), ("경남", "48"), ("제주", "50"),
]
# 개편 전후 코드가 섞여 있다: 강원 42→51, 전북 45→52, 광주·전남은 통합 코드 12로도 들어온다.
SAME_SIDO = {"51": {"51", "42"}, "52": {"52", "45"}, "29": {"29", "46", "12"}, "46": {"46", "29", "12"},
             "12": {"12", "29", "46"}}


def profile_sido(region) -> str | None:
    text = _text(region)
    return next((code for prefix, code in PROFILE_SIDO if text.startswith(prefix)), None)


def korean_age(birth, today: str) -> int | None:
    born, now = _day(birth), _day(today)
    if not born or not now:
        return None
    b, t = date.fromisoformat(born), date.fromisoformat(now)
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


def assess_policy(rule: dict | None, basic: dict | None, today: str) -> list[dict]:
    """정책 조건과 사용자 기본 프로필을 비교한다. 결과는 참고용이고 최종 자격은 운영기관 심사로 정해진다.

    m: ok(충족) / fail(불충족) / check(증빙 확인 필요) / unknown(프로필 정보 없음)
    """
    if not rule:
        return [{"label": "자격 조건", "m": "unknown", "note": "조건 데이터 없음"}]
    basic = basic or {}
    rows = []
    lo, hi = rule.get("minAge"), rule.get("maxAge")
    if lo is not None and hi is not None:
        age = korean_age(basic.get("birth_date"), today)
        label = f"만 {lo}~{hi}세"
        rows.append({"label": label, "m": "unknown", "note": "나이 정보 없음"} if age is None
                    else {"label": label, "m": "ok" if lo <= age <= hi else "fail", "note": f"만 {age}세"})
    region = " ".join(x for x in (_text(basic.get("region_sido")), _text(basic.get("region_sigungu"))) if x)
    if rule.get("nationwide"):
        rows.append({"label": "거주지역 전국", "m": "ok"})
    else:
        code = profile_sido(basic.get("region_sido"))
        same = bool(code) and bool(SAME_SIDO.get(code, {code}) & set(rule.get("sidos") or []))
        rows.append({"label": "거주지역", "m": ("ok" if same else "fail") if code else "unknown",
                     "note": region or "지역 정보 없음"})
    if rule.get("incomeLimited"):
        rows.append({"label": "소득 기준", "m": "check", "note": "가구·소득 증빙 필요"})
    return rows


# ------------------------------------------------------------------ 카탈로그
class Catalog:
    """한 시점의 전체 카탈로그. 목록은 화면 탭 순서(적금·예금·대출·정책)와 탭별 기본 정렬을 따른다."""

    def __init__(self, products: list[dict], policies: list[dict], today: str):
        self.today = today
        ordered: dict[str, list[dict]] = {c: [] for c in CATEGORIES}
        for entry in products:
            ordered[entry["item"]["category"]].append(entry)
        for category in ("saving", "deposit", "loan"):
            ordered[category].sort(key=lambda e: (-e["sort_rate"], e["item"]["name"]))
        ordered["policy"] = sorted(policies, key=lambda e: (STATUS_RANK[e["item"]["status"]], _neg(e["updated"])))
        self.entries = [e for c in CATEGORIES for e in ordered[c]]
        self.by_id = {e["item"]["id"]: e for e in self.entries}
        self.disclosure_month = next((e["item"]["source"]["doc"] for e in products), "")

    def search(self, category: str, query: str, open_only: bool) -> tuple[list[dict], dict[str, int]]:
        needle = _text(query).lower()

        def hit(e):
            item = e["item"]
            if open_only and item.get("status") == "마감":
                return False
            if not needle:
                return True
            text = " ".join([item["name"], item["provider"], item["summary"], *item["tags"]]).lower()
            return needle in text

        matched = [e for e in self.entries if hit(e)]
        counts = {c: 0 for c in CATEGORIES}
        for e in matched:
            counts[e["item"]["category"]] += 1
        counts["all"] = len(matched)
        if category != "all":
            matched = [e for e in matched if e["item"]["category"] == category]
        return matched, counts

    def rate_options(self, kind: str, term: int, limit: int) -> list[dict]:
        best: dict[str, dict] = {}
        for e in self.entries:
            for option in e.get("rate_options") or []:
                if option["kind"] != kind or option["term"] != term or option["max"] is None:
                    continue
                current = best.get(option["productId"])
                if current is None or option["max"] > current["max"]:
                    best[option["productId"]] = option
        return sorted(best.values(), key=lambda o: (-o["max"], o["name"]))[:limit]


def _neg(text: str) -> tuple:
    # 최신 갱신일이 먼저 오도록 문자열을 역순 정렬 키로 바꾼다.
    return tuple(-ord(ch) for ch in text)


def build_catalog(product_rows: list[dict], policy_rows: list[dict], today: str) -> Catalog:
    products = [e for e in (build_product(r, today) for r in product_rows) if e]
    policies = [e for e in (build_policy(r, today) for r in policy_rows) if e]
    return Catalog(products, policies, today)


class CatalogCache:
    def __init__(self, loader, ttl: int = CACHE_TTL_SECONDS, clock=time.monotonic, today=today_kst):
        self._loader, self._ttl, self._clock, self._today = loader, ttl, clock, today
        self._lock = threading.Lock()
        self._value: Catalog | None = None
        self._loaded_at = 0.0

    def get(self) -> Catalog:
        with self._lock:
            today = self._today()
            fresh = self._value is not None and self._clock() - self._loaded_at < self._ttl and self._value.today == today
            if not fresh:
                product_rows, policy_rows = self._loader()
                self._value = build_catalog(product_rows, policy_rows, today)
                self._loaded_at = self._clock()
            return self._value
