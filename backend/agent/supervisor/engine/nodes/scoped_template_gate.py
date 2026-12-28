"""Narrow, evidence-bound complex recipe promotion.

These routes use the existing server-owned scoped_registry and deterministic
Fund markers. Anything ambiguous stays on bounded recipe-guided Reason.
"""
from copy import deepcopy
import re

from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.services.scenarios import prepare_scenarios
from agent.consultation.scope import registry_for, roadmap_ready, roadmap_values, ROADMAP_MARKER, KEEP_MARKER, SWITCH_MARKER, EXISTING_MARKER, TASK_PREFIX

# Keeping the existing contract unchanged, in the ways users say it.
KEEP_INTENT=(r'계속\s*유지|그대로\s*(?:유지|두|둘|놔)|유지하고\s*싶|유지할\s*(?:거|예정|계획)|유지하면서|해지\s*하지|변경\s*하지'
             r'|그대로\s*(?:가져|들고|납입|넣)|안\s*깨고|깨지\s*않|건드리지\s*않'
             r'|(?:해지|해약)(?:를|은|는)?\s*(?:하지|하진|안\s*하|할\s*(?:생각|계획|마음)(?:은|이|도)?\s*없)')


def _row(reg, ref):
    row=(reg.get('facts') or {}).get(ref)
    return row if isinstance(row,dict) else {}


def _verified_reported(row,question):
    return (row.get('source')=='user_reported' and isinstance(row.get('quote'),str)
            and row['quote'] and row['quote'] in question and row.get('value') is not None)


def _verified_slot(reg,row,question):
    """A quoted slot, or a server-derived slot whose every input is a quoted slot."""
    if _verified_reported(row,question):return True
    sources=row.get('derived_from') or []
    return (row.get('source')=='derived' and row.get('value') is not None and bool(sources)
            and all(_verified_reported(_row(reg,ref),question) for ref in sources))


def _no(why,code):
    # Bounded reason code for diagnostics only; never user values.
    if why is not None:why.append(code)
    return None


def _existing_principal_task(reg,question):
    """The kept contract's paid-to-date and full-term principal, when every
    contract term is the user's own quote; otherwise the plan stays unchanged."""
    h=reg.get('reported_holding') or {}; refs=h.get('fields') or {}
    if h.get('product_type')!='savings' or h.get('source')!='user_reported':return None
    rows={k:_row(reg,refs.get(k)) for k in ('monthly_contribution_krw','contract_term_months','elapsed_months')}
    if not all(_verified_reported(row,question) for row in rows.values()):return None
    monthly,term,elapsed=(rows[k]['value'] for k in ('monthly_contribution_krw','contract_term_months','elapsed_months'))
    if not (all(type(x) is int for x in (monthly,term,elapsed)) and monthly>0 and 0<elapsed<term):return None
    said='; '.join(label+' '+rows[k]['quote'] for k,label in (('monthly_contribution_krw','기존 월 납입액'),('contract_term_months','전체 약정기간'),('elapsed_months','납입 경과기간')))
    return {'task_id':TASK_PREFIX+'template_existing','agent':'fund','scenario_id':None,'depends_on':[],
            'objective':EXISTING_MARKER+' 유지할 기존 계약(사용자 진술, 실제 약정 확인 필요): '+said+'. '
                        '지금까지 납입한 원금과 만기까지 납입할 총 원금을 각각 이자 제외로 계산. 신규 적금 원금과 합산하지 않음.'}


def clarification_for(tid, why, source):
    if not why:
        return None
    code = why[-1]
    if tid == 'multi_goal_planning':
        return ('목표마다 이름과 금액, 기한을 적고, 매달 저축할 수 있는 금액과 지금 모아둔 돈을 한 번에 다시 알려주세요.'
                if code == 'NO_SCOPED_REGISTRY' else None)
    if tid not in {'maintain_and_add','contract_switch'}:
        return None
    if code == 'CONTRACT_QUOTE_UNVERIFIED':
        fields = ((registry_for(source) or {}).get('reported_holding') or {}).get('fields') or {}
        if 'annual_rate_pct' not in fields:
            return '유지와 해지를 비교하려면 기존 적금의 약정금리가 필요합니다. 해지 이율과 구분해 계약 조건과 비교 요청을 함께 적어 주세요.'
    return {
        'ADD_FACTS_UNVERIFIED':'기존 납입액과 별도로 새 적금에 매달 얼마를 넣으실 건가요? 유지할 계약과 추가 가입 조건을 함께 적어 주세요.',
        'ADD_BUDGET_INVALID':'기존 적금을 유지하면서 추가 납입할 월 금액을 양수로 적어 주세요.',
        'KEEP_INTENT_MISSING':'기존 계약을 유지할지 해지할지, 새로 가입할 상품 조건과 함께 알려주세요.',
        'RECOMMEND_INTENT_MISSING':'유지할 계약과 함께, 새로 가입할 적금을 추천받고 싶다는 점을 한 문장으로 적어 주세요.',
        'NO_SCOPED_REGISTRY':'기존 적금의 상품명, 월 납입액, 전체 기간과 납입한 개월 수를 원하는 상담 내용과 함께 다시 적어 주세요. 납입한 기간은 전체 기간보다 짧아야 합니다.',
        'REPORTED_NAME_UNVERIFIED':'기존 적금의 정확한 상품명을 납입 조건, 비교 요청과 함께 다시 적어 주세요.',
        'NO_REPORTED_SAVINGS':'비교할 기존 적금의 상품명, 월 납입액, 전체 기간과 납입한 개월 수를 함께 알려주세요.',
        'CONTRACT_INTAKE_MISSING':'기존 적금 이름과 현재 납입 중인 조건을 포함해 비교 요청을 다시 적어 주세요.',
        'CONTRACT_FACTS_INCONSISTENT':'월 납입액과 납입한 개월 수, 납입 원금이 일치하는지 확인하고 만기까지 남은 기간을 기준으로 다시 적어 주세요.',
        'HORIZON_QUOTE_UNVERIFIED':'유지와 해지 후 재가입을 어느 시점에 비교할지 계약 조건과 함께 알려주세요.',
        'EXIT_RATE_AMBIGUOUS':'비교에 적용할 중도해지 이율을 하나만 정해 기존 계약 조건과 함께 알려주세요.',
    }.get(code)


def scoped_decision(tid,question,source,intent,why=None):
    if any(q.get('status')=='pending' for q in source.get('pending_input') or []):return _no(why,'PENDING_INPUT')
    if source.get('phase')=='waiting_for_user':return _no(why,'WAITING_FOR_USER')  # never reinterpret scoped answers as fresh facts
    reg=registry_for(source)
    if not reg:return _no(why,'NO_SCOPED_REGISTRY')
    # Explicit principal-only goal allocation can use the existing pure Fund tool.
    # Product recommendation/mixed goal questions retain the richer guided DAG.
    if tid=='multi_goal_planning':
        explicit=re.search(r'원금\s*(?:기준|만(?:으로)?)|이자(?:는|를)?\s*(?:제외|없이|빼고)|배분만|상품\s*추천\s*없이',question)
        # A plan/allocation request that names no product, rate or other domain is
        # the same principal allocation; anything product-shaped stays guided.
        plan_only=(re.search(r'(?:저축|저금|적립|자금)\s*계획|계획\s*(?:을\s*)?(?:세워|짜|만들)|배분|나눠|로드맵|월별\s*계획',question)
                   and not re.search(r'추천|상품|적금|예금|금리|이자|수익|투자|펀드|주식|대출|정책|지원금',question))
        if not roadmap_ready(reg, allow_initial_assets=True):return _no(why,'ROADMAP_NOT_READY')
        if not (explicit or plan_only):return _no(why,'NOT_PLAN_ONLY_REQUEST')
        goals=reg.get('goals') or []
        if not all(_verified_reported(_row(reg,g[k]),question) for g in goals for k in ('amount_ref','term_ref')):return _no(why,'GOAL_QUOTE_UNVERIFIED')
        if not _verified_reported(_row(reg,'roadmap:monthly_budget_krw'),question):return _no(why,'BUDGET_QUOTE_UNVERIFIED')
        initial = _row(reg, 'roadmap:initial_assets_krw')
        if initial.get('value') != 0 and not roadmap_values(reg, question, source.get('turn_id')):
            return _no(why, 'ROADMAP_INITIAL_ASSETS_UNVERIFIED')
        d=deepcopy(intent);d.update(analysis_mode='roadmap')
        task={'task_id':TASK_PREFIX+'template_roadmap','agent':'fund','scenario_id':None,'depends_on':[],
              'objective':ROADMAP_MARKER+' 사용자 진술 기반 원금 배분만 계산. 목표 기한과 월 예산 보존; 중복 배정 금지.'}
        if initial.get('value', 0) > 0:
            task['objective'] += (' 초기저축 '+initial['quote']+'은 만기가 빠른 목표부터 목표액 한도 내 한 번만 배정; 남은 초기저축은 미배정 자금으로 유지.')
        return {'kind':'submit_plan','reason':'검증된 목표별 원금 배분 레시피','intent':d,'execution_plan':{'tasks':[task]}}
    if tid=='maintain_and_add':
        new=_row(reg,'new_savings:monthly_contribution_krw')
        if not reg.get('reported_savings_present') or reg.get('goals') or not _verified_reported(new,question):return _no(why,'ADD_FACTS_UNVERIFIED')
        if type(new['value']) is not int or new['value']<=0:return _no(why,'ADD_BUDGET_INVALID')
        if not re.search(KEEP_INTENT,question):return _no(why,'KEEP_INTENT_MISSING')
        if not re.search(r'추천|적합한\s*상품|새로운\s*상품|신규\s*(?:상품|적금)|찾고\s*있|어떤\s*(?:적금|상품)|좋을까',question):return _no(why,'RECOMMEND_INTENT_MISSING')
        if re.search(r'해지\s*(?:후|하면|할까)|갈아타|대출|지원정책|지원금',question):return _no(why,'OTHER_DOMAIN_REQUEST')
        # No new period is invented from the old contract. The candidate's own
        # public term will be used; the scoped input projector supplies new budget.
        spec={'mode':'recommendations','product_types':['savings'],'requested_limit':3,
              'review_focus':['신규 적금만 검색; 기존 계약 변경 금지','추가 월 납입 가능액 및 가입한도 확인']}
        tasks=[{'task_id':'new_search','agent':'product','objective':f'기존 계약 유지. 추가 월 예산 {new["quote"]}만 사용하여 신규 적금 후보 검색. 기존 계약 기간을 새 기간으로 사용하지 말 것.',
                'depends_on':[],'scenario_id':None,'search_spec':spec},
               {'task_id':'new_candidate','agent':'fund','objective':f'신규 후보만 추가 월 {new["quote"]}으로 독립 계산. 후보 공시 기간과 조건 사용; 기존 계약 원금과 합산하지 않음.',
                'depends_on':['new_search'],'scenario_id':None,'candidate_source_task_id':'new_search'}]
        term=_row(reg,'new_savings:term_months')
        if _verified_reported(term,question):
            spec['filters']=[{'field':'term_months','op':'eq','value':term['value']}]
            for task in tasks:
                task['objective']+=f" 신규 가입 기간은 {term['quote']}."
        existing=_existing_principal_task(reg,question)
        if existing:tasks.insert(0,existing)
        return {'kind':'submit_plan','reason':'검증된 기존 계약 보호 및 신규 예산 레시피','intent':intent,'execution_plan':{'tasks':tasks}}
    if tid!='contract_switch':return _no(why,'NOT_SCOPED_TEMPLATE')
    from agent.consultation.amounts import EARLY_RATE_IN_SOURCE
    early=_row(reg,'comparison:assumed_early_termination_rate_pct')
    if EARLY_RATE_IN_SOURCE.search(question) and not early:return _no(why,'EXIT_RATE_AMBIGUOUS')
    h=reg.get('reported_holding') or {}; refs=h.get('fields') or {}
    fields={k:_row(reg,refs.get(k)) for k in ('monthly_contribution_krw','contract_term_months','elapsed_months','annual_rate_pct','principal_krw','remaining_months','paid_principal_estimate_krw')}
    if h.get('product_type')!='savings' or h.get('source')!='user_reported':return _no(why,'NO_REPORTED_SAVINGS')
    # Slots: the four contract terms are quoted; the paid principal is quoted or
    # derived (monthly x elapsed); the horizon is quoted or derived (remaining term).
    if not fields['principal_krw']:fields['principal_krw']=fields['paid_principal_estimate_krw']
    keys=('monthly_contribution_krw','contract_term_months','elapsed_months','annual_rate_pct','principal_krw')
    if not all(_verified_slot(reg,fields[k],question) for k in keys):return _no(why,'CONTRACT_QUOTE_UNVERIFIED')
    monthly,term,elapsed,rate,principal=[fields[k]['value'] for k in keys]
    horizon=_row(reg,'comparison:horizon_months')
    if not _verified_slot(reg,horizon,question):return _no(why,'HORIZON_QUOTE_UNVERIFIED')
    if not (all(type(x) is int for x in (monthly,term,elapsed,principal,horizon['value'])) and monthly>0 and 0<elapsed<term<=600 and principal==monthly*elapsed and horizon['value']==term-elapsed and type(rate) in (int,float) and 0<=rate<=100):return _no(why,'CONTRACT_FACTS_INCONSISTENT')
    if reg.get('goals') or _row(reg,'new_savings:monthly_contribution_krw') or re.search(r'납입액\s*(?:변경|늘리|줄이)|월\s*저축액\s*(?:변경|늘리|줄이)|다른\s*목표|정책\s*지원',question):return _no(why,'MIXED_REQUEST')
    # The authenticated report-intake hook must confirm that the named reported
    # contract is not a matched/conflicting private account. Matched accounts
    # require the legacy verified holding/baseline path instead.
    records=(source.get('consultation_context') or {}).get('reported_contracts_v2',{}).get('records') or []
    if len(records)!=1:return _no(why,'CONTRACT_INTAKE_MISSING' if not records else 'MULTIPLE_REPORTED_CONTRACTS')
    report=records[0];name=report.get('reported_name')
    if report.get('product_type')!='savings' or not isinstance(name,str) or not name or name not in question:return _no(why,'REPORTED_NAME_UNVERIFIED')
    match=report.get('profile_match') or {}
    # The plan computes only the user's quoted terms. A loaded profile with no
    # matching account, an unloadable profile, or exactly one registered account
    # of the same name whose stored terms agree with every quote all leave those
    # quotes authoritative. Ambiguous or conflicting accounts stay on the
    # verified-holding path, where the stored terms must be reconciled first.
    loaded_no_match=match.get('field_status')=='available' and match.get('status')=='no_matching_loaded_record'
    not_loadable=match.get('field_status')!='available' and match.get('status')=='unavailable'
    agreeing=(match.get('field_status')=='available' and match.get('status')=='possible_match'
              and len(match.get('candidates') or [])==1 and not match.get('conflict_fields'))
    if not (loaded_no_match or not_loadable or agreeing):return _no(why,'PROFILE_MATCH_'+str(match.get('status') or 'missing').upper()[:40])
    # Distinct branches receive the actual user quotes and same-horizon assumption.
    facts={'contract_name':{'value':name},'contract_monthly_krw':{'value':monthly},'contract_term_months':{'value':term},'contract_elapsed_months':{'value':elapsed},'contract_rate_pct':{'value':rate},'contract_principal_krw':{'value':principal},'horizon_months':{'value':horizon['value']}}
    blueprint=compile_template(tid,question,facts)
    def said(k):
        row=fields[k]
        return row['quote'] if row.get('source')=='user_reported' else f'{row["value"]:,}원(월 납입액×경과기간 산출)'
    quotes='; '.join(label+' '+said(k) for k,label in zip(keys,('기존 월 납입액','전체 약정기간','경과기간','약정금리','현재 납입 원금')))
    origin='등록 계약과 진술 일치' if agreeing else '미등록 계약'
    basis=horizon['quote'] if horizon.get('source')=='user_reported' else f'{horizon["quote"]}(기존 계약 만기까지 남은 기간; 비교 시점 미지정으로 가정)'
    common=f'사용자 진술({origin}, 실제 약정 확인 필요): {name}; {quotes}; 비교기간 {basis}. 두 전략의 미래 월 납입예산은 동일하다고 가정; 가정임을 명시.'
    # 신규 후보 검색에는 기존 상품명을 넘기지 않는다. 이름이 보이면 검색 계획이 그 이름으로
    # 범위를 좁혀 해지할 기존 상품만 다시 후보로 돌아온다(전환 비교가 무의미해짐).
    search_common=common.replace(name,'기존 적금')
    if early:
        common+=f" 사용자 가정 중도해지 이율은 연 {early['quote']}. 실제 해지 조건과 구분."
    for s in blueprint['scenario_state']['scenarios']:s['assumptions']['notes']=common+' '+s['assumptions']['notes']
    for t in blueprint['execution_plan']['tasks']:
        if t['task_id']=='keep_projection':
            t['task_id']=TASK_PREFIX+'template_keep';t['objective']=KEEP_MARKER+' '+common+' 기존 계약 유지 만기 원금 및 사용자 약정금리 기반 조건부 이자. 실제 납입 시점/세금 미확인 명시.'
        elif t['task_id']=='switch_projection':
            # Server-owned like keep: the switch total is built from the two current
            # candidates and the user's quotes, on the same principal and horizon.
            t['task_id']=TASK_PREFIX+'template_switch'
            if early:
                # A failed public terms lookup must not block a hypothetical calculation.
                t['depends_on']=[dep for dep in t['depends_on'] if dep!='early_terms']
            t['objective']=SWITCH_MARKER+' '+common+' '+t['objective']+' 각 신규 검색의 단일 후보만 사용하고 공시 해지 조건이 불충분하면 확정 환급액/우위 판정 금지.'
        elif t['task_id']=='replacement_saving':
            t['objective']=search_common+' 기존 계약 해지 후 동일 미래 월 납입예산으로 신규 적금 1개 후보 검색. 기존 계약 상품명으로 검색 범위를 좁히지 않음.'
    d=deepcopy(intent);d.update(operation='compare',analysis_mode='strategy_compare')
    return {'kind':'submit_plan','reason':'원문과 조회 상태가 확인된 독립 유지/전환 레시피','intent':d,
            'scenario_state':prepare_scenarios(blueprint['scenario_state'])['scenario_state'],'execution_plan':blueprint['execution_plan']}
