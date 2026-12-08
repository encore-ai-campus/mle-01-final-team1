"""Evidence: 현재 실행, 공시/정책/계산 근거 및 Fund 선행 출처를 검증한다.
외부 원문 재검색을 하지 않는다. 근거 참조의 정합성을 검증하며 자료의 진실성 보증은 아니다.
"""
from __future__ import annotations
from .review_common import (active_tasks, current_result, current_reviews, obj, rows,
                            strings, text, verdict, walk_refs, source_dependencies)
from agent.node_agents.final_advice_agent.tools.result_resolver import Resolved, _resolve_fund
from agent.node_agents.search.catalog_conditions import KEY as CATALOG_CONDITIONS, SCOPE as CATALOG_SCOPE, catalog_records, unresolved_eligibility


def search_issues(output):
    data = output['data']; allowed = set(output['evidence_refs']); errors = []
    candidates = data.get('candidates'); facts = data.get('facts', [])
    mode = data.get('mode'); outcome = obj(data.get('search_meta')).get('outcome')
    if (not isinstance(candidates, list) or not isinstance(facts, list)
            or mode not in ('recommendations', 'facts', 'mixed')
            or outcome not in ('found', 'partial', 'no_match', 'unsupported_scope')):
        return ['검색 결과의 mode/outcome/배열 계약 오류']
    if outcome in ('no_match', 'unsupported_scope') and (candidates or facts):
        errors.append('검색 결과 없음과 반환 후보·사실이 충돌합니다.')
    if mode == 'facts' and candidates or mode == 'recommendations' and facts:
        errors.append('검색 작업 모드와 결과가 일치하지 않습니다.')
    if outcome == 'found' and not candidates and not facts:
        errors.append('검색 완료 결과에 확인된 후보 또는 사실이 없습니다.')
    ids = set()
    for c in candidates:
        if not isinstance(c, dict) or not text(c.get('candidate_id')) or c['candidate_id'] in ids:
            errors.append('후보 ID 누락 또는 중복'); continue
        ids.add(c['candidate_id'])
        refs = c.get('evidence_refs')
        if (not text(c.get('name')) or not strings(refs) or not refs or not set(refs) <= allowed
                or not isinstance(c.get('key_attributes'), dict)):
            errors.append('후보의 이름·원본 근거·속성 불일치'); continue
        if any(not text(ref) or ref not in set(refs) for ref in walk_refs(c)):
            errors.append('후보의 개별 근거가 원본 근거 목록과 일치하지 않습니다.')
        eligibility = obj(c.get('eligibility'))
        if eligibility.get('status') not in ('eligible', 'needs_check') or c.get('availability') not in ('active','unknown'):
            errors.append('신청·가입 불가/미확인 후보를 확정 추천한 결과'); continue
        catalog = catalog_records(c)
        if (CATALOG_CONDITIONS in c['key_attributes'] or eligibility.get('assessment_scope') == CATALOG_SCOPE) and (catalog is None or eligibility.get('assessment_scope') != CATALOG_SCOPE):
            errors.append('공시 조건 판정의 근거 또는 범위가 일치하지 않습니다.')
        if eligibility.get('status') == 'eligible' and (eligibility.get('unverified_conditions') or eligibility.get('unmatched_conditions')
                or (catalog is None and c['availability'] != 'active') or unresolved_eligibility(c)):
            errors.append('미확인 또는 불충족 조건이 확정 자격으로 표시되었습니다.')
        attrs = c['key_attributes']
        if 'product_type' in c:
            options = rows(attrs.get('rate_options')); selected = c.get('selected_rate_option_id')
            if options and (not text(selected) or sum(isinstance(o,dict) and o.get('rate_option_id') == selected for o in options) != 1):
                errors.append('선택된 금리 옵션이 유일하지 않습니다.')
    seen = set()
    for fact in facts:
        if not isinstance(fact,dict) or not text(fact.get('fact_id')) or fact['fact_id'] in seen:
            errors.append('사실 ID 누락 또는 중복'); continue
        seen.add(fact['fact_id']); status = fact.get('status'); ref = fact.get('evidence_ref')
        if status not in ('verified','user_reported','unknown','conflicting') or not text(fact.get('field')) or not isinstance(fact.get('entity_ref'),dict):
            errors.append('사실 조회 상태 또는 식별 계약 오류'); continue
        if status == 'verified' and (fact.get('value') is None or not text(ref) or ref not in allowed):
            errors.append('검증 사실의 값 또는 근거 누락')
        if status == 'user_reported' and (fact.get('value') is None or ref is not None and (not text(ref) or ref not in allowed)):
            errors.append('사용자 진술의 값 또는 참조 오류')
        # Nested facts (e.g. rate_options) may have field-level references not listed at
        # the envelope level: only the original fact's own reference is authoritative.
    return errors


def _check_provenance(state, task, output):
    errors = []; data = output['data']; deps = source_dependencies(state, task)
    candidates = {(tid, out['run_id'], c['candidate_id']) for tid,out in deps.items()
                  for c in rows(out['data'].get('candidates')) if isinstance(c,dict) and text(c.get('candidate_id'))}
    completed = {}; refs = set(output['evidence_refs'])
    records = data.get('calculations'); evs = data.get('calculation_evidence')
    if not isinstance(records,list) or not 1 <= len(records) <= 32 or not isinstance(evs,dict):
        return ['Fund 계산 원본 또는 근거 자료 누락']
    for r in records:
        if not isinstance(r,dict) or r.get('status')!='completed' or not text(r.get('alias')) or not text(r.get('tool')):
            errors.append('완료된 Fund 작업에 미완료 계산이 포함되었습니다.'); continue
        alias=r['alias']; ref=r.get('evidence_ref'); e=obj(evs.get(ref)) if text(ref) else {}
        if (alias in completed or ref != f"calc:{output['task_id']}:{output['run_id']}:{alias}"
                or ref not in refs or e.get('result_alias')!=alias or e.get('tool')!=r['tool']
                or not isinstance(e.get('inputs'),dict) or not isinstance(r.get('data'),dict)
                or not isinstance(r.get('provenance'),list) or e.get('provenance')!=r['provenance']):
            errors.append('Fund 계산 원본·별칭·근거의 정합성 오류'); continue
        for p in r['provenance']:
            if not isinstance(p,dict):
                errors.append('Fund 계산 입력 근거 형식 오류'); continue
            if p.get('input_source')=='derived':
                from agent.consultation.clarification import valid_fact
                facts=(state.get('consultation_context') or {}).get('facts') or {}
                parts=str(p.get('ref') or '').split('.')
                key=parts[1] if len(parts)==3 and parts[0]=='consultation' and parts[2]=='value' else None
                fact=facts.get(key) if key else None
                # Any documented derivation, re-checked from its stated inputs, used as-is.
                if (task.get('scenario_id') is not None or key is None
                        or not valid_fact(key,fact,facts) or fact.get('source')!='derived'
                        or e['inputs'].get(p.get('field'))!=fact.get('value')):
                    errors.append('상담 파생값의 산술 또는 출처가 일치하지 않습니다.')
            crefs=rows(p.get('candidate_refs')) + ([p['candidate_ref']] if 'candidate_ref' in p else [])
            for candidate in crefs:
                key=tuple(candidate.split('/',2)) if isinstance(candidate,str) else ()
                if key not in candidates:
                    errors.append('현재 직접 선행 작업에 없는 상품·정책을 계산에 사용했습니다.')
            if 'source_task_id' in p or 'source_run_id' in p:
                dep=deps.get(p.get('source_task_id'))
                if not dep or p.get('source_run_id')!=dep['run_id']:
                    errors.append('Fund 계산의 선행 실행 참조가 일치하지 않습니다.')
                elif p.get('fact_status'):
                    matched=[f for f in rows(dep['data'].get('facts')) if isinstance(f,dict)
                        and f.get('entity_ref')==p.get('entity_ref') and f.get('status')==p['fact_status']
                        and (not p.get('evidence_refs') or f.get('evidence_ref') in p['evidence_refs'])]
                    if not matched or p['fact_status'] not in ('verified','user_reported'):
                        errors.append('미확인 계약 사실을 계산에 사용했습니다.')
            if 'calculation_evidence_ref' in p and p['calculation_evidence_ref'] not in completed.values():
                errors.append('계산 내부 선행 근거가 누락되거나 순환 참조합니다.')
            if any(not text(x) or x not in refs for x in rows(p.get('evidence_refs'))):
                errors.append('계산 입력 근거 참조 누락')
        completed[alias]=ref
    if set(evs)!=set(completed.values()): errors.append('계산 근거 목록에 누락되거나 사용되지 않은 원본이 있습니다.')
    return errors


def fund_issues(state, task, output):
    errors=_check_provenance(state,task,output)
    from agent.candidates.fanout import scope_issues
    errors.extend(scope_issues(task,source_dependencies(state,task),output,(state.get("execution_plan") or {}).get("revision")))
    if errors: return errors
    data=output['data']
    if data.get('result_schema_version')!='fund.v3' or not text(data.get('as_of')):
        return ['Fund 결과 스키마 또는 기준일 누락']
    if any(not isinstance(data.get(k),list) for k in ('metrics','series','goal_results','asset_snapshots')):
        return ['Fund 표시용 원본 배열 누락']
    # Reuse the exact display reference checks, without pretending any review has passed.
    resolved=Resolved('',{},[],None)
    try:
        _resolve_fund(resolved,output)
    except (ValueError,TypeError,KeyError,ArithmeticError):
        return ['Fund 표시용 원본 참조를 해석할 수 없습니다.']
    errors.extend('Fund 원본 참조 오류: '+x['code'] for x in resolved.omissions)
    records={r['alias']:r for r in data['calculations']}
    for metric in data['metrics']:
        if not isinstance(metric,dict): errors.append('Fund 수치 형식 오류'); continue
        r=records.get(metric.get('calculation_alias'))
        if not r: continue
        # Same metric naming/unit contract as Fund result_view; a wrong unit can invert decisions.
        name=metric.get('name',''); unit=metric.get('unit'); expected=None
        monthly={'new_savings_capacity_krw','required_monthly_contribution_krw','max_monthly_contribution_krw','unallocated_monthly_budget_krw','base_monthly_surplus_krw','first_month_payment_krw','last_month_payment_krw','max_payment_krw'}
        if name.endswith('_krw'): expected='KRW/month' if name.startswith('monthly_') or name in monthly else 'KRW'
        elif name.endswith('_pct'): expected='%'
        elif name.endswith('_months') or name=='months': expected='month'
        if expected and unit!=expected: errors.append('Fund 수치의 표시 단위가 원본과 다릅니다.')
        prov=r.get('provenance',[])
        kind='assumed' if output['scenario_id'] is not None or r['tool'] in ('project_future_assets','calculate_policy_benefit') or any(p.get('value_kind')=='assumed' for p in prov) else 'planned' if any(p.get('value_kind')=='planned' for p in prov) else 'estimated'
        if metric.get('value_kind')!=kind: errors.append('Fund 수치의 실제/추정/가정 구분이 원본과 다릅니다.')
    if not resolved.items: errors.append('표시 가능한 검증 계산 결과가 없습니다.')
    return errors


def run_evidence(state):
    """`review_results` Evidence 슬롯만 갱신한다. 미완료는 검수하지 않는다."""
    plan=obj(state.get('execution_plan')); results=obj(state.get('agent_results')); reviews=current_reviews(state)
    counts={'passed':0,'needs_check':0,'revise':0,'reused':0}
    for task in active_tasks(state):
        tid=task['task_id']; output=results.get(tid)
        if not current_result(task,output,plan.get('revision')): continue
        review=reviews.setdefault(tid,{'target_run_id':task['run_id']})
        if 'evidence' in review:
            counts['reused']+=1; continue
        try:
            errors=fund_issues(state,task,output) if task['agent']=='fund' else search_issues(output) if task['agent'] in ('product','policy') else ['미등록 전문 작업']
        except (KeyError,TypeError,ValueError,ArithmeticError):
            errors=['Evidence 검증 입력 형식 오류']
        check=verdict('revise' if errors else 'passed',errors)
        review['evidence']=check; review.pop('reflection',None); counts[check['status']]+=1
    return reviews,counts
