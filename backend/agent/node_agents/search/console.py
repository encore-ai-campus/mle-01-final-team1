"""Interactive development console. Production graph and search engine are unchanged.

Run the named *_agent_main.py or use python -m agent.node_agents.<agent_package>.
기본 실행은 실제 Neo4j 및 OpenAI 호출이다. 가상 데이터는 --fixture/--hits로 명시한 경우만 사용한다.
"""
from __future__ import annotations

import argparse
import importlib
from copy import deepcopy
import json
from pathlib import Path
import sys
from time import perf_counter
from uuid import uuid4

from agent.contracts.search_spec import (
    FACT_FIELDS, POLICY_FIELDS, POLICY_SORT, PRODUCT_FIELDS, PRODUCT_SORT,
    TARGETS, AGENT_PLANNED, PLANNING, normalize_spec,
)
from .engine import CLARIFICATION_FIELDS
from ..financial_product_agent.financial_product_agent_main import build_financial_product_agent
from ..policy_agent.policy_agent_main import build_policy_agent
from .profile_context import project_profile
from .selector import OpenAISelector
from .planner import (  # noqa: F401  (re-exported for console users)
    EMPTY_PROFILE, AutoPlanner, PlanContractIssue, load_profile, parse_value,
    _remove_empty_optional_fields, _standalone_spec_schema, _validate_auto_plan,
)
from ..financial_product_agent.search_conditions import product_types

FACT_LIMIT = {"max_targets": 10, "max_records": 30}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def load_callable(value):
    module, separator, name = value.partition(":")
    if not separator or not module or not name:
        raise ValueError("Expected module:callable")
    fn = getattr(importlib.import_module(module), name)
    if not callable(fn):
        raise TypeError("Retriever must be callable")
    return fn


def demo_hits(domain):
    """Synthetic examples for the interactive console only; never used by runtime bindings."""
    return json.loads(_DEMO_HITS[domain])


_DEMO_HITS = {
    'product': '[{"domain":"product","source_id":"fixture-product-01","name":"가상 은행 정기적금","category":"savings","key_attributes":{"rate_options":[{"rate_option_id":"fixture-rate-01","base_rate":{"value":3.0,"unit":"%/year","as_of":"2026-11-30","evidence_ref":"fixture:evidence:01"},"max_rate":{"value":4.0,"unit":"%/year","as_of":"2026-11-30","evidence_ref":"fixture:evidence:01"},"term_months":{"value":12,"unit":"month","evidence_ref":"fixture:evidence:01"},"base_rate_basis":"advertised_base_rate","max_rate_basis":"advertised_max_rate","disclosure_id":"fixture-disclosure-01"}]},"evidence_refs":["fixture:evidence:01"],"availability":"unknown","conditions_complete":false,"conditions":[],"as_of":"2026-11-30"}]',
    'policy': '[{"domain":"policy","source_id":"fixture-policy-01","name":"가상 청년지원 정책","category":"생활비 지원","key_attributes":{"benefits":[{"benefit_type":"지원금","amount_kind":"maximum","amount":{"value":200000,"unit":"KRW","as_of":"2026-11-30","evidence_ref":"fixture:evidence:01"}}]},"evidence_refs":["fixture:evidence:01"],"availability":"unknown","conditions_complete":false,"conditions":[{"field":"basic_profile.age","op":"min","value":19,"label":"만 19세 이상 (가상 조건)","evidence_ref":"fixture:evidence:01"}],"as_of":"2026-11-30"}]',
}


def make_payload(domain, question, spec, profile):
    """Use the same input contract as Dispatcher, without modifying real State."""
    spec = normalize_spec(domain, spec)
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Question must not be empty")
    return {
        "task_id": f"local-{domain}-{uuid4().hex[:12]}",
        "run_id": f"local-run-{uuid4().hex}",
        "plan_revision": 1, "scenario_id": None,
        "objective": question.strip(), "user_query": question.strip(),
        "profile_view": project_profile(domain, deepcopy(profile)),
        "search_spec": spec,
        # A mode-less delegated request gets its budget from the agent's own plan.
        "candidate_limit": 0 if spec.get("mode") == "facts" else spec.get("requested_limit", 3),
        **({"fact_limit": deepcopy(FACT_LIMIT)} if spec.get("mode") not in ("recommendations", None) else {}),
    }


def _json_value(raw):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw.strip()


def guided_spec(domain, question, read=input, write=print):
    """No LLM planning: user explicitly confirms each hard condition."""
    selection = read("Mode [1=recommendations, 2=facts, 3=mixed, Enter=1]: ").strip() or "1"
    if selection not in {"1", "2", "3"}:
        raise ValueError("Choose 1, 2 or 3")
    mode = {"1": "recommendations", "2": "facts", "3": "mixed"}[selection]
    spec = {"mode": mode}
    if mode != "facts":
        if domain == "product":
            hints = product_types(question)
            default = ",".join(hints) if hints and not ("loan" in hints and len(hints) > 1) else ""
            text = read(f"Product type (deposit/savings/loan; comma-separated) [{default}]: ").strip() or default
            spec["product_types"] = [x.strip() for x in text.split(",") if x.strip()]
            if "loan" in spec["product_types"] and len(spec["product_types"]) > 1:
                raise ValueError("Run loan and deposit/savings as separate questions")
        else:
            # Explicit search phrase: do not embed personal profile identifiers.
            spec["semantic_query"] = read("Policy search phrase (no personal details): ").strip()
        allowed = PRODUCT_FIELDS if domain == "product" else POLICY_FIELDS
        write("Allowed filter fields: " + ", ".join(sorted(allowed)))
        write("Example: term_months eq 12 / base_rate gte 4 / application_status eq active")
        filters = []
        for _ in range(12):
            line = read("Hard filter (field op value, Enter=done): ").strip()
            if not line: break
            parts = line.split(maxsplit=2)
            if len(parts) != 3: raise ValueError("Use field op value")
            field, op, value = parts
            filters.append({"field": field, "op": op, "value": _json_value(value)})
        if filters: spec["filters"] = filters
        fields = PRODUCT_SORT if domain == "product" else POLICY_SORT
        write("Sort fields: " + ", ".join(sorted(fields)))
        line = read("Sort (field asc/desc; Enter=default): ").strip()
        if line:
            field, direction = line.split()
            spec["sort"] = [{"field": field, "direction": direction}]
        line = read("Max recommendation candidates (1-3, Enter=3): ").strip()
        if line: spec["requested_limit"] = int(line)
    if mode != "recommendations":
        write("Target kinds: " + ", ".join(sorted(TARGETS[domain])))
        targets = []
        for _ in range(10):
            line = read("Fact target (kind ID/name, Enter=done): ").strip()
            if not line: break
            kind, value = line.split(maxsplit=1)
            targets.append({"kind": kind, "name" if kind.endswith("_name") else "id": value})
        spec["targets"] = targets
        write("Fact fields: " + ", ".join(sorted(FACT_FIELDS[domain])))
        spec["fact_fields"] = [v.strip() for v in read("Requested fact fields (comma-separated): ").split(",") if v.strip()]
    return normalize_spec(domain, spec)


def fixture_searcher(data):
    """Fixed test dataset, not semantic retrieval or live data. Never fabricate facts."""
    def search(request):
        mode = request["search_spec"]["mode"]
        if isinstance(data, dict):
            response = deepcopy(data)
            if mode == "facts": response["hits"] = []
            if mode == "recommendations": response["facts"] = []
            # Custom fact fixtures must match the query; engine checks the contract.
            if not response["hits"] and not response["facts"] and response.get("outcome") == "found":
                response["outcome"] = "no_match"
            return response
        hits = deepcopy(data) if mode != "facts" else []
        return {"hits": hits[:request["limit"]], "facts": [],
                "outcome": "found" if hits else "no_match", "warnings": ["FIXTURE_ONLY_NOT_LIVE_DATA"]}
    return search


def mock_selector(context):
    """Deterministic mock: do not pretend to understand unstructured eligibility."""
    selected = [{"source_id": h["source_id"],
                 "reason": "MOCK: passed available deterministic checks; semantic fit not verified.",
                 "review_checks": [], "constraint_checks": []}
                for h in context["hits"] if h["eligibility"]["status"] != "ineligible"]
    return {"mode": "recommendations" if selected else "no_match", "selected": selected, "needed_fields": []}


def _display_result(result, write=print):
    data=result['data']; meta=data['search_meta']
    write(f"\n[{result['status']} / {meta['outcome']}] {result['summary']}")
    for c in data['candidates']:
        a=c['key_attributes']; inst=a.get('institution_name')
        write(f"{c['rank']}. {c['name']}"+(f" ({inst})" if inst else '')+f" | {c['eligibility']['status']}")
        for r in a.get('rate_options',[]):
            parts=[]
            for field,label in [('base_rate','기본금리'),('max_rate','최고/상단금리'),('min_rate','하단금리'),('average_rate','평균금리'),('term_months','기간')]:
                if field in r:
                    v=r[field]; parts.append(f"{label} {v.get('value') if isinstance(v,dict) else v}{'개월' if field=='term_months' else '%'}")
            if parts: write('   '+' / '.join(parts))
        for b in a.get('benefits',[]):
            if b.get('description'): write('   혜택: '+b['description'][:500])
        if c.get('summary_reason'): write('   '+c['summary_reason'])
        if c.get('application_url') or c.get('official_url'): write('   '+(c.get('application_url') or c.get('official_url')))
        if c.get('as_of'): write('   공시 기준일: '+c['as_of'])
        if c['eligibility'].get('unverified_conditions'): write('   확인 필요: '+', '.join(c['eligibility']['unverified_conditions']))
    for f in data['facts']:
        v=f['value']; write(f"- {f.get('target_name') or f['entity_ref']['id']} / {f['field']} [{f['status']}]: "+(json.dumps(v,ensure_ascii=False,default=str) if not isinstance(v,str) else v))
    if result['warnings']: write('경고: '+', '.join(result['warnings']))
    write(f"상세 조회 후보 {meta['retrieved_count']} / 검토 {meta['reviewed_count']} / 추천 {meta['selected_count']}")
    if meta['outcome']=='no_match': write('검색 범위 내 확인된 후보 없음. :check로 DB 상품/정책 적재 상태를 확인할 수 있습니다.')


def make_agent(domain, searcher, selector, planner=None):
    factory = {"product": build_financial_product_agent, "policy": build_policy_agent}[domain]
    return factory(searcher, selector=selector, planner=planner or False)


def plan_question(domain, question, profile, planner):
    """Standalone planning through the agent module itself (the production path)."""
    agent = make_agent(domain, lambda request: [], lambda context: {}, planner)
    return agent.plan(make_payload(domain, question, {PLANNING: AGENT_PLANNED}, profile))


def run_question(domain, question, spec, profile, searcher, selector, *, read=input, write=print, source_label="FIXTURE", review_label="MOCK", max_clarifications=1, compact=False, planner=None, plan_source=None):
    """Run one spec. With plan_source the spec is the agent's own plan for a
    standalone (mode-less) delegated request and runs through run_planned, including
    its bounded self-recovery, exactly as a Supervisor-dispatched request does."""
    payload = make_payload(domain, question, spec, profile)
    counts = {"search_calls": 0, "selector_calls": 0}
    def search(request):
        counts["search_calls"] += 1
        return searcher(request)
    def select(context):
        counts["selector_calls"] += 1
        return selector(context)
    agent = make_agent(domain, search, select, planner)
    for turn in range(max_clarifications + 1):
        began=perf_counter()
        if plan_source:
            result = agent.run_planned(payload, {PLANNING: AGENT_PLANNED}, payload["search_spec"], plan_source)
        else:
            result = agent.invoke(payload)
        if compact:
            _display_result(result,write)
            write(f"검색기 {counts['search_calls']}회 / 검토기 {counts['selector_calls']}회 / 이번 실행 {perf_counter()-began:.2f}초")
            if hasattr(searcher,'last_query_count'):
                write(f"Neo4j 조회 {searcher.last_query_count}회 / 정책 임베딩 {searcher.last_embedding_calls}회 (이번 실행)")
            if counts['selector_calls'] and getattr(selector,'last_calls',0):
                write(f"검토 LLM {selector.last_calls}회 (계약 교정 포함) / 토큰 {json.dumps(selector.usage,ensure_ascii=False)}")
                if getattr(selector,'last_error_codes',[]): write('검토 계약 오류: '+', '.join(selector.last_error_codes))
        else:
            write(json.dumps({"search_source": source_label, "review_source": review_label,
                              "attempt": turn+1, **counts, "result": result}, ensure_ascii=False, indent=2, default=str))
        if result["status"] != "needs_input" or turn == max_clarifications:
            return result, counts
        answers = {}
        for path in result.get("needed_fields", []):
            if path not in CLARIFICATION_FIELDS[domain]:
                continue
            for _ in range(3):
                raw = read(f"Additional info {path} (Enter=skip): ")
                try:
                    value = parse_value(path, raw)
                except (ValueError, TypeError):
                    write("Invalid value; please try again.")
                    continue
                if value is not None: answers[path] = value
                break
        if not answers:
            return result, counts
        payload.setdefault("extra_answers", {})[f"local-question-{turn+1}"] = answers
        payload["plan_revision"] += 1
        payload["run_id"] = f"local-run-{uuid4().hex}"
    return result, counts


def session(domain, searcher, selector, profile, *, planner=None, read=input, write=print, source_label="FIXTURE", review_label="MOCK", automatic=False, compact=False):
    title = "Financial Product Agent" if domain == "product" else "Policy Agent"
    write(f"[{title} | DEVELOPMENT CONSOLE] {source_label} search / {review_label} review")
    write("Type a question in Korean or English. Commands: :profile, :set, :clear, :quit, :help")
    write("질문마다 독립 실행합니다. :profile / :set 임시 프로필만 재사용하며 DB에는 쓰지 않습니다.")
    if automatic: write("자연어 질문 입력 즉시 계획 및 검색. :json 마지막 결과, :check DB 상태, :guided 수동 조건 입력.")
    last_results=[]; next_guided=False
    while True:
        try:
            question = read("\nQuestion > ").strip()
            if question.lower() in {":quit", "exit", "quit"}: return 0
            if not question: continue
            if question == ":json":
                write(json.dumps(last_results,ensure_ascii=False,indent=2,default=str)); continue
            if question == ":check":
                if not callable(getattr(searcher,'check',None)):
                    write('현재 검색기는 DB 진단을 지원하지 않습니다.'); continue
                from .neo4j_searcher import LiveSearchError
                try:
                    write(json.dumps(searcher.check(domain),ensure_ascii=False,indent=2,default=str))
                except LiveSearchError as exc:
                    write('['+str(exc)+']')
                continue
            if question == ":guided":
                next_guided=True; write("다음 질문은 수동 조건 모드로 진행합니다."); continue
            if question == ":help":
                write("질문 직접 입력 / :profile 임시 JSON / :set 한 필드 / :clear 초기화 / :json 마지막 결과 / :check DB 상태 / :guided 다음 질문 수동 설정 / :quit 종료")
                continue
            if question == ":clear":
                profile = deepcopy(EMPTY_PROFILE); write("Local test profile cleared."); continue
            if question == ":set":
                fields = sorted(CLARIFICATION_FIELDS[domain] | {"basic_profile.age"})
                for index, field in enumerate(fields, 1):
                    write(f"{index}. {field}")
                key = read("Field number (Enter=cancel): ").strip()
                if not key: continue
                index = int(key)
                if not 1 <= index <= len(fields): raise ValueError("Invalid field number")
                path = fields[index - 1]
                raw = read("Value (KRW integer / ISO date / true or false / text; null=unknown, Enter=cancel): ").strip()
                if not raw: continue
                section, key = path.split(".")
                updated = deepcopy(profile)
                updated[section][key] = parse_value(path, raw)
                profile = load_profile(domain, updated)
                write("Local test profile updated.")
                continue
            if question == ":profile":
                write('Example: {"basic_profile":{"age":25},"financial_profile":{"monthly_net_income_krw":2500000}}')
                raw = read("Paste profile JSON (one line, Enter=keep): ").strip()
                if raw: profile = load_profile(domain, json.loads(raw)); write("Local test profile updated.")
                continue
            if automatic and not next_guided:
                last_results=[]
                began=perf_counter(); plan=plan_question(domain,question,profile,planner)
                if getattr(planner, "last_error_codes", []):
                    write("계획 검증 오류 자동 교정: " + ", ".join(planner.last_error_codes))
                if plan['errors']:
                    write("계획 오류: " + ", ".join(plan['errors']))
                write(f"계획({plan['source'] or '없음'}) LLM {getattr(planner, 'last_calls', 1)}회 / {perf_counter()-began:.2f}초 / 토큰 {getattr(planner, 'usage', {})}")
                if not plan['specs']:
                    last_results=[]; write(plan['clarification'] or '검색 실행 계획을 만들지 못했습니다.'); continue
                specs=[{k:v for k,v in sp.items() if k!=PLANNING} for sp in plan['specs']]; effective=deepcopy(profile)
                for section,values in plan.get('supplied_profile',{}).items():
                    for key,value in values.items():
                        if value is not None: effective[section][key]=value
                effective=load_profile(domain,effective)
                write("검색 계획: "+json.dumps(specs,ensure_ascii=False))
                last_results=[]
                for i,spec in enumerate(specs,1):
                    if len(specs)>1: write(f"\n[검색 작업 {i}/{len(specs)}]")
                    result,_=run_question(domain, question, spec, effective, searcher, selector, read=read, write=write,
                                 source_label=source_label,review_label=review_label,compact=compact,
                                 planner=planner, plan_source=plan['source'])
                    last_results.append(result)
                continue
            next_guided=False
            choice = read("Planning [g=guided, j=JSON, Enter=g]: ").strip().lower() or 'g'
            if choice == "g": spec = guided_spec(domain, question, read, write)
            elif choice == "j": spec = normalize_spec(domain, json.loads(read("Paste search_spec JSON: ")))
            else: raise ValueError("Unknown planning mode")
            write(json.dumps(spec, ensure_ascii=False, indent=2))
            confirm = read("Run? [y=run, e=replace spec JSON, Enter=cancel]: ").strip().lower()
            if confirm == "e":
                spec = normalize_spec(domain, json.loads(read("Replacement search_spec JSON: ")))
                write(json.dumps(spec, ensure_ascii=False, indent=2)); confirm = read("Run? [y/N]: ").strip().lower()
            if confirm != "y": write("Cancelled."); continue
            result,_=run_question(domain,question,spec,profile,searcher,selector,read=read,write=write,
                                 source_label=source_label,review_label=review_label,compact=compact)
            last_results=[result]
        except (EOFError, KeyboardInterrupt):
            write("\nConsole closed."); return 0
        except (ValueError, TypeError, KeyError) as exc:
            code=str(exc) if isinstance(exc,ValueError) and str(exc).startswith('PLAN_') else 'INPUT_OR_PLAN_INVALID'
            write(f"[{code}] 검색하지 않았습니다. 질문을 다시 입력하거나 :guided로 조건을 지정하세요.")
            if code.startswith("PLAN_CONTRACT_INVALID:"):
                write("검색 계획 검증 실패. 오류 코드를 개발자에게 전달하세요. API 응답 원문과 개인정보는 표시하지 않습니다.")


def main(domain, argv=None):
    parser=argparse.ArgumentParser(description=f"Interactive live {domain} agent")
    parser.add_argument('--profile',help='Local temporary profile JSON')
    sources=parser.add_mutually_exclusive_group()
    sources.add_argument('--fixture',action='store_true',help='Explicit offline demo; never used as fallback')
    sources.add_argument('--hits',help='Explicit normalized test JSON')
    sources.add_argument('--searcher',help='Optional custom read-only module:callable')
    models=parser.add_mutually_exclusive_group()
    models.add_argument('--decision',help='Explicit static review JSON')
    models.add_argument('--live-llm',action='store_true',help='Actual OpenAI review (default for live DB)')
    models.add_argument('--mock-review',action='store_true',help='Explicit mock reviewer')
    planning=parser.add_mutually_exclusive_group()
    planning.add_argument('--auto-plan',action='store_true',help='LLM planning (default for live DB)')
    planning.add_argument('--guided',action='store_true',help='Manual planning without an LLM planning call')
    args=parser.parse_args(argv)
    from .neo4j_searcher import Neo4jSearcher, LiveSearchError
    try:
        profile=load_profile(domain,read_json(args.profile)) if args.profile else deepcopy(EMPTY_PROFILE)
        fixture=bool(args.fixture or args.hits)
        if fixture: searcher=fixture_searcher(read_json(args.hits) if args.hits else demo_hits(domain)); source='FIXTURE_ONLY'
        elif args.searcher: searcher=load_callable(args.searcher); source='LIVE_ADAPTER'
        else:
            searcher=Neo4jSearcher.from_env(); source='LIVE_NEO4J'
            # 실제 연결 오류는 가상 검색으로 대체하지 않는다.
            try: searcher.driver.verify_connectivity()
            except Exception as exc: raise LiveSearchError('NEO4J_CONNECTION_FAILED:'+type(exc).__name__) from None
        live_review=args.live_llm or not (fixture or args.mock_review or args.decision)
        auto=args.auto_plan or not (args.guided or fixture)
        live=OpenAISelector.from_env() if live_review or auto else None
        if live: print('실제 OpenAI API 호출 비용이 발생합니다. 개인 식별정보/계좌번호는 입력하지 마세요.')
        selector=live if live_review else (lambda _:read_json(args.decision)) if args.decision else mock_selector
        planner=AutoPlanner(live) if auto else None
        return session(domain,searcher,selector,profile,planner=planner,source_label=source,
                       review_label='LIVE_LLM' if live_review else 'MOCK_ONLY',automatic=auto,compact=not fixture)
    except (LiveSearchError,OSError,ValueError,TypeError,ImportError,AttributeError) as exc:
        if isinstance(exc,LiveSearchError): code=str(exc)
        elif isinstance(exc,ImportError): code='DEPENDENCY_MISSING: backend uv sync 확인'
        elif isinstance(exc,ValueError): code='CONFIG_OR_INPUT_INVALID: OPENAI_API_KEY, SEARCH_AGENT_MODEL/OPENAI_MODEL 및 입력 파일 확인'
        else: code='CONSOLE_SETUP_FAILED:'+type(exc).__name__
        print(code,file=sys.stderr); return 2
