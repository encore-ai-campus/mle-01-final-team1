"""Terminal (display-only) Fund results: preservation and follow-up questions.

Preserve successful *terminal* Fund records; normal Evidence/Reflection is still
required. A completed envelope here means only the projected subset is complete;
the original execution status remains explicit in partial_calculation. Never use
it as an upstream.
"""
from __future__ import annotations
from copy import deepcopy
import re

_CODE = re.compile(r'^[A-Za-z0-9_.:-]{1,120}$')


def _code(value):
    return value if isinstance(value, str) and _CODE.fullmatch(value) else 'unavailable'


def _project(output):
    if not isinstance(output, dict) or output.get('status') not in ('needs_input','failed'):
        return None
    d = output.get('data')
    if not isinstance(d,dict) or d.get('result_schema_version') != 'fund.v3': return None
    records=d.get('calculations'); ev=d.get('calculation_evidence')
    if not isinstance(records,list) or not 1<=len(records)<=32 or not isinstance(ev,dict): return None
    if any(not isinstance(r,dict) or r.get('status') not in ('completed','failed','needs_input') or not isinstance(r.get('alias'),str) for r in records): return None
    if len({r['alias'] for r in records}) != len(records): return None
    good=[r for r in records if r['status']=='completed']; bad=[r for r in records if r['status']!='completed']
    if not good or not (bad or d.get('missing_requirements')): return None
    refs=set(); allowed=set(output.get('evidence_refs') or []); seen=set()
    for r in good:
        ref=r.get('evidence_ref'); e=ev.get(ref,{})
        if (not isinstance(ref,str) or ref!=f"calc:{output['task_id']}:{output['run_id']}:{r['alias']}" or ref not in allowed
            or not isinstance(e,dict) or e.get('result_alias')!=r['alias'] or e.get('tool')!=r.get('tool')
            or not isinstance(e.get('inputs'),dict) or not isinstance(r.get('data'),dict)
            or not isinstance(r.get('provenance'),list) or r['provenance']!=e.get('provenance')): return None
        refs.add(ref)
        for p in r['provenance']:
            if not isinstance(p,dict): return None
            if 'calculation_evidence_ref' in p and p['calculation_evidence_ref'] not in seen: return None
            other=p.get('evidence_refs',[])
            if not isinstance(other,list) or any(not isinstance(x,str) for x in other): return None
            refs.update(other)
        other=r['data'].get('evidence_refs',[])
        if not isinstance(other,list) or any(not isinstance(x,str) for x in other): return None
        refs.update(other); seen.add(ref)
    if set(ev)!=seen or not refs<=allowed: return None
    aliases={r['alias'] for r in good}
    # Existing display descriptors are derived from completed records only. Reject
    # any inconsistent projection rather than repairing unverifiable financial data.
    for key in ('metrics','series','goal_results','asset_snapshots'):
        items=d.get(key)
        if not isinstance(items,list): return None
        for m in items:
            if not isinstance(m,dict): return None
            source=m.get('source') or {}
            alias=m.get('calculation_alias') if key=='metrics' else source.get('calculation_alias') if isinstance(source,dict) else None
            if alias not in aliases or m.get('evidence_ref') not in seen: return None
    if not (d.get('metrics') or d.get('series') or d.get('goal_results') or d.get('asset_snapshots') or d.get('roadmap')): return None
    projected=deepcopy(output); data=projected['data']; data['calculations']=deepcopy(good)
    data['calculation_evidence']={k:deepcopy(ev[k]) for k in ev if k in seen}
    # Do not copy failed input values or free-form error bodies into public metadata.
    issues=d.get('missing_requirements') or []
    missing=[{'alias':_code(i.get('alias')),'field':_code(i.get('field')),'tool':_code(i.get('tool')),
              'source':_code(i.get('source'))} for i in issues if isinstance(i,dict)][:32]
    data['partial_calculation']={'original_status':output['status'],'completed_aliases':[r['alias'] for r in good],
        'omitted_aliases':[{'alias':_code(r['alias']),'tool':_code(r.get('tool')),'status':r['status']} for r in bad],
        'missing_requirements':missing,'needed_fields':[_code(f) for f in output.get('needed_fields',[])][:32],
        'scope':'terminal_display_only'}
    projected.update(status='completed',needed_fields=[],evidence_refs=[r for r in output['evidence_refs'] if r in refs],
        summary='일부 계산만 완료되었습니다. 미완료 계산은 별도로 확인해야 합니다.')
    projected['warnings']=list(dict.fromkeys([*output['warnings'],'FUND_PARTIAL_CALCULATION','일부 계산은 필요한 정보 또는 검증 가능한 조건이 부족해 제외했습니다.']))
    return projected


def preserve_terminal_outputs(state,outbox,*,current_result=None,verify=None):
    """Apply only to unique current terminal Fund envelopes, never to inputs/reviews."""
    if current_result is None:
        from agent.graph.control import is_current_result as current_result
    if verify is None:
        from agent.nodes.review_common import fund_issues as verify
    plan=state.get('execution_plan') or {}; tasks=plan.get('tasks') or []
    consumed={d for t in tasks for d in t.get('depends_on',[])}
    candidates={t['task_id']:t for t in tasks if t.get('agent')=='fund' and t.get('status')=='running' and t['task_id'] not in consumed}
    outputs=list(outbox); diagnostics={}
    for tid,task in candidates.items():
        matches=[(i,o) for i,o in enumerate(outputs) if current_result(o,task,plan.get('revision'))]
        if len(matches)!=1: continue
        i,o=matches[0]
        try:
            p=_project(o)
            if p is None or verify(state,task,p): continue
        except (TypeError,ValueError,KeyError,ArithmeticError,AttributeError): continue
        outputs[i]=p; meta=p['data']['partial_calculation']
        diagnostics[tid]={'original_status':meta['original_status'],'completed_count':len(meta['completed_aliases']),
                          'omitted_count':len(meta['omitted_aliases']),'scope':meta['scope']}
    return outputs,diagnostics


def mark_partial_omissions(resolved):
    for tid,out in resolved.accepted.items():
        marker=(out.get('data') or {}).get('partial_calculation')
        if isinstance(marker,dict) and marker.get('scope')=='terminal_display_only':
            resolved.omit(tid,'FUND_PARTIAL_CALCULATION')


# --- Follow-up questions for display-only terminal Fund results.
# Do not change AgentOutput status or allow a projected subset to be a dependency.
# Only explicit scalar user inputs are offered; catalog conditions and tool failures
# are never converted into questions for the user.
# Explicitly allow a small set of user-supplied financial scalars. This is NOT a
# field alias table and cannot turn a public disclosure into a private contract.
FUND_USER_FIELDS=frozenset({'annual_rate_pct','principal_krw','balance_krw','original_principal_krw',
    'monthly_payment_krw','remaining_months','elapsed_months','horizon_months',
    'target_amount_krw','monthly_budget_krw','initial_goal_assets_krw','monthly_contribution_krw',
    'deposit_principal_krw','term_months','contribution_timing'})
LABELS={'financial_profile.monthly_net_income_krw':'월 실수령액',
    'financial_profile.monthly_living_expenses_krw':'월 생활비',
    'annual_rate_pct':'현재 계약의 약정금리(연 %)', 'principal_krw':'원금',
    'balance_krw':'현재 잔액','original_principal_krw':'최초 계약 원금','monthly_payment_krw':'월 상환액',
    'remaining_months':'남은 계약 기간','elapsed_months':'이미 경과한 기간','horizon_months':'비교할 평가 기간',
    'target_amount_krw':'목표 금액','monthly_budget_krw':'월 저축 예산','initial_goal_assets_krw':'현재 목표 자금',
    'contribution_timing':'납입 시점(beginning: 월초, end: 월말)'}
CATALOG_ONLY=frozenset({'annual_rate_pct','term_months'})
CATALOG_SOURCES=frozenset({'product','policy'})


def catalog_only_gap(result):
    """needs_input caused only by the candidate's own disclosed data (e.g. no
    compounding period, or the stated amount is outside its disclosed limit).
    A new plan or a user answer cannot change a disclosure."""
    issues=((result or {}).get('data') or {}).get('missing_requirements')
    return (isinstance(result,dict) and result.get('status')=='needs_input' and isinstance(issues,list) and bool(issues)
            and all(isinstance(i,dict) and i.get('source') in CATALOG_SOURCES for i in issues))


def missing_user_fields(task,output):
    data=output.get('data') or {}; marker=data.get('partial_calculation') or {}
    if output.get('status')=='needs_input':fields=output.get('needed_fields') or []
    elif (task.get('agent')=='fund' and output.get('status')=='completed' and marker.get('scope')=='terminal_display_only'
          and marker.get('original_status')=='needs_input'):
        fields=marker.get('needed_fields') or []
    else:return []
    issues=data.get('missing_requirements') or []
    if not isinstance(fields,list) or not isinstance(issues,list):return []
    result=[]
    for f in fields:
        if not isinstance(f,str):continue
        # Savings projections may state a month-end assumption; this is not a
        # user eligibility fact required to search or compare products.
        if task.get('agent')=='fund' and f=='contribution_timing':continue
        matching=[i for i in issues if isinstance(i,dict) and i.get('field')==f]
        if any(i.get('source') not in ('input','profile',None) for i in matching):continue
        if task.get('candidate_source_task_id') and f in CATALOG_ONLY:
            # A candidate's term/rate must come from its actual chosen option.
            continue
        if marker and not matching:continue
        if f not in result:result.append(f)
    return result


def has_reviewed_display(state):
    """No promotion of unreviewed work; use the same final-advice resolver."""
    try:
        from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state
        resolved=resolve_state(state)
        return bool(resolved.accepted and (resolved.items or resolved.outcomes))
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):return False
