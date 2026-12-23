"""Candidate delivery: pure contract and actual main resolver/renderer regression tests."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from agent.candidates.delivery import candidate_delivery_summary, display_reviewed_candidate


def _task(tid='p', sid=None, run='r1'):
    return {'task_id':tid, 'agent':'product', 'scenario_id':sid, 'run_id':run, 'status':'completed'}


def _result(task, *, mode='recommendations', outcome='found', count=2):
    return {**{k:task[k] for k in ('task_id','run_id','scenario_id')}, 'plan_revision':1,
            'status':'completed', 'data':{'mode':mode,'search_meta':{'outcome':outcome},
                                         'candidates':[{'candidate_id':f'c{i}'} for i in range(count)]}}


def _card(task, cid='c0'):
    return {'ref':{'source_task_id':task['task_id'],'source_run_id':task['run_id'],'candidate_id':cid},
            'scenario_id':task['scenario_id']}


def _state(task, **kwargs):
    return {'execution_plan':{'revision':1,'tasks':[task]}, 'agent_results':{task['task_id']:_result(task, **kwargs)},
            'review_results':{task['task_id']:{'target_run_id':task['run_id'],'acceptance':{'status':'passed','issues':[]}}}}


def test_diagnostic_disambiguates_selected_verified_displayed():
    t=_task(); s=_state(t)
    response={'candidate_cards':[_card(t)],'dashboard':{'candidate_catalog':[_card(t),_card(t,'c1')]}}
    before=deepcopy((s,response))
    row=candidate_delivery_summary(s,response,'partial')[0]
    assert (row['search_selected_count'],row['verified_catalog_count'],row['displayed_card_count'])==(2,2,1)
    assert row['acceptance_status']=='passed' and row['search_outcome']=='found'
    assert (s,response)==before


def test_failed_answer_does_not_claim_verified_catalog_count():
    t=_task(); row=candidate_delivery_summary(_state(t),{},'failed')[0]
    assert row['search_selected_count']==2 and row['verified_catalog_count'] is None and row['displayed_card_count']==0


def test_missing_current_result_is_not_no_match():
    t=_task(); s=_state(t); s['agent_results']['p']['plan_revision']=2
    row=candidate_delivery_summary(s,{'dashboard':{'candidate_catalog':[]}},'partial')[0]
    assert row['search_selected_count'] is None and row['search_outcome'] is None and row['acceptance_status'] is None


def test_current_no_match_is_distinct_from_filtering():
    t=_task(); row=candidate_delivery_summary(_state(t,outcome='no_match',count=0),{'dashboard':{'candidate_catalog':[]}},'partial')[0]
    assert row['search_selected_count']==row['verified_catalog_count']==row['displayed_card_count']==0
    assert row['search_outcome']=='no_match'


def test_other_run_and_other_scenario_not_counted():
    t=_task(sid='one'); wrong_run=_task(sid='one',run='old'); wrong_sid=_task(sid='two')
    rows=[_card(t),_card(wrong_run),_card(wrong_sid)]
    row=candidate_delivery_summary(_state(t),{'candidate_cards':rows,'dashboard':{'candidate_catalog':rows}},'completed')[0]
    assert row['verified_catalog_count']==row['displayed_card_count']==1


@pytest.mark.parametrize('mode,expected',[('recommendations',True),('mixed',True),('facts',False)])
def test_unmentioned_candidate_only_for_reviewed_recommendation_search(mode,expected):
    t=_task(); ref=_card(t)['ref']; resolved=SimpleNamespace(accepted={'p':_result(t,mode=mode)})
    item={'kind':'C','payload':ref}
    assert display_reviewed_candidate(item,resolved,[],set())==(expected,False,False)


def test_original_selection_and_independent_retention_unchanged():
    t=_task(); ref=_card(t)['ref']; resolved=SimpleNamespace(accepted={'p':_result(t)})
    item={'kind':'C','payload':ref}
    assert display_reviewed_candidate(item,resolved,[ref],set())==(True,True,True)
    assert display_reviewed_candidate(item,resolved,[],{'p'})==(True,False,True)
    assert display_reviewed_candidate({'kind':'F'},resolved,[],set())==(False,False,False)
    resolved.accepted['p']['run_id']='old'
    assert display_reviewed_candidate(item,resolved,[],set())==(False,False,False)


def _real_render(*, invalid=None):
    # Uses the repository's actual resolver, composer, Output Guard and renderer.
    # No live searcher, LLM, DB or fake validation flag is required.
    from agent.node_agents.final_advice_agent.testing.fixtures import task, product, fund, state, ReplayModel
    from agent.node_agents.final_advice_agent.agent import prepare_advice, run_final_advice
    from agent.nodes.output_guard import validate_advice
    from agent.nodes.renderer import render_response
    p=task('product','product'); f=task('fund','fund')
    s=state('적금 추천과 별도의 자산 전망을 알려줘.',[p,f],[product(p,count=1),fund(f)])
    if invalid=='ineligible':s['agent_results']['product']['data']['candidates'][0]['eligibility']['status']='ineligible'
    elif invalid=='expired':s['agent_results']['product']['data']['candidates'][0]['availability']='expired'
    elif invalid=='unreviewed':s['review_results']['product']['acceptance']['status']='revise'
    elif invalid=='stale':s['agent_results']['product']['plan_revision']=2
    elif invalid=='evidence':s['agent_results']['product']['data']['candidates'][0]['evidence_refs']=['not-in-output']
    resolved,cmp,_=prepare_advice(s)
    assert cmp is None
    metric=next(k for k,v in resolved.items.items() if v['kind']=='M' and v['payload']['source_task_id']=='fund')
    draft={'summary':'확인된 범위에서 안내합니다.','sections':[{'title':'자산 전망','body':f'[[{metric}]]','refs':[metric]}],'warnings':[]}
    output=run_final_advice(s,model=ReplayModel(draft));s['final_advice']=output['final_advice']
    verified,issues=validate_advice(s,draft)
    assert verified is not None, (issues,output.get('diagnostics'))
    s['final_advice']=verified
    before=deepcopy(s)
    response=render_response(s)
    assert s==before
    return response


def test_real_omitted_candidate_is_restored_in_final_advice():
    response=_real_render()
    assert len(response['candidate_cards'])==len(response['dashboard']['candidate_catalog'])==1
    card=response['candidate_cards'][0]
    assert card['ref']==response['dashboard']['candidate_catalog'][0]['ref']
    assert card['selected_for_answer'] is True
    assert any(
        section['title'].startswith('조회 후보 목록')
        and card['name'] in section['body']
        and card['ref'] in section.get('candidate_refs', [])
        for section in response['sections']
    )
    assert card['eligibility']['status']=='needs_check'
    assert 'condition_assessment' in card
    assert response['dashboard']['calculations']


@pytest.mark.parametrize('invalid',['ineligible','expired','unreviewed','stale','evidence'])
def test_real_invalid_candidates_never_promoted(invalid):
    response=_real_render(invalid=invalid)
    assert response['candidate_cards']==response['dashboard']['candidate_catalog']==[]


def test_existing_sse_transports_complete_candidate_payload_once():
    import asyncio
    import json
    from api.consultation_stream import stream_chat
    t=_task()
    card={**_card(t),'name':'검증 후보','selected_for_answer':False,'key_attributes':{'rate_options':[]},
          'condition_assessment':{'eligibility_status':'needs_check'},'dashboard_calculation_ids':['calc_1']}
    envelope={'status':'partial','response':{'answer':'확인된 결과입니다.','candidate_cards':[card],
        'dashboard':{'candidate_catalog':[card],'calculations':[{'calculation_id':'calc_1'}]}}}
    called=[]
    def chat(body,user,*,observation):
        called.append(body)
        return envelope
    async def collect():
        frames=[x async for x in stream_chat('question',{},chat).body_iterator]
        final=frames[-1]
        if isinstance(final,bytes):final=final.decode()
        assert final.startswith('event: result\n')
        assert json.loads(final.splitlines()[1][6:])==envelope
        assert called==['question']
    asyncio.run(collect())
