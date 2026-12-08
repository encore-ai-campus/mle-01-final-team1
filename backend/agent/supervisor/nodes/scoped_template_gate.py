"""Narrow, evidence-bound complex recipe promotion.

These routes use the existing server-owned scoped_registry and deterministic
Fund markers. Anything ambiguous stays on bounded recipe-guided Reason.
"""
from copy import deepcopy
import re

from ..node_planning.compiler import compile_template
from ..tools.scenarios import prepare_scenarios
from agent.consultation.scope import registry_for, roadmap_ready, ROADMAP_MARKER, KEEP_MARKER, SWITCH_MARKER, TASK_PREFIX


def _row(reg, ref):
    row=(reg.get('facts') or {}).get(ref)
    return row if isinstance(row,dict) else {}


def _verified_reported(row,question):
    return (row.get('source')=='user_reported' and isinstance(row.get('quote'),str)
            and row['quote'] and row['quote'] in question and row.get('value') is not None)


def scoped_decision(tid,question,source,intent):
    if any(q.get('status')=='pending' for q in source.get('pending_input') or []):return None
    if source.get('phase')=='waiting_for_user':return None  # never reinterpret scoped answers as fresh facts
    reg=registry_for(source)
    if not reg:return None
    # Explicit principal-only goal allocation can use the existing pure Fund tool.
    # Product recommendation/mixed goal questions retain the richer guided DAG.
    if tid=='multi_goal_planning':
        explicit=re.search(r'원금\s*기준|이자\s*(?:제외|없이)|배분만|상품\s*추천\s*없이',question)
        # A plan/allocation request that names no product, rate or other domain is
        # the same principal allocation; anything product-shaped stays guided.
        plan_only=(re.search(r'(?:저축|저금|적립|자금)\s*계획|배분|나눠|로드맵|월별\s*계획',question)
                   and not re.search(r'추천|상품|적금|예금|금리|이자|수익|투자|펀드|주식|대출|정책|지원금',question))
        if not roadmap_ready(reg) or not (explicit or plan_only):return None
        goals=reg.get('goals') or []
        if not all(_verified_reported(_row(reg,g[k]),question) for g in goals for k in ('amount_ref','term_ref')):return None
        if not _verified_reported(_row(reg,'roadmap:monthly_budget_krw'),question):return None
        d=deepcopy(intent);d.update(analysis_mode='roadmap')
        task={'task_id':TASK_PREFIX+'template_roadmap','agent':'fund','scenario_id':None,'depends_on':[],
              'objective':ROADMAP_MARKER+' 사용자 진술 기반 원금 배분만 계산. 목표 기한과 월 예산 보존; 중복 배정 금지.'}
        return {'kind':'submit_plan','reason':'검증된 목표별 원금 배분 레시피','intent':d,'execution_plan':{'tasks':[task]}}
    if tid=='maintain_and_add':
        new=_row(reg,'new_savings:monthly_contribution_krw')
        if not reg.get('reported_savings_present') or reg.get('goals') or not _verified_reported(new,question):return None
        if type(new['value']) is not int or new['value']<=0:return None
        if not re.search(r'계속\s*유지|그대로\s*유지|유지하고\s*싶|해지\s*하지|변경\s*하지',question):return None
        if not re.search(r'추천|적합한\s*상품|새로운\s*상품|신규\s*상품',question):return None
        if re.search(r'해지\s*(?:후|하면|할까)|갈아타|대출|지원정책|지원금',question):return None
        # No new period is invented from the old contract. The candidate's own
        # public term will be used; the scoped input projector supplies new budget.
        spec={'mode':'recommendations','product_types':['savings'],'requested_limit':3,
              'review_focus':['신규 적금만 검색; 기존 계약 변경 금지','추가 월 납입 가능액 및 가입한도 확인']}
        tasks=[{'task_id':'new_search','agent':'product','objective':f'기존 계약 유지. 추가 월 예산 {new["quote"]}만 사용하여 신규 적금 후보 검색. 기존 계약 기간을 새 기간으로 사용하지 말 것.',
                'depends_on':[],'scenario_id':None,'search_spec':spec},
               {'task_id':'new_candidate','agent':'fund','objective':f'신규 후보만 추가 월 {new["quote"]}으로 독립 계산. 후보 공시 기간과 조건 사용; 기존 계약 원금과 합산하지 않음.',
                'depends_on':['new_search'],'scenario_id':None,'candidate_source_task_id':'new_search'}]
        return {'kind':'submit_plan','reason':'검증된 기존 계약 보호 및 신규 예산 레시피','intent':intent,'execution_plan':{'tasks':tasks}}
    if tid!='contract_switch':return None
    h=reg.get('reported_holding') or {}; refs=h.get('fields') or {}
    fields={k:_row(reg,refs.get(k)) for k in ('monthly_contribution_krw','contract_term_months','elapsed_months','annual_rate_pct','principal_krw','remaining_months')}
    if h.get('product_type')!='savings' or h.get('source')!='user_reported':return None
    keys=('monthly_contribution_krw','contract_term_months','elapsed_months','annual_rate_pct','principal_krw')
    if not all(_verified_reported(fields[k],question) for k in keys):return None
    monthly,term,elapsed,rate,principal=[fields[k]['value'] for k in keys]
    horizon=_row(reg,'comparison:horizon_months')
    if not _verified_reported(horizon,question):return None
    if not (all(type(x) is int for x in (monthly,term,elapsed,principal,horizon['value'])) and monthly>0 and 0<elapsed<term<=600 and principal==monthly*elapsed and horizon['value']==term-elapsed and type(rate) in (int,float) and 0<=rate<=100):return None
    if reg.get('goals') or _row(reg,'new_savings:monthly_contribution_krw') or re.search(r'납입액\s*(?:변경|늘리|줄이)|월\s*저축액\s*(?:변경|늘리|줄이)|다른\s*목표|정책\s*지원',question):return None
    # The authenticated report-intake hook must confirm that the named reported
    # contract is not a matched/conflicting private account. Matched accounts
    # require the legacy verified holding/baseline path instead.
    records=(source.get('consultation_context') or {}).get('reported_contracts_v2',{}).get('records') or []
    if len(records)!=1:return None
    report=records[0];name=report.get('reported_name')
    if report.get('product_type')!='savings' or not isinstance(name,str) or not name or name not in question:return None
    match=report.get('profile_match') or {}
    # A loaded profile must show no matching private account (else the verified
    # holding path owns it). With no loadable profile there is nothing to match:
    # the plan stays explicitly "user statement, actual terms to confirm".
    loaded_no_match=match.get('field_status')=='available' and match.get('status')=='no_matching_loaded_record'
    not_loadable=match.get('field_status')!='available' and match.get('status')=='unavailable'
    if not (loaded_no_match or not_loadable):return None
    # Distinct branches receive the actual user quotes and same-horizon assumption.
    facts={'contract_name':{'value':name},'contract_monthly_krw':{'value':monthly},'contract_term_months':{'value':term},'contract_elapsed_months':{'value':elapsed},'contract_rate_pct':{'value':rate},'contract_principal_krw':{'value':principal},'horizon_months':{'value':horizon['value']}}
    blueprint=compile_template(tid,question,facts)
    quotes='; '.join(label+' '+fields[k]['quote'] for k,label in zip(keys,('기존 월 납입액','전체 약정기간','경과기간','약정금리','현재 납입 원금')))
    common=f'사용자 진술(미등록 계약, 실제 약정 확인 필요): {name}; {quotes}; 비교기간 {horizon["quote"]}. 두 전략의 미래 월 납입예산은 동일하다고 가정; 가정임을 명시.'
    for s in blueprint['scenario_state']['scenarios']:s['assumptions']['notes']=common+' '+s['assumptions']['notes']
    for t in blueprint['execution_plan']['tasks']:
        if t['task_id']=='keep_projection':
            t['task_id']=TASK_PREFIX+'template_keep';t['objective']=KEEP_MARKER+' '+common+' 기존 계약 유지 만기 원금 및 사용자 약정금리 기반 조건부 이자. 실제 납입 시점/세금 미확인 명시.'
        elif t['task_id']=='switch_projection':
            # Server-owned like keep: the switch total is built from the two current
            # candidates and the user's quotes, on the same principal and horizon.
            t['task_id']=TASK_PREFIX+'template_switch'
            t['objective']=SWITCH_MARKER+' '+common+' '+t['objective']+' 각 신규 검색의 단일 후보만 사용하고 공시 해지 조건이 불충분하면 확정 환급액/우위 판정 금지.'
        elif t['task_id']=='replacement_saving':t['objective']=common+' 기존 계약 해지 후 동일 미래 월 납입예산으로 신규 적금 1개 후보 검색.'
    d=deepcopy(intent);d.update(operation='compare',analysis_mode='strategy_compare')
    return {'kind':'submit_plan','reason':'원문과 조회 상태가 확인된 독립 유지/전환 레시피','intent':d,
            'scenario_state':prepare_scenarios(blueprint['scenario_state'])['scenario_state'],'execution_plan':blueprint['execution_plan']}
