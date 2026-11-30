"""processed 전처리 데이터 → 프론트 화면용 경량 데이터(src/data/real.gen.ts) 생성.

실행: python3 scripts/build_real_data.py   (frontend 폴더에서)

- 원본(data/processed/*.json, 약 27MB)을 그대로 번들하지 않고, 화면에 필요한 필드만 골라 수십 건으로 줄인다.
- 백엔드 연동 후에는 이 파일 대신 /api/products, /api/policies, /api/checklist 응답을 사용한다.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT.parent / "data" / "processed"
CHUNK_REPORT = ROOT.parent / "chunk_build_report.json"
OUT = ROOT / "src" / "data" / "real.gen.ts"
TODAY = date.today().isoformat()

SIDO = {
    "11": "서울", "26": "부산", "27": "대구", "28": "인천", "29": "광주", "30": "대전", "31": "울산",
    "36": "세종", "41": "경기", "42": "강원", "51": "강원", "43": "충북", "44": "충남", "45": "전북",
    "52": "전북", "46": "전남", "47": "경북", "48": "경남", "50": "제주",
}
FINLIFE = {"name": "금융감독원 금융상품한눈에", "url": "https://finlife.fss.or.kr"}

# 화면에 보여줄 개수
N_DEPOSIT, N_SAVING, N_LOAN, N_POLICY = 6, 8, 6, 12
# 정책 노출 대상: 금융·주거 관련 중분류만
POLICY_MIDDLE = ("취약계층 및 금융지원", "주택 및 거주지", "전월세 및 주거급여 지원")
# 체크리스트로 만들 정책 이름 (데이터에 있는 실제 정책)
CHECKLIST_POLICIES = ["2026 청년 월세 지원", "2026 서울 영테크"]
# 마감됐지만 자주 묻는 정책: 상담에서 "신청 마감"을 근거와 함께 안내하기 위해 포함
CLOSED_BUT_ASKED = ["청년 자산형성 지원(청년도약계좌)"]
# 기본 프로필(목업 사용자) 기준: 서울 거주 만 27세
DEMO_SIDO, DEMO_AGE = "11", 27
NOT_FOR_YOUTH = re.compile(r"키즈|아이|어린이|아동|주니어|자녀|시니어|실버|만\s*(?:1[0-8]|[1-9])세\s*미만")
# 금융목표(저축·주거·자산형성)와 관련 있는 정책을 우선 노출
POLICY_FOCUS = re.compile(r"월세|전세|전월세|주거|주택|자산|저축|적금|통장|계좌|금융|재무|연금|대출|보증|씨앗|채무")


def name(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def load(name: str) -> list[dict]:
    return json.loads((PROCESSED / name).read_text(encoding="utf-8"))["records"]


def clip(text: str | None, n: int = 160) -> str:
    if not text:
        return ""
    t = re.sub(r"\s+", " ", text).strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def lines(text: str | None, n: int = 6) -> list[str]:
    if not text:
        return []
    out = []
    for raw in re.split(r"[\n]|(?<=\S)\s*[ㆍ·•]\s*|\s*\d+\.\s+", text):
        s = re.sub(r"^[\s□■○●ㆍ·•\-※*>]+", "", raw).strip(" ,")
        if len(s) >= 2:
            out.append(clip(s, 80))
    return out[:n]


def ymd(s: str | None) -> str:
    return (s or "")[:10]


def pct(v: float | None) -> str:
    return "-" if v is None else f"연 {v:.2f}%".replace(".00%", "%")


# ---------------------------------------------------------------- 예금·적금
def build_savings_like(kind: str, products: list[dict], rates: list[dict], n: int) -> tuple[list[dict], list[dict]]:
    by_pid = defaultdict(list)
    for r in rates:
        by_pid[r["product_id"]].append(r)

    scored = []
    for p in products:
        rs = by_pid.get(p["product_id"], [])
        r12 = [r for r in rs if r["term_months"] == 12 and r.get("max_rate") is not None]
        if not r12 or p.get("join_restriction_code") != "1":  # 누구나 가입 가능한 상품만
            continue
        if NOT_FOR_YOUTH.search(p["product_name"] + (p.get("eligible_member") or "")):  # 아동·시니어 전용 제외
            continue
        best = max(r12, key=lambda r: r["max_rate"])
        scored.append((best["max_rate"], p, rs, best))
    # 은행·저축은행 고루: 금리순 정렬 후 같은 기관 중복 제거
    scored.sort(key=lambda x: -x[0])
    seen, picked = set(), []
    for item in scored:
        if item[1]["institution_name"] in seen:
            continue
        seen.add(item[1]["institution_name"])
        picked.append(item)
        if len(picked) == n:
            break

    items, rate_opts = [], []
    label = "예금" if kind == "deposit" else "적금"
    for _, p, rs, best in picked:
        terms = sorted({r["term_months"] for r in rs})
        bank = "저축은행" if p["financial_group"] == "savings_bank" else "은행"
        conds = [
            {"label": "기본금리 (12개월)", "value": pct(best["base_rate"])},
            {"label": "최고금리 (12개월)", "value": pct(best["max_rate"])},
            {"label": "이자 계산", "value": best["rate_type"] + (f" · {best['saving_type']}" if best.get("saving_type") else "")},
            {"label": "가입기간", "value": " / ".join(f"{t}개월" for t in terms)},
            {"label": "가입대상", "value": clip(p.get("eligible_member"), 60) or "-"},
            {"label": "가입방법", "value": ", ".join(p.get("join_method") or []) or "-"},
        ]
        if p.get("special_condition") and "없음" not in p["special_condition"]:
            conds.append({"label": "우대조건", "value": clip(p["special_condition"], 220)})
        cautions = ["최고금리는 우대조건을 모두 충족했을 때 기준이에요."]
        if bank == "저축은행":
            cautions.append("저축은행 상품이에요. 예금자보호 한도(1인당 5천만원)를 확인하세요.")
        if p.get("maturity_interest_note"):
            cautions.append("만기 후 이자: " + clip(p["maturity_interest_note"], 90))
        items.append({
            "id": p["product_id"], "category": kind, "name": name(p["product_name"]), "provider": p["institution_name"],
            "summary": f"{p['institution_name']}의 {label} 상품 · {best['rate_type']} · 가입기간 {terms[0]}~{terms[-1]}개월",
            "tags": [label, bank, best["rate_type"]] + ([best["saving_type"]] if best.get("saving_type") else []),
            "highlight": f"최고 {pct(best['max_rate'])} (12개월)",
            "conditions": conds, "cautions": cautions,
            "source": {**FINLIFE, "doc": f"{p['disclosure_month'][:4]}.{p['disclosure_month'][4:]} 공시"},
            "baseDate": ymd(p.get("disclosure_start_date")), "collectedAt": ymd(p.get("institution_submission_datetime")),
            "freshness": "ok" if (p.get("disclosure_end_date") or "9999") >= TODAY else "stale",
            "status": "상시",
        })
        for r in rs:
            rate_opts.append({
                "productId": p["product_id"], "name": name(p["product_name"]), "provider": p["institution_name"], "kind": kind,
                "term": r["term_months"], "base": r["base_rate"], "max": r["max_rate"],
                "compound": r["rate_type"] == "복리",
            })
    return items, rate_opts


# ---------------------------------------------------------------- 전세대출
def build_loans(products: list[dict], rates: list[dict], n: int) -> list[dict]:
    by_pid = defaultdict(list)
    for r in rates:
        by_pid[r["product_id"]].append(r)
    scored = []
    for p in products:
        rs = [r for r in by_pid.get(p["product_id"], []) if r.get("min_rate") is not None]
        if rs:
            scored.append((min(r["min_rate"] for r in rs), p, rs))
    scored.sort(key=lambda x: x[0])
    items = []
    for lo, p, rs in scored[:n]:
        hi = max(r["max_rate"] for r in rs if r.get("max_rate") is not None)
        conds = [{"label": f"{r['rate_type']} · {r['repayment_type']}", "value": f"연 {r['min_rate']}~{r['max_rate']}%"} for r in rs]
        conds += [
            {"label": "대출한도", "value": clip(p.get("loan_limit_raw"), 80) or "-"},
            {"label": "중도상환수수료", "value": clip(p.get("early_repayment_fee"), 120) or "-"},
            {"label": "연체이자율", "value": clip(p.get("late_payment_rate"), 80) or "-"},
            {"label": "부대비용", "value": clip(p.get("loan_cost"), 120) or "-"},
        ]
        items.append({
            "id": p["product_id"], "category": "loan", "name": name(p["product_name"]), "provider": p["institution_name"],
            "summary": f"{p['institution_name']} 전세자금대출 · 가입방법 {', '.join(p.get('join_method') or []) or '-'}",
            "tags": ["전세대출"] + sorted({r["rate_type"] for r in rs}),
            "highlight": f"연 {lo}~{hi}%",
            "conditions": conds,
            "cautions": ["금리·한도는 개인 신용과 심사 결과에 따라 달라져요. 승인 여부는 금융회사가 확정해요."],
            "source": {**FINLIFE, "doc": f"{p['disclosure_month'][:4]}.{p['disclosure_month'][4:]} 공시"},
            "baseDate": ymd(p.get("disclosure_start_date")), "collectedAt": ymd(p.get("institution_submission_datetime")),
            "freshness": "ok" if (p.get("disclosure_end_date") or "9999") >= TODAY else "stale",
            "status": "상시",
        })
    return items


# ---------------------------------------------------------------- 청년정책
def sidos(r: dict) -> list[str]:
    return sorted({c[:2] for c in (r.get("region_code") or [])})


def region_label(codes: list[str]) -> str:
    names = sorted({SIDO.get(c, c) for c in codes})
    if len(names) >= 15:
        return "전국"
    return ", ".join(names) if names else "-"


def policy_status(r: dict) -> str:
    if r["application_period_code"] == "0057002":
        return "상시" if (r.get("business_end_date") or "9999") >= TODAY else "마감"
    if r["application_period_code"] == "0057003":
        return "마감"
    end = r.get("application_end_date")
    return "모집중" if end and end >= TODAY else "마감"


def policy_url(r: dict) -> str:
    return r.get("application_url") or r.get("reference_url_1") or "https://www.youthcenter.go.kr"


def build_policy_item(r: dict) -> dict:
    st = policy_status(r)
    period = (
        f"{r['application_start_date'] or '?'} ~ {r['application_end_date']}" if r.get("application_end_date")
        else "상시" if r["application_period_code"] == "0057002" else "-"
    )
    conds = [
        {"label": "연령", "value": f"만 {r['min_age']}~{r['max_age']}세" if r.get("min_age") is not None else "제한 없음"},
        {"label": "거주지역", "value": region_label(sidos(r))},
        {"label": "소득", "value": clip(r.get("income_condition_note"), 140) or ("제한 없음" if (r.get("income_condition_normalized") or {}).get("code") == "0043001" else "공고 확인")},
        {"label": "신청기간", "value": period},
        {"label": "지원내용", "value": clip(r.get("support_content"), 220) or "-"},
    ]
    if r.get("application_method"):
        conds.append({"label": "신청방법", "value": clip(r["application_method"], 140)})
    if r.get("submission_document"):
        conds.append({"label": "제출서류", "value": clip(r["submission_document"], 160)})
    cautions = [clip(x, 140) for x in (r.get("additional_application_condition"), r.get("participation_target")) if x]
    first = lines(r.get("support_content"), 1)
    return {
        "id": r["policy_id"], "category": "policy", "name": name(r["policy_name"]),
        "provider": r.get("operating_institution") or r.get("supervising_institution") or "-",
        "summary": clip(r.get("policy_description"), 120),
        "tags": [x for x in [r.get("middle_category"), region_label(sidos(r))] if x],
        "highlight": clip(first[0], 48) if first else (r.get("middle_category") or ""),
        "conditions": conds, "cautions": cautions or ["세부 자격은 공식 공고에서 확인하세요."],
        "source": {"name": "온통청년", "url": policy_url(r), "doc": f"정책 ID {r['policy_id']}"},
        "baseDate": ymd(r.get("updated_at")), "collectedAt": ymd(r.get("updated_at")),
        "freshness": "ok" if st != "마감" else "stale",
        "status": st,
    }


def policy_rule(r: dict) -> dict:
    codes = sidos(r)
    return {
        "minAge": r.get("min_age"), "maxAge": r.get("max_age"),
        "sidos": codes, "nationwide": len(codes) >= 15,
        "incomeLimited": (r.get("income_condition_normalized") or {}).get("code") != "0043001",
    }


def build_policies(policies: list[dict], n: int) -> tuple[list[dict], list[dict]]:
    def fits(r: dict) -> bool:
        codes = sidos(r)
        return (
            (r.get("middle_category") or "") in POLICY_MIDDLE
            and policy_status(r) != "마감"
            and (codes == [DEMO_SIDO] or len(codes) >= 15)  # 서울 전용 또는 전국 정책
            and (r.get("min_age") or 0) <= DEMO_AGE <= (r.get("max_age") or 99)
        )

    picked = sorted(
        [r for r in policies if fits(r)],
        key=lambda r: (bool(POLICY_FOCUS.search(r["policy_name"])), sidos(r) == [DEMO_SIDO], r.get("updated_at") or ""),
        reverse=True,
    )
    must = [next(r for r in policies if r["policy_name"] == nm) for nm in CHECKLIST_POLICIES]
    ids = {r["policy_id"] for r in must}
    chosen = must + [r for r in picked if r["policy_id"] not in ids][: n - len(must)]
    chosen += [next(r for r in policies if r["policy_name"] == nm) for nm in CLOSED_BUT_ASKED]
    return chosen, picked


def build_checklist(r: dict) -> dict:
    items = []
    add = lambda label, kind: items.append({"id": f"{r['policy_id']}-{len(items) + 1}", "label": label, "kind": kind, "done": False})
    if r.get("min_age") is not None:
        add(f"연령 만 {r['min_age']}~{r['max_age']}세 확인", "자격")
    add(f"거주지역 {region_label(sidos(r))} 확인", "자격")
    if (r.get("income_condition_normalized") or {}).get("code") != "0043001":
        add("소득 기준 확인: " + clip(r.get("income_condition_note"), 60), "자격")
    for x in lines(r.get("additional_application_condition"), 2):
        add(x, "자격")
    docs = lines(r.get("submission_document"), 5)
    for x in docs:
        add(x, "서류")
    if not docs:
        add("제출서류는 공식 공고에서 확인", "서류")
    for x in lines(r.get("application_method"), 4):
        add(x, "절차")
    return {
        "id": "cl-" + r["policy_id"], "title": r["policy_name"], "infoId": r["policy_id"],
        "deadline": r.get("application_end_date") or "상시", "url": policy_url(r), "items": items,
    }


# ---------------------------------------------------------------- main
def main() -> None:
    deposits, deposit_items_rates = build_savings_like("deposit", load("deposit_products.json"), load("deposit_rates.json"), N_DEPOSIT)
    savings, saving_rates = build_savings_like("saving", load("savings_products.json"), load("savings_rates.json"), N_SAVING)
    loan_products, loan_rates = load("loan_products.json"), load("loan_rates.json")
    loans = build_loans(loan_products, loan_rates, N_LOAN)
    all_policies = load("youth_policy.json")
    chosen, eligible = build_policies(all_policies, N_POLICY)
    policies = [build_policy_item(r) for r in chosen]
    rules = {r["policy_id"]: policy_rule(r) for r in chosen}
    checklist = [build_checklist(r) for r in chosen if r["policy_name"] in CHECKLIST_POLICIES]

    quality = json.loads((PROCESSED / "data_quality_report.json").read_text(encoding="utf-8"))["datasets"]
    chunk = json.loads(CHUNK_REPORT.read_text(encoding="utf-8")) if CHUNK_REPORT.exists() else {}
    deposit_products = load("deposit_products.json")
    info = {
        "disclosureMonth": deposit_products[0]["disclosure_month"],
        "generatedAt": TODAY,
        "datasets": [
            {"key": "deposit", "label": "정기예금", "source": "금융상품한눈에", "records": len(deposit_products), "options": len(load("deposit_rates.json")), "chunks": chunk.get("dataset_counts", {}).get("deposit")},
            {"key": "saving", "label": "적금", "source": "금융상품한눈에", "records": len(load("savings_products.json")), "options": len(load("savings_rates.json")), "chunks": chunk.get("dataset_counts", {}).get("savings")},
            {"key": "loan", "label": "전세자금대출", "source": "금융상품한눈에", "records": len(loan_products), "options": len(loan_rates), "chunks": chunk.get("dataset_counts", {}).get("loan")},
            {"key": "policy", "label": "청년정책", "source": "온통청년", "records": len(all_policies), "options": None, "chunks": chunk.get("dataset_counts", {}).get("youth_policy")},
        ],
        "chunkTotal": chunk.get("chunk_count"),
        "issues": {
            "loanRateRangeViolations": quality.get("loan", {}).get("rate_range_violation_count", 0),
            "loanAverageRateMissing": quality.get("loan", {}).get("average_rate_missing_count", 0),
        },
        "eligiblePolicyCountForDemo": len(eligible),
    }

    ts = [
        "// ⚙️ 자동 생성 파일: scripts/build_real_data.py 로 다시 만드세요. 직접 수정하지 마세요.",
        f"// 원천: data/processed (공시월 {info['disclosureMonth']}) · 생성일 {TODAY}",
        "import type { ChecklistGroup, InfoItem } from './mock'",
        "",
        "export type RateOption = { productId: string; name: string; provider: string; kind: 'deposit' | 'saving'; term: number; base: number | null; max: number | null; compound: boolean }",
        "export type PolicyRule = { minAge: number | null; maxAge: number | null; sidos: string[]; nationwide: boolean; incomeLimited: boolean }",
        "",
        f"export const DATA_INFO = {json.dumps(info, ensure_ascii=False, indent=2)} as const",
        "",
        f"export const infoItems: InfoItem[] = {json.dumps(deposits + savings + loans + policies, ensure_ascii=False, indent=1)}",
        "",
        f"export const rateOptions: RateOption[] = {json.dumps(saving_rates + deposit_items_rates, ensure_ascii=False)}",
        "",
        f"export const policyRules: Record<string, PolicyRule> = {json.dumps(rules, ensure_ascii=False)}",
        "",
        f"export const realChecklist: ChecklistGroup[] = {json.dumps(checklist, ensure_ascii=False, indent=1)}",
        "",
    ]
    OUT.write_text("\n".join(ts), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB): "
          f"예금 {len(deposits)} · 적금 {len(savings)} · 대출 {len(loans)} · 정책 {len(policies)} · 체크리스트 {len(checklist)}")


if __name__ == "__main__":
    main()
