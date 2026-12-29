"""전문 검색 Agent의 공통 실행기: 조회, 조건 검사, 의미 판단, 근거 보존."""
from __future__ import annotations

import json
import math
from copy import deepcopy
from datetime import date, datetime
from typing import Any
from urllib.parse import urlsplit

from .contracts import Domain, Searcher, Selector, rate_option_evidence_matches
from .display_details import HIT_KEY, KEY as DISPLAY_DETAILS, optional_display, public_display_details
from agent.dev_evaluation.trace import capture as dev_evaluation_trace
from .profile_context import project_profile
from agent.contracts.search_spec import (
    compare, normalize_spec, resolve_spec, UnresolvedReference, RECORDS, PLANNING, SearchSpecError,
    delegated, executable_request, merge_delegated,
)
from agent.contracts.retrieval import fact_matches_target
from .validation import candidate_order, filter_and_order, enrich_policy_benefits, validate_facts, validate_constraint_checks, organization_applicant
from .retrieval_stability import order_policy_hits, policy_amount_order_requested
from .catalog_conditions import KEY as CATALOG_CONDITIONS, SCOPE as CATALOG_SCOPE, catalog_records, unresolved_eligibility, grounded_review_checks

IDENTITY = ("task_id", "run_id", "plan_revision", "scenario_id")
PROFILE_FIELDS = {
    "policy": {"basic_profile.age", "basic_profile.region_sido", "basic_profile.region_sigungu",
               "basic_profile.employment_status", "basic_profile.household_size", "basic_profile.owns_home",
               "basic_profile.marital_status", "financial_profile.annual_gross_income_krw"},
    "product": {"basic_profile.risk_tolerance", "basic_profile.employment_status", "basic_profile.owns_home",
                "basic_profile.age", "basic_profile.region_sido", "basic_profile.region_sigungu",
                "financial_profile.monthly_living_expenses_krw", "financial_profile.available_assets_krw", "financial_profile.monthly_net_income_krw",
                "financial_profile.annual_gross_income_krw", "financial_profile.total_debt_krw",
                "financial_profile.monthly_debt_payment_krw"},
}
CLARIFICATION_FIELDS = {domain: (fields - {"basic_profile.age"}) | {"basic_profile.birth_date"}
                        for domain, fields in PROFILE_FIELDS.items()}
MAX_POOL = 10
MAX_CONTEXT_BYTES = 80_000
REVIEW_REGION_LABELS = 5  # 판단 입력에 남길 정책 대상 지역 이름 수(전체 개수는 region_label_count)
FACT_LIMIT = {'max_targets': 10, 'max_records': 30}
_OUTCOME_RANK = {'found': 3, 'partial': 2, 'no_match': 1, 'unsupported_scope': 1}


def korea_today() -> date:
    from datetime import timedelta, timezone
    return datetime.now(timezone(timedelta(hours=9))).date()


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _get(profile: dict, path: str) -> Any:
    node = profile
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def _equals(a: Any, b: Any) -> bool:
    return (type(a) is type(b) or (_number(a) and _number(b))) and a == b


def _check(condition: dict, profile: dict) -> str:
    actual = _get(profile, condition["field"])
    expected, op = condition["value"], condition["op"]
    if actual is None or op == "manual":
        return "unknown"
    if op == "eq":
        if type(actual) is not type(expected) and not (_number(actual) and _number(expected)):
            return "unknown"
        return "matched" if _equals(actual, expected) else "not_matched"
    if op == "in":
        if not any(type(actual) is type(v) or (_number(actual) and _number(v)) for v in expected):
            return "unknown"
        return "matched" if any(_equals(actual, v) for v in expected) else "not_matched"
    if not (_number(actual) and _number(expected)):
        return "unknown"
    return "matched" if (actual >= expected if op == "min" else actual <= expected) else "not_matched"


POLICY_OPEN_ENDED_CHECK = "신청 종료일이 공시되지 않아 현재 모집 여부 확인 필요"
POLICY_NO_VERIFIED_CHECK = "사용자 정보로 확인한 자격 조건이 없어 신청 요건 원문 확인 필요"


def _eligibility(hit: dict, profile: dict) -> dict:
    checks = [{**{k: c[k] for k in ("field", "op", "value", "label", "evidence_ref")},
               "status": _check(c, profile)} for c in hit["conditions"]]
    matched = [c["label"] for c in checks if c["status"] == "matched"]
    failed = [c["label"] for c in checks if c["status"] == "not_matched"]
    unknown = [c["label"] for c in checks if c["status"] == "unknown"]
    catalog_unknown = unresolved_eligibility(hit)
    if catalog_unknown is None:
        # Old/custom retrievers without a successful detail-read assessment.
        if not hit["conditions_complete"]:
            unknown.append("전체 가입·신청 요건의 원문 확인 필요")
        if hit["availability"] == "unknown":
            unknown.append("현재 신청·판매 여부 확인 필요")
    else:
        unknown.extend(catalog_unknown)  # availability is a separate field
    if (hit.get("domain") == "policy" and hit["availability"] in ("active", "unknown")
            and not (hit.get("key_attributes") or {}).get("application_end_date")
            and "현재 신청·판매 여부 확인 필요" not in unknown):
        # 신청 종료일이 공시되지 않은 정책(대부분 '상시')은 지금 모집 중인지 근거가 없다.
        # 나이·지역이 맞아도 '가능'으로 확정하지 않는다.
        unknown.append(POLICY_OPEN_ENDED_CHECK)
    region = (hit.get("key_attributes") or {}).get("region_match") or {}
    if region.get("status") == "different_area":
        # Coverage outside the user's area is not a proven residence rule: check, never reject.
        names = list(region.get("region_labels") or [])
        labels = ", ".join(names[:3]) + (f" 외 {len(names) - 3}곳" if len(names) > 3 else "")
        unknown.append("거주 지역 요건 확인 필요" + (f" (정책 대상 지역: {labels})" if labels else ""))
    if hit["availability"] in ("expired", "upcoming"):
        failed.append("신청 또는 판매 종료" if hit["availability"]=="expired" else "신청 또는 판매 시작 전")
    if hit.get("domain") == "policy" and not failed and not unknown and not matched and not any(
            r["field"] == "income_condition_note" and r["status"] == "no_restriction" for r in catalog_records(hit) or []):
        # 나이·소득 등 사용자 정보와 대조한 조건이 없고 '조건 없음'이 명시되지도 않았으면
        # (연령 표시 N + 소득 원문 미기재) '가능'으로 확정할 근거가 없다.
        unknown.append(POLICY_NO_VERIFIED_CHECK)
    status = "ineligible" if failed else "needs_check" if unknown else "eligible"
    return {"status": status, "checks": checks, "matched_conditions": matched,
            "unverified_conditions": unknown, "unmatched_conditions": failed,
            **({"assessment_scope": CATALOG_SCOPE} if catalog_unknown is not None else {})}


def _metric_refs(value: Any, refs: set[str]) -> None:
    if isinstance(value, dict):
        if "evidence_ref" in value and (not _text(value["evidence_ref"]) or value["evidence_ref"] not in refs):
            raise ValueError("invalid evidence reference")
        if "value" in value and value["value"] is not None and (not _text(value.get("evidence_ref")) or not _text(value.get("unit"))):
            raise ValueError("metric requires evidence and unit")
        for v in value.values(): _metric_refs(v, refs)
    elif isinstance(value, list):
        for v in value: _metric_refs(v, refs)


def _url(value: Any) -> bool:
    if not _text(value):
        return False
    parsed = urlsplit(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and not parsed.username and not parsed.password


def _validate_hit(row: Any, domain: Domain) -> dict:
    """One retriever hit, normalized; raises ValueError when it cannot be grounded."""
    if not isinstance(row, dict) or row.get("domain") != domain:
        raise ValueError("wrong search domain")
    if not all(_text(row.get(k)) for k in ("source_id", "name", "category")):
        raise ValueError("missing hit identity")
    if not _strings(row.get("evidence_refs")) or not row["evidence_refs"]:
        raise ValueError("missing evidence")
    if row.get("availability") not in ("active", "expired", "upcoming", "unknown") or type(row.get("conditions_complete")) is not bool:
        raise ValueError("invalid eligibility metadata")
    refs = set(row["evidence_refs"])
    if not isinstance(row.get("key_attributes"), dict) or not isinstance(row.get("conditions"), list):
        raise ValueError("invalid attributes or conditions")
    _metric_refs(row["key_attributes"], refs)
    if CATALOG_CONDITIONS in row["key_attributes"] and catalog_records(row) is None:
        raise ValueError("invalid catalog condition assessment")
    if domain == "policy" and not isinstance(row["key_attributes"].get("benefits"), list):
        raise ValueError("policy benefits must be a list (empty if unknown)")
    for c in row["conditions"]:
        if (not isinstance(c, dict) or not all(k in c for k in ("field", "op", "value", "label", "evidence_ref"))
            or not _text(c["field"]) or not _text(c["label"]) or not _text(c["evidence_ref"]) or c["evidence_ref"] not in refs
            or c["op"] not in ("eq", "in", "min", "max", "manual")):
            raise ValueError("invalid condition")
        if c["op"] != "manual" and c["field"] not in PROFILE_FIELDS[domain]:
            raise ValueError("unsupported automatic condition; use manual")
        if c["op"] in ("min", "max") and not _number(c["value"]):
            raise ValueError("invalid numeric condition")
        if c["op"] == "eq" and type(c["value"]) not in (str, int, float, bool):
            raise ValueError("invalid equality condition")
        if c["op"] == "in" and (not isinstance(c["value"], list) or not c["value"] or any(type(v) not in (str, int, float, bool) for v in c["value"])):
            raise ValueError("invalid membership condition")
    if "review_text" in row:
        if not isinstance(row["review_text"], list) or any(
            not isinstance(t, dict) or not _text(t.get("field")) or not _text(t.get("text"))
            or t.get("evidence_ref") not in refs for t in row["review_text"]):
            raise ValueError("invalid review text or evidence")
    if "as_of" in row:
        date.fromisoformat(row["as_of"])
    if "linked_ids" in row and not _strings(row["linked_ids"]):
        raise ValueError("invalid linked IDs")
    allowed = ("domain", "source_id", "name", "category", "key_attributes", "evidence_refs",
               "availability", "conditions", "conditions_complete", "official_url", "application_url", "as_of", "linked_ids", "review_text")
    clean = {k: deepcopy(row[k]) for k in allowed if k in row}
    # An unsafe link is withheld, not a reason to lose the source record.
    for key in ("official_url", "application_url"):
        if key in clean and not _url(clean[key]):
            clean.pop(key)
    json.dumps(clean, ensure_ascii=False, allow_nan=False)
    snapshot = optional_display(public_display_details, row.get(HIT_KEY), clean)
    if snapshot is not None: clean[HIT_KEY] = snapshot
    return clean


def _validate_hits(raw: Any, domain: Domain, limit: int) -> tuple[list[dict], int]:
    """Strict pool contract, per-hit isolation.

    The pool itself (type, size) must be valid. A malformed, ungrounded or duplicate
    hit is dropped and counted; one bad source record no longer fails the search.
    """
    if not isinstance(raw, list) or len(raw) > limit:
        raise ValueError("invalid search pool")
    seen = set()
    hits = []
    for row in raw:
        try:
            clean = _validate_hit(row, domain)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if clean["source_id"] in seen:
            continue
        seen.add(clean["source_id"])
        hits.append(clean)
    return hits, len(raw) - len(hits)


MAX_REASON_CHARS = 350
MAX_REVIEW_CHECKS = 8


def _selected_item(item: Any, hits: dict, seen: set, mode: str) -> dict | None:
    """One selected item, normalized, or None when it cannot be grounded in `hits`.

    Item-level problems never invalidate the other, valid selections: an unknown,
    duplicate or ineligible ID, or a caveat citing evidence the hit does not have,
    removes only that candidate (it is not recommended without grounded caveats).
    """
    if not isinstance(item, dict) or not _text(item.get("source_id")) or not _text(item.get("reason")):
        return None
    sid = item["source_id"]
    if sid not in hits or sid in seen:
        return None
    notes = item.get("review_checks", [])
    if not isinstance(notes, list) or len(notes) > MAX_REVIEW_CHECKS or any(
            not isinstance(n, dict) or not _text(n.get("condition"))
            or n.get("evidence_ref") not in hits[sid]["evidence_refs"] for n in notes):
        return None
    if mode == "recommendations" and hits[sid]["eligibility"]["status"] == "ineligible":
        return None
    reason = item["reason"].strip()
    if len(reason) > MAX_REASON_CHARS:
        reason = reason[:MAX_REASON_CHARS - 1].rstrip() + "…"
    clean = {**item, "reason": reason,
             "review_checks": [{**n, "condition": n["condition"].strip()[:MAX_REASON_CHARS]} for n in notes]}
    seen.add(sid)
    return clean


_CONFIRMED_ORDER = {'eligible': 0, 'needs_check': 1}


def _confirmed_first(candidate: dict) -> int:
    """같은 정렬 값 안에서 '가능' → '확인 필요' → 그 밖의 순서."""
    return _CONFIRMED_ORDER.get((candidate.get('eligibility') or {}).get('status'), 2)


LIMIT_NOTES = {'monthly_limit_krw': '월 납입 한도는 상품 공시에서 추가 확인이 필요합니다.',
               'principal_limit_krw': '예치 한도는 상품 공시에서 추가 확인이 필요합니다.',
               'min_subscription_amount_krw': '최소 가입 금액은 상품 공시에서 추가 확인이 필요합니다.'}


def _validate_decision(decision: Any, hits: dict, limit: int, domain: Domain, profile: dict) -> tuple[str, list[dict], list[str], int]:
    """Strict mode-level contract, tolerant item-level filtering.

    Returns (mode, selected, needed_fields, dropped_count). Raises only when the
    decision itself is unusable: bad mode/fields, or every selected item invalid.
    """
    if not isinstance(decision, dict) or decision.get("mode") not in ("recommendations", "facts", "no_match", "needs_input"):
        raise ValueError("invalid selection mode")
    mode = decision["mode"]
    raw, needed = decision.get("selected"), decision.get("needed_fields")
    if not isinstance(raw, list) or not _strings(needed):
        raise ValueError("invalid selection list")
    if mode in ("no_match", "needs_input") and raw or mode in ("recommendations", "facts") and not raw:
        raise ValueError("selection inconsistent with mode")
    if mode == "needs_input":
        # Ask only for allowed fields that are still empty; a field already known
        # (e.g. stated in this consultation) is dropped instead of re-asked.
        needed = [f for f in dict.fromkeys(needed) if f in CLARIFICATION_FIELDS[domain]
                  and _get(profile, "basic_profile.age" if f == "basic_profile.birth_date" else f) is None][:3]
        if not needed:
            raise ValueError("invalid clarification field")
    elif needed:
        raise ValueError("unexpected clarification")
    seen: set = set()
    valid = [x for x in (_selected_item(item, hits, seen, mode) for item in raw) if x is not None]
    if raw and not valid:
        raise ValueError("no valid selected item")
    # `dropped` counts only ungrounded items, not those trimmed by the limit.
    return mode, valid[:limit], list(dict.fromkeys(needed)), len(raw) - len(valid)


def _candidate(hit: dict, reason: str, rank: int) -> dict:
    domain = hit["domain"]
    item = {"candidate_id": f'{domain}:{hit["source_id"]}',
            "policy_id" if domain == "policy" else "product_id": hit["source_id"],
            "name": hit["name"], "policy_category" if domain == "policy" else "product_type": hit["category"],
            "rank": rank, "summary_reason": reason, "eligibility": deepcopy(hit["eligibility"]),
            "key_attributes": deepcopy(hit["key_attributes"]), "availability": hit["availability"],
            "evidence_refs": list(dict.fromkeys(hit["evidence_refs"]))}
    for key in ("official_url", "application_url", "as_of", "selected_rate_option_id", "disclosure_id"):
        if key in hit:
            item[key] = hit[key]
    item["linked_product_ids" if domain == "policy" else "linked_policy_ids"] = list(dict.fromkeys(hit.get("linked_ids", [])))
    return item


def _prepare_profile(domain,payload,today):
    profile=project_profile(domain,payload['profile_view'])
    for answers in payload.get('extra_answers',{}).values():
        for field,value in answers.items():
            allowed=PROFILE_FIELDS[domain]|CLARIFICATION_FIELDS[domain]
            path=field if field in allowed else next((p for p in allowed if p.rsplit('.',1)[1]==field),None)
            if path is None or value is None: continue
            section,key=path.split('.')
            current=_get(profile,path)
            if current is not None and not _equals(current,value): raise ValueError('conflicting resolved answer')
            profile.setdefault(section,{})[key]=deepcopy(value)
    basic=profile['basic_profile']; born=basic.pop('birth_date',None)
    if born is not None:
        birth=date.fromisoformat(born) if isinstance(born,str) else born
        if birth>today: raise ValueError('invalid birth date')
        age=today.year-birth.year-((today.month,today.day)<(birth.month,birth.day))
        if basic.get('age') is not None and not _equals(basic['age'],age): raise ValueError('conflicting age')
        basic['age']=age
    if 'age' in basic and basic['age'] is not None and (type(basic['age']) is not int or not 0<=basic['age']<=120): raise ValueError('invalid age')
    return profile


def _public_profile(profile):
    out=deepcopy(profile)
    out.pop('holding_baseline',None)
    out.pop('notes',None)
    return out


def _review_profile(profile):
    out=_public_profile(profile)
    out.pop('baseline_ref',None)
    for name in RECORDS.values():
        records=out['financial_profile'].get(name)
        if isinstance(records,list):
            for row in records:
                for key in ('contract_snapshot_ref','early_termination_terms','early_repayment_terms'):
                    row.pop(key,None)
    return out


def _profile_facts(profile,spec):
    """State contract values are user-reported, not verified from the current catalog."""
    facts=[]
    for target in spec.get('targets',[]):
        kind=target['kind']
        if kind not in RECORDS: continue
        rows=profile['financial_profile'].get(RECORDS[kind]) or []
        found=[r for r in rows if r.get(kind)==target['id']]
        if len(found)!=1: raise UnresolvedReference('PRIVATE_TARGET_UNRESOLVED')
        row=found[0]
        for field in spec['fact_fields']:
            if len(facts)>=30: break
            v=row.get(field)
            if v is None: continue
            fact={'fact_id':f'profile:{kind}:{target["id"]}:{field}', 'entity_ref':{'kind':kind,'id':target['id']}, 'field':field,'status':'user_reported','value':deepcopy(v),'source_kind':'user_report'}
            if field.endswith('_krw'): fact['unit']='KRW'
            if field=='annual_rate_pct': fact['unit']='%/year'
            facts.append(fact)
    return facts


def _fact_refs(fact):
    """Preserve verified per-option refs as well as the containing fact's evidence."""
    refs=[fact['evidence_ref']] if _text(fact.get('evidence_ref')) else []
    if fact.get('status')!='verified' or fact.get('source_kind')!='catalog' or fact.get('field')!='rate_options' or not isinstance(fact.get('value'),list):
        return refs
    for option in fact['value']:
        if not isinstance(option,dict) or not _text(option.get('rate_option_id')): continue
        for field in ('base_rate','max_rate','min_rate','average_rate','term_months'):
            metric=option.get(field)
            if isinstance(metric,dict) and _number(metric.get('value')) and metric.get('unit')==('month' if field=='term_months' else '%/year') and rate_option_evidence_matches(metric.get('evidence_ref'),option['rate_option_id'],field):
                refs.append(metric['evidence_ref'])
    return refs


def _interpretation_needed(spec):
    """A user-named target is an interpretation the agent plans (institution vs product name, spelling)."""
    return any(t['kind'].endswith('_name') for t in spec.get('targets', []))


# 정책 카탈로그에는 'eligibility_conditions' 값이 따로 없다. 자격 정보는 이 필드들에 있다.
_POLICY_ELIGIBILITY_FIELDS = ('min_age', 'max_age', 'income_condition_note')
_NAME_FIELD = {'product_name': 'product_name', 'policy_name': 'policy_name'}


def _complete_fact_fields(spec):
    """이름 지정 사실 조회가 '대상을 찾았다'는 근거 없이 0건이 되지 않게 조회 필드를 채운다.

    - 이름으로 지정한 대상에는 이름 필드를 넣는다. 다른 필드가 모두 비어 있어도 대상
      확인 사실이 남는다(계획이 'eligibility_conditions'만 요청해 0건이 되던 문제).
    - 정책의 'eligibility_conditions'는 카탈로그 값이 없으므로 나이·소득 조건 필드를 함께 요청한다.
    """
    if spec.get('mode') == 'recommendations' or not isinstance(spec.get('fact_fields'), list):
        return spec
    kinds = {t.get('kind') for t in spec.get('targets') or [] if isinstance(t, dict)}
    extra = [_NAME_FIELD[k] for k in sorted(kinds & set(_NAME_FIELD))]
    if 'eligibility_conditions' in spec['fact_fields'] and kinds & {'policy_name', 'policy_id'}:
        extra += list(_POLICY_ELIGIBILITY_FIELDS)
    fields = list(dict.fromkeys([*spec['fact_fields'], *extra]))[:30]
    return spec if fields == spec['fact_fields'] else {**spec, 'fact_fields': fields}


def _planned_payload(payload, request, spec):
    """The task payload for one planned spec. A Supervisor budget (mode given) is kept as dispatched."""
    out = {**payload, 'search_spec': spec}
    if not request.get('mode'):
        out['candidate_limit'] = 0 if spec['mode'] == 'facts' else spec.get('requested_limit', 3)
        out.pop('fact_limit', None)
    if spec['mode'] != 'recommendations':
        out.setdefault('fact_limit', deepcopy(FACT_LIMIT))
    return out


def _score(result):
    data = result.get('data') or {}
    return (result.get('status') == 'completed', _OUTCOME_RANK.get((data.get('search_meta') or {}).get('outcome'), 0),
            len(data.get('candidates') or []) + len(data.get('facts') or []))


def _merge_recommendations(first, second, limit):
    """재계획 전후의 추천 결과를 합친다. 첫 결과를 앞에 두고 재계획에서 새로 찾은 후보만 한도까지 붙인다.

    둘 중 하나만 고르면 버린 쪽에만 있던 후보를 잃는다(정책 평가에서 정답을 잃은 경우가
    9회 중 6회). 두 결과의 후보는 같은 검증을 거쳤으므로 판정은 그대로 둔다. 붙일 후보가
    없으면 None.
    """
    a, b = first['data'], second['data']
    seen = {c['candidate_id'] for c in a['candidates']}
    room = max(limit - len(a['candidates']), 0)
    added = [deepcopy(c) for c in b['candidates'] if c['candidate_id'] not in seen][:room]
    if not added:
        return None
    out = deepcopy(first); data = out['data']
    data['candidates'] = [*data['candidates'], *added]
    for rank, c in enumerate(data['candidates'], 1):
        c['rank'] = rank
    display = b.get(DISPLAY_DETAILS) or {}
    for c in added:
        if c['candidate_id'] in display:
            data.setdefault(DISPLAY_DETAILS, {})[c['candidate_id']] = deepcopy(display[c['candidate_id']])
    out['evidence_refs'] = list(dict.fromkeys([*out['evidence_refs'], *(r for c in added for r in c['evidence_refs'])]))
    meta = data['search_meta']; count = len(data['candidates'])
    outcomes = [m.get('outcome') for m in (a['search_meta'], b['search_meta'])]
    for key in ('retrieved_count', 'reviewed_count', 'excluded_count', 'unknown_filter_count'):
        meta[key] += b['search_meta'][key]
    meta['selected_count'] = count
    meta['outcome'] = 'found' if count >= limit else max(outcomes, key=lambda o: _OUTCOME_RANK.get(o, 0))
    out['summary'] = f'추천 후보 {count}개 및 조사 사실 {len(data["facts"])}건을 반환했습니다.'
    out['warnings'] = list(dict.fromkeys([*out['warnings'], *second.get('warnings', [])]))
    return out


def _combine_facts(rows):
    # Different search routes can assign different IDs to the same entity and field.
    records, identities, entities, issues = {}, {}, set(), []
    for row in rows:
        for fact in row['facts']:
            entity = (fact['entity_ref']['kind'], fact['entity_ref']['id'])
            key = (*entity, fact['field'])
            previous = records.get(key)
            if identities.get(fact['fact_id'], key) != key:
                issues.append('SEARCH_FACTS_DROPPED')
                continue
            if previous:
                if previous['status'] == 'conflicting' or fact['status'] == 'unknown':
                    continue
                if previous['status'] != 'unknown':
                    if previous['value'] == fact['value'] and previous.get('unit') == fact.get('unit'):
                        continue
                    fact = {**previous, 'value': None, 'status': 'conflicting'}
                    issues.append('FACTS_INCOMPLETE_OR_AMBIGUOUS')
            elif (len(records) >= FACT_LIMIT['max_records']
                  or (entity not in entities and len(entities) >= FACT_LIMIT['max_targets'])):
                issues.append('SEARCH_FACT_BUDGET_EXHAUSTED')
                continue
            identities[fact['fact_id']] = key
            entities.add(entity)
            records[key] = fact
    return list(records.values()), issues


def _combine_plans(results, limit):
    """Keep independent plan rankings, sharing one task's candidate and fact budgets."""
    from itertools import zip_longest

    rows = [r['data'] for r in results]
    metas = [row['search_meta'] for row in rows]
    out = deepcopy(max(results, key=_score))
    data = out['data']
    meta = data['search_meta']
    meta['executed_specs'] = [m['executed_spec'] for m in metas]
    meta['executed_spec'] = meta['executed_specs'][0]
    meta['plan_outcomes'] = [m['outcome'] for m in metas]
    out['warnings'] = list(dict.fromkeys(w for r in results for w in r['warnings']))
    if not any(row['candidates'] or row['facts'] for row in rows):
        if out['status'] == 'completed' and len(set(meta['plan_outcomes'])) > 1:
            meta['outcome'] = 'partial'
            out['summary'] = '일부 검색 범위에서 결과를 확인하지 못했습니다.'
        return out

    modes = {row['mode'] for row in rows}
    data['mode'] = next(iter(modes)) if len(modes) == 1 else 'mixed'
    for key in ('retrieved_count', 'reviewed_count', 'excluded_count', 'unknown_filter_count'):
        meta[key] = sum(m[key] for m in metas)
    meta['resolved_filters_by_plan'] = [m['resolved_filters'] for m in metas]
    meta['resolved_filters'] = [f for f in metas[0]['resolved_filters'] if f in metas[1]['resolved_filters']]
    selected, display = {}, {}
    sort = meta['executed_spec'].get('sort')
    if sort != meta['executed_specs'][1].get('sort'):
        sort = None
    for group in zip_longest(*(row['candidates'] for row in rows)):
        for row, candidate in zip(rows, group):
            if not candidate:
                continue
            key = candidate['candidate_id']
            if key in selected and (not sort or candidate_order(selected[key], sort) <= candidate_order(candidate, sort)):
                continue
            display.pop(key, None)
            selected[key] = candidate
            if key in row.get(DISPLAY_DETAILS, {}):
                display[key] = row[DISPLAY_DETAILS][key]
    ordered = list(selected.values())
    if sort:
        ordered.sort(key=lambda c: (candidate_order(c, sort), _confirmed_first(c), c['candidate_id']))
    selected = {c['candidate_id']: {**c, 'rank': i} for i, c in enumerate(ordered[:limit], 1)}
    display = {k: v for k, v in display.items() if k in selected}
    data.pop(DISPLAY_DETAILS, None)
    if display:
        data[DISPLAY_DETAILS] = display
    data['candidates'] = list(selected.values())
    incomplete = any(m['outcome'] != 'found' for m in metas)
    for row in rows:
        if row['candidates'] and not any(c['candidate_id'] in selected for c in row['candidates']):
            incomplete = True
            out['warnings'].append('SEARCH_PLAN_BUDGET_EXHAUSTED')

    data['facts'], issues = _combine_facts(rows)
    if issues:
        incomplete = True
        out['warnings'] = list(dict.fromkeys([*out['warnings'], *issues]))
    refs = [ref for c in data['candidates'] for ref in c['evidence_refs']]
    refs.extend(ref for fact in data['facts'] for ref in _fact_refs(fact))
    out['evidence_refs'] = list(dict.fromkeys(refs))
    meta.update(selected_count=len(selected), fact_count=len(data['facts']), candidate_limit=limit,
                outcome='partial' if incomplete else 'found')
    out['summary'] = f'추천 후보 {len(selected)}개 및 조사 사실 {len(data["facts"])}건을 반환했습니다.'
    return out


def _preserves_results(first, second):
    # A higher success score alone cannot justify losing an already grounded result.
    before, after = first['data'], second['data']
    evidence = {c['candidate_id']: set(c['evidence_refs']) for c in after['candidates']}
    if any(not set(c['evidence_refs']) <= evidence.get(c['candidate_id'], set()) for c in before['candidates']):
        return False
    return all(f in after['facts'] for f in before['facts'] if f['status'] in ('verified', 'user_reported'))


def _only_personal_fields_missing(spec, result):
    """Replanning cannot establish a personal contract term from a public catalog."""
    from agent.contracts.retrieval import fact_matches_target
    from .validation import PERSONAL_CONTRACT_FIELDS

    targets = spec.get('targets') or []
    fields = set(spec.get('fact_fields') or ())
    data = result.get('data') or {}
    if (spec.get('mode') != 'facts' or not targets or not fields & PERSONAL_CONTRACT_FIELDS
            or (data.get('search_meta') or {}).get('outcome') != 'partial'
            or result.get('needed_fields') or set(result.get('warnings', ())) -
            {'FACTS_INCOMPLETE_OR_AMBIGUOUS', 'DIRECT_GRAPH_PROPERTY_EVIDENCE_REFS'}):
        return False
    facts = data.get('facts') or []
    if not facts or any(f.get('status') != 'verified' or f.get('source_kind') != 'catalog'
                        or not f.get('evidence_ref') for f in facts):
        return False
    for target in targets:
        matches = [f for f in facts if fact_matches_target(target, f)]
        missing = fields - {f.get('field') for f in matches}
        if (len({(f.get('entity_ref') or {}).get('id') for f in matches}) != 1
                or any(not (f.get('entity_ref') or {}).get('id') for f in matches)
                or not missing or not missing <= PERSONAL_CONTRACT_FIELDS):
            return False
    return True


def _note_product_attempt(result, attempt):
    """Keep both attempts visible, even when the second result is discarded."""
    from agent.graph.execution_policy import current_budget
    budget = current_budget()
    if budget is None:
        return
    meta = (result.get("data") or {}).get("search_meta") or {}
    budget.note("PRODUCT_SEARCH_ATTEMPT", attempt=attempt, outcome=meta.get("outcome"),
                retrieved=meta.get("retrieved_count", 0), reviewed=meta.get("reviewed_count", 0),
                selected=meta.get("selected_count", 0), unknown=meta.get("unknown_filter_count", 0),
                excluded=meta.get("excluded_count", 0),
                filter_fields=[f["field"] for f in meta.get("resolved_filters", [])],
                filter_ops=[f["op"] for f in meta.get("resolved_filters", [])],
                warnings=[w.split(":", 1)[0] for w in result.get("warnings", [])
                          if w.split(":", 1)[0].isupper()][:16])


def _recoverable(result):
    data = result.get('data') or {}
    outcome = (data.get('search_meta') or {}).get('outcome')
    return result.get('status') == 'completed' and (
        outcome == 'no_match' or (outcome == 'partial' and data.get('mode') == 'recommendations')
        or 'FACTS_INCOMPLETE_OR_AMBIGUOUS' in result.get('warnings', []))


class SearchAgent:
    """At most two executions per invocation, including any recovery attempt.

    A delegated request (search_spec.planning='agent') states the task purpose, the
    user's explicit conditions and verified IDs. The agent then plans the search
    itself (plan), executes it, and may replan once with the result as feedback
    (bounded self-recovery). Standalone and Supervisor runs use this same path.
    """
    def __init__(self,domain: Domain,searcher: Searcher,selector: Selector,*,planner=None,today=korea_today):
        if domain not in ('policy','product'): raise ValueError('unknown domain')
        self.domain,self.searcher,self.selector,self.planner,self.today=domain,searcher,selector,planner,today

    def invoke(self,payload:dict,config:Any=None)->dict:
        if not delegated(payload.get('search_spec')): return self._execute(payload,config)
        try:
            plan=self.plan(payload); request=plan['request']
        except (SearchSpecError,ValueError,TypeError,KeyError,AttributeError):
            return self._execute({**payload,'search_spec':{}},config)  # reported by the one input contract
        if not plan['specs']:
            if plan['clarification'] and not request.get('mode'):  # standalone question only
                return self._bare(payload,request,'needs_input',plan['clarification'],outcome='insufficient_input',
                                  warnings=['SEARCH_PLAN_CLARIFICATION'],plan=plan)
            return self._bare(payload,request,'failed','검색 실행 계획을 만들지 못했습니다.',warnings=['SEARCH_PLAN_UNAVAILABLE'],plan=plan)
        # The planner allows two independent searches. Spend the second execution
        # on the second request rather than a speculative retry of the first.
        specs = plan['specs']
        results = [self.run_planned(payload, request, spec, plan['source'], config,
                                    plan_errors=plan['errors'], plan_repairs=plan['repairs'],
                                    allow_replan=len(specs) == 1) for spec in specs]
        if len(results) == 1:
            result = results[0]
            meta = result['data']['search_meta']
            requested = set(request.get('product_types', []))
            executed = meta.get('executed_spec', {})
            if requested - set(executed.get('product_types', [])) and result['status'] == 'completed':
                meta['outcome'] = 'partial'
                result['warnings'].append('PRODUCT_TYPE_COVERAGE_INCOMPLETE')
            return result
        limit = payload.get('candidate_limit') if request.get('mode') else max(
            r['data']['search_meta']['candidate_limit'] for r in results)
        return _combine_plans(results, limit)

    def plan(self,payload:dict,*,feedback:dict|None=None)->dict:
        """The agent's own execution plan for a delegated request.

        Returns {request, specs, source, clarification, supplied_profile, errors}. The
        request's conditions are preserved by merge_delegated; supplied_profile is a
        standalone-only temporary profile and is never applied by invoke.
        """
        from .planner import basic_plan
        upstream=list((payload.get('upstream_results') or {}).keys())
        request=normalize_spec(self.domain,payload['search_spec'],upstream)
        public={k:v for k,v in request.items() if k!=PLANNING}
        objective=payload['objective']; question=(payload.get('user_query') or '').strip() or objective
        out={'request':request,'specs':[],'source':None,'clarification':'','supplied_profile':{},'errors':[],'repairs':[]}
        ready=executable_request(self.domain,request,upstream)
        # Without a planning model the complete request runs as given. With one, only an
        # exact verified-ID lookup skips planning; names and recommendations are planned.
        if feedback is None and ready is not None and (self.planner is None or (ready['mode']=='facts' and not _interpretation_needed(ready))):
            out.update(specs=[ready],source='request'); return out
        if self.planner is not None:
            try:
                made=self.planner(self.domain,question,objective=objective,request=public or None,feedback=feedback)
            except Exception as exc:
                code=str(exc) if isinstance(exc,ValueError) and str(exc).startswith('PLAN_') else 'PLAN_FAILED'
                # 'PLAN_CONTRACT_INVALID:SEARCH_RETRIEVAL_...'처럼 고정 코드로만 된 상세 사유는 진단용으로 유지한다.
                if len(code)>120 or not all(c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789:' for c in code): code=code.split(':',1)[0]
                out['errors'].append(code)
            else:
                for raw in made.get('search_specs') or []:
                    try: spec=merge_delegated(self.domain,request,raw,upstream)
                    except SearchSpecError as exc: out['errors'].append(str(exc)); continue
                    if spec not in out['specs']: out['specs'].append(spec)
                if out['specs']:
                    out.update(source='agent_model',supplied_profile=deepcopy(made.get('supplied_profile') or {}),
                               repairs=[r for r in made.get('repairs') or [] if isinstance(r,str)][:4])
                    return out
                out['clarification']=str(made.get('clarification') or '')[:500]
        if feedback is not None: return out
        if ready is not None:
            out.update(specs=[ready],source='request',clarification=''); return out
        fallback=basic_plan(self.domain,request,objective=objective,question=question,depends_on=upstream)
        if fallback is not None:
            try: out.update(specs=[merge_delegated(self.domain,request,fallback,upstream)],source='agent_rules',clarification='')
            except SearchSpecError as exc: out['errors'].append(str(exc))
        return out

    def run_planned(self,payload:dict,request:dict,spec:dict,source:str,config:Any=None,*,plan_errors=(),plan_repairs=(),allow_replan=True)->dict:
        """Execute one planned spec; replan once from the result when nothing was found."""
        spec=_complete_fact_fields(spec)
        result=self._execute(_planned_payload(payload,request,spec),config)
        if self.domain == 'product': _note_product_attempt(result, 1)
        executed=spec; warnings=[]
        if (allow_replan and self.planner is not None and _recoverable(result)
                and not (self.domain == 'product' and _only_personal_fields_missing(spec, result))):
            feedback={'executed_plan':{k:v for k,v in spec.items() if k!=PLANNING},
                      'outcome':(result['data'].get('search_meta') or {}).get('outcome'),
                      'candidate_count':len(result['data'].get('candidates') or []),
                      'verified_fields':sorted({f['field'] for f in result['data'].get('facts',[]) if f['status']=='verified'}),
                      'warnings':[w for w in result.get('warnings',[]) if w.isupper()][:8]}
            if self.domain == 'product':
                # The resolved filter set can differ from the planner's original plan.
                meta = result['data'].get('search_meta') or {}
                feedback['resolved_filters'] = [{k: f[k] for k in ('field', 'op')} for f in meta.get('resolved_filters', [])]
                feedback['scan_counts'] = [w for w in result.get('warnings', [])
                                           if w.startswith('PRODUCT_SCAN_COUNTS:')][:1]
            try: retry=self.plan({**payload,'search_spec':request},feedback=feedback)
            except (SearchSpecError,ValueError,TypeError,KeyError): retry={'specs':[]}
            # 요청이 모드를 정하지 않았고 첫 결과가 비었으면 모드가 달라도 받는다. 첫 계획이
            # 실패해 규칙 기본 계획(추천)으로 갔을 때, 재계획이 낸 이름 지정 사실 조회를 버리지 않는다.
            empty=not (result['data'].get('candidates') or result['data'].get('facts'))
            mode_free=not request.get('mode') and empty
            alternative=next((s for s in map(_complete_fact_fields,retry['specs']) if s!=spec and (mode_free or s['mode']==spec['mode'])),None)
            if alternative is None: warnings.append('SEARCH_SELF_RECOVERY_NO_ALTERNATIVE')
            else:
                second=self._execute(_planned_payload(payload,request,alternative),config)
                if self.domain == 'product': _note_product_attempt(second, 2)
                # 정책만 합친다. 상품은 금리 등으로 정렬된 결과라 뒤에 붙이면 정렬이 깨진다.
                both=self.domain=='policy' and spec['mode']==alternative['mode']=='recommendations' and all(
                    r.get('status')=='completed' and r['data'].get('candidates') for r in (result,second))
                merged=_merge_recommendations(result,second,payload.get('candidate_limit') or 0) if both else None
                if merged is not None:
                    result=merged; warnings.append('SEARCH_SELF_RECOVERY_MERGED')
                    merged['data']['search_meta']['recovery_spec']=deepcopy(alternative)
                elif _score(second)>_score(result) and _preserves_results(result, second):
                    result,executed,source=second,alternative,'agent_recovery'; warnings.append('SEARCH_SELF_RECOVERED')
                else: warnings.append('SEARCH_SELF_RECOVERY_NO_GAIN')
        data=result.get('data')
        if isinstance(data,dict) and isinstance(data.get('search_meta'),dict):
            data['search_meta']['plan_source']=source
            data['search_meta']['executed_spec']=deepcopy(executed)
            if plan_errors: data['search_meta']['plan_errors']=list(plan_errors)[:4]
            if plan_repairs: data['search_meta']['plan_repairs']=list(plan_repairs)[:4]
        result['warnings']=list(dict.fromkeys([*result.get('warnings',[]),*warnings]))
        return result

    def _bare(self,payload,request,status,summary,*,outcome='error',warnings=(),plan=None):
        mode=request.get('mode') or 'recommendations'
        meta={'strategy':'agent_planning','outcome':outcome,'candidate_limit':payload.get('candidate_limit'),'retrieved_count':0,
              'reviewed_count':0,'selected_count':0,'unknown_filter_count':0,'excluded_count':0,'fact_count':0,'resolved_filters':[]}
        if plan and plan.get('errors'): meta['plan_errors']=list(plan['errors'])[:4]
        return {**{k:payload.get(k) for k in IDENTITY},'status':status,'summary':summary,
                'data':{'mode':mode,'candidates':[],'facts':[],'search_meta':meta},
                'evidence_refs':[],'warnings':list(warnings),'needed_fields':[]}

    def _execute(self,payload:dict,config:Any=None)->dict:
        identity={k:payload[k] for k in IDENTITY}
        limit=payload.get('candidate_limit'); mode='recommendations'; retrieved=reviewed=0; facts=[]; unknown=excluded=0
        strategy='structured_conditions' if self.domain=='product' else 'vector_with_profile_filters'
        resolved_filters=[]
        def result(status,summary,*,outcome='error',items=(),facts=(),warnings=(),needed=()):
            candidates=list(items); records=list(facts)
            refs=[ref for c in candidates for ref in c['evidence_refs']]+[ref for f in records for ref in _fact_refs(f)]
            return {**identity,'status':status,'summary':summary,'data':{'mode':mode,'candidates':candidates,'facts':records,
                    'search_meta':{'strategy':strategy,'outcome':outcome,'candidate_limit':limit,'retrieved_count':retrieved,'reviewed_count':reviewed,'selected_count':len(candidates),'unknown_filter_count':unknown,'excluded_count':excluded,'fact_count':len(records),'resolved_filters':deepcopy(resolved_filters)}},
                    'evidence_refs':list(dict.fromkeys(refs)),'warnings':list(dict.fromkeys(warnings)),'needed_fields':list(needed)}
        try:
            if not _text(payload.get('objective')) or not isinstance(payload.get('user_query'),str) or not isinstance(payload.get('profile_view'),dict): raise ValueError('invalid input')
            upstream=payload.get('upstream_results',{})
            spec=normalize_spec(self.domain,payload.get('search_spec'),upstream.keys())
            mode=spec['mode']
            if (self.domain == 'policy' and mode in ('recommendations', 'mixed')
                    and spec.get('sort') and policy_amount_order_requested(payload['user_query'])):
                spec.pop('sort')
            if type(limit) is not int or (limit!=0 if mode=='facts' else not 1<=limit<=spec.get('requested_limit',3)): raise ValueError('invalid limit')
            if mode!='recommendations' and payload.get('fact_limit')!=FACT_LIMIT: raise ValueError('invalid fact_limit')
        except Exception:
            return result('failed','검색 지시 또는 예산 계약 오류',warnings=['INVALID_SEARCH_INPUT'])
        try:
            today=self.today(); profile=_prepare_profile(self.domain,payload,today)
            monthly_contribution = None
            if mode != 'facts' and spec.get('product_types') == ['savings']:
                inputs = payload.get('consultation_inputs') or {}
                monthly_contribution = (inputs.get('monthly_contribution_krw') or {}).get('value')
                term = (inputs.get('term_months') or {}).get('value')
                filters = spec.get('filters', [])
                term_filters = [f for f in filters if f['field'] == 'term_months']
                # The intake can describe a savings horizon. Keep explicit product
                # terms, and refine a range only when it already accepts the horizon.
                from agent.consultation.savings_terms import minimum_requested
                if minimum_requested(inputs):
                    # Preserve stricter filters. Never narrow a server-issued lower bound to equality.
                    if not any(f['op'] == 'gte' and f.get('value') == term for f in term_filters):
                        spec['filters'] = [*filters, {'field': 'term_months', 'op': 'gte', 'value': term}]
                elif type(term) is int and term > 0 and all(
                    f['op'] != 'eq' and 'value' in f and compare(term, f['op'], f['value'])
                    for f in term_filters
                ):
                    spec['filters'] = [*(f for f in filters if f['field'] != 'term_months'),
                                       {'field': 'term_months', 'op': 'eq', 'value': term}]
            original_filters=deepcopy(spec.get('filters',[]))
            spec=resolve_spec(self.domain,spec,profile,upstream)
            resolved_filters=[{**f, **({'value_ref':old['value_ref'],'comparison_basis':'stored_or_reported_contract' if old['value_ref']['kind']!='upstream' else 'upstream_fact'} if 'value_ref' in old else {})} for old,f in zip(original_filters,spec.get('filters',[]))]
            local_facts=_profile_facts(profile,spec)
            if self.domain=='policy': from ..policy_agent.search_conditions import build_search_conditions
            else: from ..financial_product_agent.search_conditions import build_search_conditions
            criteria=build_search_conditions(payload['objective'],profile,today.isoformat(),spec=spec)
            if type(monthly_contribution) is int and monthly_contribution > 0:
                criteria['monthly_contribution_krw'] = monthly_contribution
            request={'domain':self.domain,'objective':payload['objective'],'user_query':'', 'profile_view':_public_profile(profile), 'as_of':today.isoformat(), 'limit':0 if mode=='facts' else MAX_POOL,'search_spec':spec,'search_criteria':criteria}
            if mode!='recommendations': request['fact_limit']=deepcopy(payload['fact_limit'])
        except UnresolvedReference:
            return result('completed','비교에 필요한 기존 계약 또는 선행 사실을 확인하지 못했습니다.',outcome='partial',warnings=['SEARCH_REFERENCE_UNRESOLVED'])
        except Exception:
            return result('failed','검색용 프로필 또는 비교 조건 구성 실패',warnings=['INVALID_PROFILE_VIEW'])
        try: raw=self.searcher(deepcopy(request))
        except Exception as exc:
            from .neo4j_searcher import LiveSearchError
            return result('failed','검색기 실행 실패',warnings=['RETRIEVER_FAILED']+([str(exc)] if isinstance(exc,LiveSearchError) else []))
        try:
            if isinstance(raw,list) and mode=='recommendations': raw={'hits':raw,'facts':[],'outcome':'found' if raw else 'no_match','warnings':[]}
            if not isinstance(raw,dict) or set(raw)!={'hits','facts','outcome','warnings'} or raw['outcome'] not in {'found','partial','no_match','unsupported_scope'} or not _strings(raw['warnings']): raise ValueError('search response contract')
            hits,dropped_hits=_validate_hits(raw['hits'],self.domain,request['limit']); retrieved=len(hits)
            # Keep the sidecar out of ranking, review input and evaluation traces.
            display_by_source = {h['source_id']: h.pop(HIT_KEY, None) for h in hits}
            dev_evaluation_trace(config,identity,self.domain,'retrieved',hits)
            if raw['outcome'] in {'no_match','unsupported_scope'} and (hits or raw['facts']): raise ValueError('inconsistent search outcome')
            if mode=='recommendations' and raw['facts']: raise ValueError('facts not requested')
            remote_facts=validate_facts(raw['facts'],spec,profile,self.domain)
            dropped_facts=len(raw['facts'])-len(remote_facts)
            by_key={(f['entity_ref']['kind'],f['entity_ref']['id'],f['field']):f for f in local_facts}
            for f in remote_facts:
                key=(f['entity_ref']['kind'],f['entity_ref']['id'],f['field'])
                old=by_key.get(key)
                if old and f['status'] in {'verified','user_reported'} and old['value']!=f['value']:
                    by_key[key]={**f,'status':'conflicting','value':None}
                elif not old or f['status'] in {'verified','user_reported','conflicting'}: by_key[key]=f
            facts=validate_facts(list(by_key.values()),spec,profile,self.domain)
            for hit in hits:
                hit['eligibility']=_eligibility(hit,profile)
                if self.domain=='policy': enrich_policy_benefits(hit)
            hits,unknown,excluded=filter_and_order(
                hits, spec, self.domain, monthly_contribution=criteria.get('monthly_contribution_krw'),
            ) if mode!='facts' else ([],0,0)
            warnings=list(raw['warnings'])
            if unknown: warnings.append('REQUIRED_FILTER_UNVERIFIED')
            if dropped_hits: warnings.append('SEARCH_HITS_DROPPED')
            if dropped_facts: warnings.append('SEARCH_FACTS_DROPPED')
            if len(facts)>0 and any(f['status']!='verified' for f in facts): warnings.append('FACTS_NOT_ALL_VERIFIED')
            if self.domain == 'product' and mode == 'facts':
                import logging
                logging.getLogger(__name__).warning(
                    'Product facts verification: requested=%s returned=%s warnings=%s',
                    [t['id'] for t in spec.get('targets', []) if t['kind'] == 'product_id'],
                    [
                        {'id': f['entity_ref']['id'], 'field': f['field']}
                        for f in facts
                    ],
                    raw['warnings'],
                )
            missing_facts=False
            if mode!='recommendations':
                for target in spec.get('targets',[]):
                    matches=[f for f in facts if fact_matches_target(target,f)]
                    ids={f['entity_ref']['id'] for f in matches}
                    if len(ids)!=1: missing_facts=True
                    if len(ids)>1:
                        for f in matches: f['status']='conflicting'; f['value']=None
                    if not set(spec['fact_fields'])<={f['field'] for f in matches if f['status'] in {'verified','user_reported'}}: missing_facts=True
                if missing_facts: warnings.append('FACTS_INCOMPLETE_OR_AMBIGUOUS')
        except Exception:
            return result('failed','검색기 반환 계약 오류',warnings=['INVALID_SEARCH_HITS'])
        if not hits:
            dev_evaluation_trace(config,identity,self.domain,'reviewed',[])
            incomplete = unknown or missing_facts or facts or raw['outcome']=='partial' or dropped_hits or dropped_facts or 'POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN' in warnings
            outcome='partial' if incomplete else raw['outcome'] if raw['outcome']=='unsupported_scope' else 'no_match'
            if facts and not missing_facts and raw['outcome'] not in {'partial','unsupported_scope'} and mode=='facts': outcome='found'
            summary={'found':'요청한 조사 사실을 반환했습니다.','partial':'확인되지 않은 검색 조건 또는 조사 사실이 있습니다.','no_match':'검색 범위 내 조건을 충족한 후보를 찾지 못했습니다.','unsupported_scope':'현재 데이터에 요청 범위가 포함되지 않습니다.'}.get(outcome,'검색을 완료했습니다.')
            return result('completed',summary,outcome=outcome,facts=facts,warnings=warnings)
        def review_failure(summary, codes, *, needed=()):
            # Only facts already validated against the requested targets survive.
            if mode == 'mixed' and facts:
                return result('completed', summary, outcome='partial', facts=facts,
                              warnings=[*warnings, *codes, 'RECOMMENDATIONS_INCOMPLETE'], needed=needed)
            if needed:
                return result('needs_input', summary, outcome='insufficient_input', needed=needed, warnings=warnings)
            return result('failed', summary, warnings=codes)

        reviewed=len(hits)
        review_hits=deepcopy([{k:v for k,v in h.items() if not k.startswith('_')} for h in hits])
        basic=(profile.get('basic_profile') or {}) if isinstance(profile,dict) else {}
        for h in review_hits:
            attrs=h['key_attributes']; fields={t['field'] for t in h.get('review_text',[])}
            for field in fields & set(attrs):
                if field not in {'join_method'} and isinstance(attrs[field],str): attrs.pop(field)
            if h['domain']=='policy':
                # Raw code is not a place name. Only verified codebook coverage hints are retained.
                attrs.pop('region_codes',None)
                # 전국·광역 정책은 대상 지역 이름이 수백 개라 판단 입력 크기를 넘긴다. 지역 판정은 status와
                # eligibility에 이미 있으므로, 사용자 지역 이름을 앞에 두고 일부와 전체 개수만 남긴다(출력용 원본은 그대로).
                region=attrs.get('region_match')
                names=list(region.get('region_labels') or []) if isinstance(region,dict) else []
                if len(names)>REVIEW_REGION_LABELS:
                    home=[v for v in (basic.get('region_sigungu'),basic.get('region_sido')) if isinstance(v,str) and v.strip()]
                    names.sort(key=lambda n:not any(v.strip() in n for v in home))
                    attrs['region_match']={**region,'region_labels':names[:REVIEW_REGION_LABELS],'region_label_count':len(region['region_labels'])}
                for b in attrs.get('benefits',[]):
                    if any(t.get('field')=='description' and t.get('evidence_ref')==b.get('evidence_ref') for t in h.get('review_text',[])):
                        b.pop('description',None)
                # The full policy may cite every district and source field. The
                # selector only needs refs it can cite from the displayed review
                # text and conditions; the original hit keeps all refs for output.
                relevant={t.get('evidence_ref') for t in h.get('review_text',[])}
                relevant.update(c.get('evidence_ref') for c in h.get('conditions',[]))
                relevant.update(c.get('evidence_ref') for c in
                                (attrs.get('catalog_conditions') or {}).get('records',[]))
                relevant.update(b.get('evidence_ref') for b in attrs.get('benefits',[]))
                h['evidence_refs']=[ref for ref in h['evidence_refs'] if ref in relevant]
        context={'domain':self.domain,'objective':payload['objective'],'profile_view':_review_profile(profile),'search_spec':spec,'search_criteria':criteria,'candidate_limit':limit,'review_limit':len(hits),'hits':review_hits}
        if payload.get('consultation_inputs'): context['consultation_inputs']=deepcopy(payload['consultation_inputs'])
        if 'revision_feedback' in payload: context['revision_feedback']=deepcopy(payload['revision_feedback'])
        try:
            def context_size(): return len(json.dumps(context,ensure_ascii=False,default=str,allow_nan=False).encode())
            if context_size()>MAX_CONTEXT_BYTES:
                for cap in (1600,1000,600,350):
                    for h in review_hits:
                        for t in h.get('review_text',[]): t['text']=t['text'][:cap]
                    if context_size()<=MAX_CONTEXT_BYTES: break
                warnings.append('REVIEW_TEXT_CLIPPED')
                if context_size()>MAX_CONTEXT_BYTES:
                    # 전체를 실패시키지 않고 순위가 낮은 후보부터 검토에서 뺀다. 원본 hits도 같은 범위로 맞춰
                    # LLM이 보지 않은 후보가 선택되지 않게 한다. 잘린 검토는 결과 없음의 근거가 아니다.
                    while len(review_hits)>1 and context_size()>MAX_CONTEXT_BYTES: review_hits.pop()
                    hits=hits[:len(review_hits)]; reviewed=len(hits); context['review_limit']=len(hits)
                    warnings.extend(['REVIEW_POOL_TRIMMED_FOR_SIZE','REVIEW_POOL_LIMITED'])
                if context_size()>MAX_CONTEXT_BYTES: return review_failure('검색 판단 입력 크기 초과',['SEARCH_CONTEXT_TOO_LARGE'])
            dev_evaluation_trace(config,identity,self.domain,'reviewed',review_hits)
            decision=self.selector(deepcopy(context))
        except Exception as exc:
            from .selector import LiveReviewError
            return review_failure('검색 후보 판단 실패',['SELECTOR_FAILED']+([str(exc)] if isinstance(exc,LiveReviewError) else []))
        try:
            by_id={h['source_id']:h for h in hits}
            decision_mode,selected,needed,dropped=_validate_decision(decision,by_id,len(hits),self.domain,profile)
            if decision_mode=='facts': raise ValueError('LLM cannot switch mode')
            if dropped: warnings.append('SELECTION_ITEMS_DROPPED')
            if decision_mode=='needs_input': return review_failure('필수 프로필 정보가 부족합니다.', [], needed=needed)
            chosen=[]
            for item in selected:
                h=by_id[item['source_id']]
                # 기업·기관이 신청·수혜하는 정책(채용 기업 지원금, 기관 설치·운영 등)은 개인 추천이 아니다.
                if self.domain=='policy' and organization_applicant(h,item):
                    warnings.append('APPLICANT_NOT_INDIVIDUAL'); continue
                ok,notes=validate_constraint_checks(h,item,spec,self.domain)
                if not ok:
                    warnings.append('REQUIRED_TEXT_CONSTRAINT_UNVERIFIED_OR_FAILED'); continue
                c=_candidate(h,item['reason'],0)
                checks=grounded_review_checks(h,item.get('review_checks',[])); eligibility=c['eligibility']
                open_limits = set(h.get('_unverified_limits', []))
                if criteria.get('monthly_contribution_krw') and 'monthly_limit_krw' not in h['key_attributes']:
                    open_limits.add('monthly_limit_krw')
                catalog = catalog_records(h) or []
                for field in sorted(open_limits):
                    if not any(record['field'] == field and record['status'] in ('no_limit', 'not_listed') for record in catalog):
                        notes = [*notes, LIMIT_NOTES[field]]
                if checks or notes:
                    eligibility['text_review_checks']=checks
                    eligibility['unverified_conditions']=list(dict.fromkeys([*eligibility['unverified_conditions'],*(x['condition'] for x in checks),*notes]))
                    eligibility['status']='needs_check'
                chosen.append((h,c))
            # 정렬 값(금리 등)이 같으면 조건이 확인된 후보('가능')를 '확인 필요'보다 앞에 둔다.
            # 같은 금리에서 상품 ID 순으로 정하면 미확인 조건이 있는 상품이 1위가 될 수 있었다.
            if spec.get('sort') or (self.domain=='product' and len(spec.get('product_types',[]))==1):
                chosen.sort(key=lambda x:(x[0]['_rank_key'],_confirmed_first(x[1]),x[0]['source_id']))
            elif self.domain=='product':
                # Re-balance only LLM-accepted candidates; never revive rejected items.
                from .retrieval_stability import balanced_pool
                ordered=sorted(chosen,key=lambda x:(x[0]['category'],x[0]['_rank_key'],_confirmed_first(x[1]),x[0]['source_id']))
                candidates_by_id={h['source_id']:c for h,c in ordered}
                chosen=[(h,candidates_by_id[h['source_id']]) for h in balanced_pool([h for h,c in ordered],spec,'product')]
            else:
                candidates_by_id = {hit['source_id']: candidate for hit, candidate in chosen}
                ranked = order_policy_hits(
                    [{**hit, 'eligibility': candidate['eligibility']} for hit, candidate in chosen],
                    spec,
                )
                chosen = [(hit, candidates_by_id[hit['source_id']]) for hit in ranked]
            items=[c for _,c in chosen[:limit]]
            for i,c in enumerate(items,1): c['rank']=i
        except Exception: return review_failure('검색 후보 판단 계약 오류',['INVALID_SELECTION'])
        if any(c['eligibility']['status']=='needs_check' for c in items): warnings.append('ELIGIBILITY_OR_AVAILABILITY_UNVERIFIED')
        if any(not c.get('official_url') and not c.get('application_url') for c in items): warnings.append('OFFICIAL_URL_UNAVAILABLE')
        if any(not c.get('as_of') for c in items): warnings.append('SOURCE_AS_OF_UNAVAILABLE')
        if limit<spec.get('requested_limit',3): warnings.append('CANDIDATE_BUDGET_REDUCED')
        # A capped review is not proof of no match in the catalog; do not call LLM again.
        # 순위 상위 검토 예산까지 다 본 뒤 고른 후보가 슬롯보다 적은 것은 '조건에 맞는 후보가 적다'는
        # 결과다. 하나도 못 골랐거나(없다고 단정 불가), 크기·상세 예산 때문에 예산만큼 검토하지 못한
        # 경우만 검토 미완료로 본다.
        ranked_cutoff=any(w in warnings for w in ('REVIEW_POOL_LIMITED_TO_TOP_10','REVIEW_POOL_LIMITED','POLICY_REVIEW_POOL_LIMITED'))
        unreviewed=any(w in warnings for w in ('REVIEW_POOL_TRIMMED_FOR_SIZE','POLICY_DETAIL_BUDGET_EXHAUSTED'))
        incomplete_review=len(items)<limit and (unreviewed or (ranked_cutoff and not items))
        if incomplete_review: warnings.append('REVIEW_POOL_EXHAUSTED')
        if self.domain=='product' and len(spec.get('product_types',[]))>1 and not spec.get('sort') and limit>=len(spec['product_types']) and set(spec['product_types'])-{c['product_type'] for c in items}:
            warnings.append('PRODUCT_TYPE_COVERAGE_INCOMPLETE')
        # `partial` means the requested result itself is short: missing facts, a missing
        # product type, or fewer candidates than the slot while some hits could not be
        # verified. A delivered candidate with conditions to confirm (needs_check) is a
        # complete, conditional recommendation; its card and warnings carry the conditions.
        if mode == 'mixed' and not items:
            warnings.append('RECOMMENDATIONS_INCOMPLETE')
        shortfall=len(items)<limit and bool(unknown or raw['outcome']=='partial' or incomplete_review
                                              or 'REQUIRED_TEXT_CONSTRAINT_UNVERIFIED_OR_FAILED' in warnings or 'REVIEW_TEXT_CLIPPED' in warnings)
        outcome='partial' if missing_facts or shortfall or 'RECOMMENDATIONS_INCOMPLETE' in warnings or 'PRODUCT_TYPE_COVERAGE_INCOMPLETE' in warnings else 'found' if items or facts else 'no_match'
        out = result('completed',f'추천 후보 {len(items)}개 및 조사 사실 {len(facts)}건을 반환했습니다.',outcome=outcome,items=items,facts=facts,warnings=warnings)
        # Only final selected candidates are returned, under a separate display key.
        display = {}
        for c in items:
            source_id = c.get('product_id') or c.get('policy_id')
            details = optional_display(public_display_details, display_by_source.get(source_id), c)
            if details is not None: display[c['candidate_id']] = details
        if display: out['data'][DISPLAY_DETAILS] = display
        return out
