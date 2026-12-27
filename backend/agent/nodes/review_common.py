"""현재 계획 및 검수 외피 공통 규칙. DB/LLM/State 변경 없음."""
from __future__ import annotations
from copy import deepcopy

IDENTITY = ('task_id', 'run_id', 'plan_revision', 'scenario_id')
STAGES = ('acceptance',)


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def text(value):
    return isinstance(value, str) and bool(value.strip())


def strings(value):
    return isinstance(value, list) and all(text(x) for x in value)


def current_result(task, output, revision):
    return (task.get('status') == 'completed' and text(task.get('run_id'))
            and isinstance(output, dict) and all(k in output for k in IDENTITY)
            and output['task_id'] == task.get('task_id') and output['run_id'] == task['run_id']
            and type(output['plan_revision']) is int and output['plan_revision'] == revision
            and output['scenario_id'] == task.get('scenario_id')
            and output.get('status') == 'completed' and isinstance(output.get('data'), dict)
            and isinstance(output.get('summary'), str)
            and all(strings(output.get(k)) for k in ('evidence_refs', 'warnings', 'needed_fields'))
            and not output['needed_fields'])


def active_tasks(state):
    return rows(obj(state.get('execution_plan')).get('tasks'))


def current_reviews(state):
    """이전 revision/run의 검수 및 다른 task의 검수를 재사용하지 않는다."""
    plan = obj(state.get('execution_plan'))
    results = obj(state.get('agent_results'))
    old = obj(state.get('review_results'))
    reviews = {}
    for task in active_tasks(state):
        tid = task['task_id']
        if not current_result(task, results.get(tid), plan.get('revision')):
            continue
        review = obj(old.get(tid))
        if review.get('target_run_id') != task['run_id']:
            continue
        reviews[tid] = {'target_run_id': task['run_id'], **{
            stage: deepcopy(review[stage]) for stage in STAGES
            if isinstance(review.get(stage), dict)
            and review[stage].get('status') in ('passed', 'needs_check', 'revise')
            and strings(review[stage].get('issues'))}}
    return reviews


def verdict(status, issues=()):
    if status not in ('passed', 'needs_check', 'revise'):
        raise ValueError('invalid review status')
    return {'status': status, 'issues': list(dict.fromkeys(issues))[:24]}


def review_passed(reviews, task, stage):
    r = obj(reviews.get(task['task_id']))
    return r.get('target_run_id') == task.get('run_id') and obj(r.get(stage)).get('status') == 'passed'


def walk_refs(value):
    """구조화 원본의 evidence_ref만 확인. 자연어 문자열에서 참조를 추정하지 않는다."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'evidence_ref' and item is not None:
                yield item
            elif isinstance(item, (dict, list)):
                yield from walk_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk_refs(item)


def source_dependencies(state, task):
    """현재 계획의 직접 선행 작업만 허용한다."""
    plan = obj(state.get('execution_plan'))
    results = obj(state.get('agent_results'))
    by_id = {t['task_id']: t for t in active_tasks(state)}
    dependencies = {}
    for tid in task.get('depends_on', []):
        dep = by_id.get(tid)
        if (dep is not None and dep.get('scenario_id') in (None, task.get('scenario_id'))
                and current_result(dep, results.get(tid), plan.get('revision'))):
            dependencies[tid] = results[tid]
    return dependencies

def search_issues(output):
    from agent.node_agents.search.catalog_conditions import KEY as CATALOG_CONDITIONS, SCOPE as CATALOG_SCOPE, catalog_records, unresolved_eligibility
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
                from agent.consultation.clarification import valid_fact, with_deposit_split
                from agent.consultation.context import task_inputs
                facts=with_deposit_split(task_inputs(state.get('consultation_context'),task,state.get('scenario_state')))
                goal=p.get('derivation')=='goal_allocation_fixed_monthly'
                if goal:
                    # A goal candidate's tranche: projected again from the registry, then re-derived.
                    from agent.consultation.scope import project_inputs
                    facts=project_inputs(state,task,facts)
                parts=str(p.get('ref') or '').split('.')
                key=parts[1] if len(parts)==3 and parts[0]=='consultation' and parts[2]=='value' else None
                fact=facts.get(key) if key else None
                # Any documented derivation, re-checked from its stated inputs, used as-is.
                if (task.get('scenario_id') is not None or key is None
                        or not valid_fact(key,fact,facts,goal_allocation=goal and bool(task.get('candidate_scope')) and r['tool']=='calculate_savings_maturity')
                        or fact.get('source')!='derived'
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
    from agent.supervisor.engine.execution.scoped_runtime import verify_fund_output
    errors.extend(verify_fund_output(state, task, output))
    from agent.candidates.fanout import scope_issues
    errors.extend(scope_issues(task,source_dependencies(state,task),output,(state.get("execution_plan") or {}).get("revision")))
    if errors: return errors
    data=output['data']
    if data.get('result_schema_version')!='fund.v3' or not text(data.get('as_of')):
        return ['Fund 결과 스키마 또는 기준일 누락']
    if any(not isinstance(data.get(k),list) for k in ('metrics','series','goal_results','asset_snapshots')):
        return ['Fund 표시용 원본 배열 누락']
    # Reuse the exact display reference checks, without pretending any review has passed.
    from agent.node_agents.final_advice_agent.tools.result_resolver import Resolved, _resolve_fund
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

def replay_fund(output):
    """Fund 원본 도구를 같은 입력으로 재현한다. 새 입력/계산 결과는 절대 채택하지 않는다."""
    from agent.node_agents.fund_agent.tools import discover_tools
    from agent.node_agents.fund_agent.runtime.core import json_value
    specs=discover_tools(); data=output['data']; errors=[]
    for record in data['calculations']:
        try:
            spec=specs[record['tool']]; e=data['calculation_evidence'][record['evidence_ref']]
            expected=json_value(spec.function(spec.schema.model_validate(e['inputs'])))
            if expected!=record['data']: errors.append(f"계산 {record['alias']}의 원본 수치와 재현 결과가 다릅니다.")
        except Exception:
            errors.append(f"계산 {record.get('alias','unknown')}의 입력 또는 도구를 재현할 수 없습니다.")
    return errors

def _projection_checks(state,task,out):
    if task['agent']!='fund': return []
    branch=next((s for s in rows(obj(state.get('scenario_state')).get('scenarios')) if s.get('id')==task.get('scenario_id')),None)
    errors=[]
    for r in rows(out['data'].get('calculations')):
        if r.get('tool')!='project_future_assets': continue
        d=obj(r.get('data')); e=obj(obj(out['data'].get('calculation_evidence')).get(r.get('evidence_ref'))); inputs=obj(e.get('inputs'))
        expected=obj(obj(branch).get('assumptions')).get('horizon_months')
        if expected is not None and inputs.get('horizon_months')!=expected:
            errors.append('시나리오 평가 기간과 Fund 자산 전망 기간이 다릅니다.')
        schedule=rows(d.get('schedule'))
        if len(schedule)!=inputs.get('horizon_months') or [x.get('month') for x in schedule]!=list(range(1,len(schedule)+1)):
            errors.append('월별 전망의 평가 기간 또는 월 순서가 일치하지 않습니다.')
    return errors


# Collector result acceptance (deterministic; no separate review stage).
def acceptance_passed(review, run):
    return (isinstance(run, str) and bool(run)
            and isinstance(review, dict) and review.get('target_run_id') == run
            and isinstance(review.get('acceptance'), dict)
            and review['acceptance'].get('status') == 'passed'
            and strings(review['acceptance'].get('issues')))


def run_acceptance(state, *, replay=None):
    """Validate completed current results before a dependent task can consume them.

    A previous Evidence/Reflection verdict is not an acceptance verdict.
    Keep genuine contract/provenance/replay failures local to the affected task.
    No model, no search, and no modification of the original result.
    """
    plan = obj(state.get('execution_plan'))
    tasks = active_tasks(state)
    results = obj(state.get('agent_results'))
    previous = current_reviews(state)
    reviews = {}
    counts = {'passed': 0, 'revise': 0, 'needs_check': 0, 'reused': 0}
    by_id = {t['task_id']: t for t in tasks}
    remaining = dict(by_id)
    while remaining:
        ready = [t for t in remaining.values() if not set(t.get('depends_on', [])) & remaining.keys()]
        if not ready:
            # Plan validation normally rejects cycles before dispatch.
            break
        for task in ready:
            tid = task['task_id']
            remaining.pop(tid)
            output = results.get(tid)
            if not current_result(task, output, plan.get('revision')):
                continue
            if any(dep not in by_id or not acceptance_passed(reviews.get(dep), by_id[dep].get('run_id'))
                   or by_id[dep].get('scenario_id') not in (None, task.get('scenario_id'))
                   or bool(obj(obj(results.get(dep)).get('data')).get('partial_calculation'))
                   for dep in task.get('depends_on', [])):
                check = verdict('needs_check', ['필수 선행 결과가 수락되지 않았습니다.'])
            elif acceptance_passed(previous.get(tid), task.get('run_id')):
                # Same server-owned current result and already accepted dependencies.
                check = previous[tid]['acceptance']
                counts['reused'] += 1
            else:
                try:
                    if task['agent'] in ('product', 'policy'):
                        errors = search_issues(output)
                    elif task['agent'] == 'fund':
                        errors = fund_issues(state, task, output)
                        if not errors:
                            errors = [*_projection_checks(state, task, output),
                                      *(replay or replay_fund)(output)]
                    else:
                        errors = ['미등록 전문 작업']
                except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
                    errors = ['결과 수락 검증 입력 오류']
                check = verdict('revise' if errors else 'passed', errors)
            reviews[tid] = {'target_run_id': task['run_id'], 'acceptance': check}
            counts[check['status']] += 1
    return reviews, counts
