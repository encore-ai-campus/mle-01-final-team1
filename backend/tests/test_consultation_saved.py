"""Isolated regression tests; no real database, network, LLM or credentials.
The actual app's existing session owner check and PostgreSQL service are reused.
"""
from contextlib import contextmanager
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
from types import SimpleNamespace, ModuleType
from uuid import uuid4
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def mod(monkeypatch):
    auth = ModuleType('api.auth')
    auth.get_current_user = lambda: {'user_id': str(uuid4())}
    session_module = ModuleType('api.consultation_sessions')
    class SessionError(RuntimeError): pass
    session_module.SessionError = SessionError
    session_module.sessions = SimpleNamespace()
    monkeypatch.setitem(sys.modules, 'api.auth', auth)
    monkeypatch.setitem(sys.modules, 'api.consultation_sessions', session_module)
    path = Path(__file__).resolve().parents[1] / 'api' / 'consultation_saved.py'
    spec = spec_from_file_location('_finpath_saved_test_module', path)
    module = module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def fixture():
    cards=[]; calculations=[]; metrics=[]
    for i,scenario in [(1,'scenario_1'),(2,'scenario_2')]:
        ref={'source_task_id':f'task{i}','source_run_id':f'run{i}','candidate_id':f'product:p{i}'}
        key='/'.join(ref.values())
        cards.append({'ref':ref,'name':f'예금 {i}','institution_name':'테스트 은행','agent':'product','category':'deposit','scenario_id':scenario,'as_of':'2026-11-17','availability':'active'})
        calculations.append({'calculation_id':f'calc{i}','scenario_id':scenario,'candidate_refs':[key],'tool':'calculate_deposit_maturity','inputs':{'principal_krw':7000000,'term_months':12,'annual_rate_pct':4.2,'private':'must not leak'},'value_kind':'assumed','as_of':'2026-11-17','feasible':True})
        metrics.append({'dashboard_calculation_id':f'calc{i}','scenario_id':scenario,'metric_id':f'm{i}','name':'net_maturity_krw','value':7248724+i,'unit':'KRW','value_kind':'assumed','amount_basis':'net'})
    return {'advice_id':'advice_1','candidate_cards':cards,'dashboard':{'calculations':calculations,'metrics':metrics}}


def test_candidate_scope_and_separate_plans(mod):
    actions=mod.build_actions(fixture())
    assert len(actions)==2
    assert [p['calculation_id'] for p in actions[0]['plans']]==['calc1']
    assert [p['calculation_id'] for p in actions[1]['plans']]==['calc2']
    assert 'private' not in actions[0]['plans'][0]['inputs']
    with pytest.raises(ValueError): mod.make_saved_payload(actions[0],'planned','calc2')


def test_mixed_scenario_multi_candidate_and_infeasible_never_save_as_plan(mod):
    response=fixture()
    calc=response['dashboard']['calculations'][0]
    calc['candidate_refs'].append('task2/run2/product:p2')
    assert not mod.build_actions(response)[0]['plans']
    calc['candidate_refs'].pop();calc['scenario_id']='scenario_2'
    assert not mod.build_actions(response)[0]['plans']
    calc['scenario_id']='scenario_1';calc['feasible']=False
    assert not mod.build_actions(response)[0]['plans']


def test_missing_and_ambiguous_calculations_do_not_become_plans(mod):
    response=fixture(); response['dashboard']['calculations'].append(dict(response['dashboard']['calculations'][0]))
    assert not mod.build_actions(response)[0]['plans']
    response=fixture(); response['dashboard']['metrics'][0]['value']=None
    assert not mod.build_actions(response)[0]['plans']


def test_saved_plan_and_interest_are_distinct_not_actual_assets(mod):
    item=mod.build_actions(fixture())[0]
    interest=mod.make_saved_payload(item,'interested')
    plan=mod.make_saved_payload(item,'planned','calc1')
    assert interest['memory_type']=='user_preference'
    assert plan['memory_type']=='user_decision'
    assert interest['source_ref']!=plan['source_ref']
    assert 'plan' not in interest['metadata']
    assert plan['metadata']['plan']['metrics'][0]['value']==7248725
    assert '실제 가입·보유·수혜' in plan['content']
    assert '이전 상담 가정' in plan['content']
    assert mod.make_saved_payload(item,'planned','calc1')['source_ref']==plan['source_ref']
    with pytest.raises(ValueError): mod.make_saved_payload(item,'interested','calc1')


def test_action_cache_is_sealed_and_expires(mod,monkeypatch):
    clock=[10.0];monkeypatch.setattr(mod,'monotonic',lambda:clock[0])
    response=fixture();session=SimpleNamespace()
    mod.publish_actions(session,response)
    public=response['saved_item_actions'][0]
    assert set(public)=={'save_ref','candidate_key','plan_options'}
    response['candidate_cards'][0]['name']='tampered'
    assert mod._cache(session)[public['save_ref']]['item']['candidate']['name']=='예금 1'
    clock[0]+=mod.TTL
    assert mod._cache(session)=={}


def test_owner_and_client_supplied_fields(mod,monkeypatch):
    uid=str(uuid4());other=str(uuid4());sid='consultation_'+'1'*32
    session=SimpleNamespace();response=fixture();mod.publish_actions(session,response)
    ref=response['saved_item_actions'][0]['save_ref'];writes=[]
    @contextmanager
    def checkout(owner,consultation_id):
        if owner!=uid or consultation_id!=sid:raise mod.SessionError('unavailable')
        yield session
    mod.sessions.checkout=checkout
    def store(owner,record):
        writes.append((str(owner),record))
        return {'id':'saved-test','status':record['metadata']['status']}
    monkeypatch.setattr(mod,'store_saved',store)
    app=FastAPI();app.include_router(mod.router,prefix='/api/chat')
    app.dependency_overrides[mod.get_current_user]=lambda:{'user_id':uid}
    client=TestClient(app);body={'consultation_id':sid,'save_ref':ref,'kind':'planned','calculation_id':'calc1'}
    assert client.post('/api/chat/saved-items',json={**body,'value':1}).status_code==422
    assert client.post('/api/chat/saved-items',json={**body,'calculation_id':'calc2'}).status_code==409
    app.dependency_overrides[mod.get_current_user]=lambda:{'user_id':other}
    assert client.post('/api/chat/saved-items',json=body).status_code==409
    assert not writes
    app.dependency_overrides[mod.get_current_user]=lambda:{'user_id':uid}
    result=client.post('/api/chat/saved-items',json=body)
    assert result.status_code==200, result.text
    assert writes[0][0]==uid
    assert writes[0][1]['metadata']['plan']['metrics'][0]['value']==7248725


def test_list_and_remove_are_bound_to_authenticated_user(mod,monkeypatch):
    uid=str(uuid4());other=str(uuid4());calls=[]
    monkeypatch.setattr(mod,'list_saved',lambda owner:calls.append(('list',str(owner))) or [])
    monkeypatch.setattr(mod,'remove_saved',lambda owner,mid:calls.append(('delete',str(owner),str(mid))))
    app=FastAPI();app.include_router(mod.router,prefix='/api/chat')
    app.dependency_overrides[mod.get_current_user]=lambda:{'user_id':uid}
    client=TestClient(app)
    assert client.get('/api/chat/saved-items').json()=={'items':[]}
    assert client.post('/api/chat/saved-items/remove',json={'id':other}).status_code==200
    assert calls==[('list',uid),('delete',uid,other)]


def test_explicit_card_calculation_links_are_authoritative(mod):
    response=fixture()
    response['candidate_cards'][0]['dashboard_calculation_ids']=[]
    assert not mod.build_actions(response)[0]['plans']
    response['candidate_cards'][0]['dashboard_calculation_ids']=['calc2']
    assert not mod.build_actions(response)[0]['plans']
    response['candidate_cards'][0]['dashboard_calculation_ids']=['calc1']
    assert len(mod.build_actions(response)[0]['plans'])==1


@pytest.fixture
def rebased_chat(mod,monkeypatch):
    """Exercise the real overlay chat API with stand-ins for external graph/DB services."""
    from copy import deepcopy
    def stub(name,**attrs):
        module=ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules,name,module)
    sid='consultation_'+'a'*32
    owner_id=str(uuid4())
    session=SimpleNamespace(consultation_id=sid,continuation=None,partial_answers={},load_advice=lambda *a:None)
    events=[]
    context={'state':{},'partial':{},'result':None,'fail_publish':False}
    @contextmanager
    def checkout(owner,consultation_id):
        assert owner==owner_id
        assert consultation_id in (sid,None)
        yield session
    mod.sessions.checkout=checkout
    def prepare(s,question,**kwargs):
        events.append(('prepare',kwargs['clarification_reply']))
        return deepcopy(context['state']),deepcopy(context['partial'])
    def commit(s,question,result,response,**kwargs):
        events.append(('commit',kwargs['clarification_reply']))
    def invoke(state,*,ports,budget,evaluation_sink):
        events.append(('invoke',))
        result=deepcopy(context['result'])
        evaluation_sink(state,result,{})
        return result
    def finish(s,captured,state,result,envelope):
        events.append(('finish',len(captured),envelope['status'],len(envelope['response'].get('saved_item_actions',[]))))
    def publish(s,response):
        events.append(('publish',))
        if context['fail_publish']:raise RuntimeError('test failure')
        mod.publish_actions(s,response)
    def collect(*args):
        events.append(('collect',));return [{'change_id':'suggestion_'+'b'*32}]
    def resolve(s,user,ref,action):
        events.append(('resolve',action))
        return {'change_id':ref,'status':'approved' if action=='approve' else 'rejected'}
    # Keep shared consultation modules real; isolate only external calls.
    from importlib import import_module
    for module_name in (
        'agent.candidates.partial_fund',
        'agent.consultation.clarification',
        'agent.consultation.context',
        'agent.graph.execution_policy',
        'agent.supervisor.runtime',
    ):
        import_module(module_name)
    stub('api.consultation_followup_final',prepare_turn=prepare,commit_turn=commit)
    stub('agent.dev_evaluation.api_boundary_final',finish_turn=finish,approval_event=lambda s,ref,event,status:events.append((event,status)))
    stub('agent.graph.runtime',invoke_consultation=invoke)
    stub('agent.supervisor.tools.integration',bind_authenticated_ports=lambda **kw:object())
    stub('api.consultation_saved',router=mod.router,publish_actions=publish)
    stub('api.contract_suggestions',collect_suggestions=collect,resolve_optional=resolve)
    # Profile confirmation intake is a separate API boundary (covered by test_consultation_intake).
    stub('api.consultation_intake',prepare_consultation_confirmation=lambda *a,**k:None,save_confirmed_profile_fields=lambda *a,**k:None)
    stub('api.input_confirmation',build_input_confirmation=lambda *a,**k:None)
    path=Path(__file__).resolve().parents[1]/'api'/'chat.py'
    spec=spec_from_file_location('_finpath_rebased_chat_test',path)
    chat=module_from_spec(spec);monkeypatch.setitem(sys.modules,spec.name,chat);spec.loader.exec_module(chat)
    named = chat.field_info
    monkeypatch.setattr(chat, 'field_info', lambda field: (
        ('확인할 원금', 'money') if field == 'principal_krw' else named(field)))
    app=FastAPI();app.include_router(chat.router)
    app.dependency_overrides[chat.get_current_user]=lambda:{'user_id':owner_id}
    return SimpleNamespace(client=TestClient(app),context=context,events=events,sid=sid,session=session)


def test_rebased_partial_response_keeps_questions_actions_and_api_audit(rebased_chat):
    f=rebased_chat
    response={**fixture(),'answer':'검증된 일부 결과'}
    q={'id':'q1','status':'pending','question':'원금은 얼마인가요?','fields':['principal_krw'],'target':'fund','scenario_id':'scenario_1'}
    f.context['result']={'workflow_report':{'status':'partial','partial_followup':'available','response':response},'final_advice':{'validation':'passed'},'pending_input':[q]}
    data=f.client.post('/api/chat',json={'message':'상품 비교'}).json()
    assert data['status']=='partial'
    assert data['pending_input'][0]['field_specs'][0]['label']=='확인할 원금'
    assert data['response']['questions']==data['pending_input']
    assert len(data['response']['saved_item_actions'])==2
    assert len(data['profile_registration_suggestions'])==1
    assert f.events==[('prepare',False),('invoke',),('commit',False),('collect',),('publish',),('finish',1,'partial',2)]


def test_rebased_optional_publish_failure_preserves_advice_and_log(rebased_chat):
    f=rebased_chat
    f.context['result']={'workflow_report':{'status':'completed','response':{**fixture(),'answer':'검증된 답변'}},'final_advice':{'validation':'passed'}}
    f.context['fail_publish']=True
    data=f.client.post('/api/chat',json={'message':'상품 비교'}).json()
    assert data['status']=='completed' and data['response']['answer']=='검증된 답변'
    assert data['response']['saved_item_actions']==[]
    assert f.events[-1]==('finish',1,'completed',0)


def test_rebased_failed_validation_no_action_and_contract_approval_still_audited(rebased_chat):
    f=rebased_chat
    f.context['result']={'workflow_report':{'status':'completed','response':{**fixture(),'answer':'미검증 답변'}},'final_advice':{'validation':'failed'}}
    data=f.client.post('/api/chat',json={'message':'상품 비교'}).json()
    assert data['status']=='failed' and not data['response'].get('saved_item_actions')
    assert ('publish',) not in f.events
    assert f.events[-1]==('finish',1,'failed',0)
    receipt=f.client.post('/api/chat/approval',json={'consultation_id':f.sid,'change_id':'suggestion_'+'b'*32,'action':'approve'})
    assert receipt.status_code==200 and receipt.json()['status']=='approved'
    assert f.events[-2:]==[('resolve','approve'),('contract_approval','approved')]
