"""Read-only decision and actual repository contract validation boundary.

No monkeypatch, DB write, branch creation, or default server switch. The existing
validators own revision, candidate budget, snapshot and approval rules.
"""
from copy import deepcopy


def decision_from_preview(preview, *, operation='new', structural_only=False):
    tid=preview['template_id'];mode=preview['analysis_mode']
    intent={'purpose':preview['template_title'],'operation':'compare' if mode=='strategy_compare' else operation,'supplied_values':{}}
    if mode in ('candidate_compare','strategy_compare','roadmap'):intent['analysis_mode']=mode
    if not structural_only and (preview.get('scenario_execution_policy')=='guidance_only'
                                or preview.get('execution_blocker')
                                or preview.get('runtime_compiler')=='scoped_execution_v1'):return None
    if preview['pending_input']:
        return {'kind':'ask_user','reason':'필수 상담 정보 확인','intent':intent,'pending_input':[{'question':q['question'],'fields':q['fields'],'target':q['target'],'scenario_id':q['scenario_id']} for q in preview['pending_input']]}
    if tid=='general':return {'kind':'compose','reason':'일반 개념 설명','intent':{'purpose':preview['template_title'],'operation':'explain'}}
    if preview['status']!='ready' or not preview['execution_plan']['tasks'] or (not structural_only and not preview['execution_allowed']):return None
    decision={'kind':'submit_plan','reason':'검증된 템플릿 실행 계획','intent':intent,'execution_plan':deepcopy(preview['execution_plan'])}
    if preview['scenario_state']:decision['scenario_state']=deepcopy(preview['scenario_state'])
    return decision


def validate_against_repo(preview):
    """Run actual main-branch validators in the user's checkout, no DB or LLM."""
    from agent.supervisor.engine.contracts import validate_decision,validate_questions,validate_intent_scenarios,normalize_plan,execution_waves
    from agent.supervisor.services.scenarios import prepare_scenarios
    from agent.supervisor.planning.candidate_budget import apply_candidate_limits
    from agent.candidates.fanout import prepare_draft
    d=decision_from_preview(preview,structural_only=True)
    if d is None:return {'status':'not_applicable','reason':'conditional, adaptive or approval/history service required'}
    validate_decision(d)
    if d['kind']=='ask_user':
        from agent.consultation.context import field_info
        qs=validate_questions(d['pending_input'])
        unsupported=[f for q in qs for f in q['fields'] if field_info(f)[1]=='unsupported']
        return {'status':'passed','kind':'ask_user','questions':qs,'unsupported_existing_form_fields':unsupported}
    if d['kind']=='compose':return {'status':'passed','kind':'compose','note':'decision shape only; runtime verification remains necessary'}
    scenario=prepare_scenarios(d['scenario_state'])['scenario_state'] if d.get('scenario_state') else None
    intent={'profile_update_status':'not_needed',**d['intent']}
    validate_intent_scenarios(intent,scenario)
    draft=prepare_draft(d['execution_plan'],intent,scenario)
    plan=apply_candidate_limits(normalize_plan(draft,None,bool(scenario)),scenario)
    return {'status':'passed','kind':'submit_plan','execution_plan':plan,'scenario_state':scenario,'waves':execution_waves(plan,scenario),'note':'structural validation only; not an end-to-end execution test'}

