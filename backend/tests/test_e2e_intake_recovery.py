"""Exercise the actual request, planning, dispatch and calculation boundaries."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from agent.consultation.scope import extract_registry, update_context
from agent.graph.execution_policy import ExecutionBudget
from agent.profile.scoped_extraction import build_scoped_request
from agent.supervisor.engine.nodes.template_gate import combined_lookup, direct_decision
from agent.supervisor.planning.tasks.lookup_catalog import parse_lookup
from agent.supervisor.supervisor_main import Supervisor
from agent_test.e2e.graph_checks import grade_turn
from api.consultation_sessions import ConsultationSessions
from tests.test_prepared_template_routes import _run_switch, no_model
from tests.test_profile_graph_bridge import bind
from tests.test_scoped_consultation_adapter import converted, field, objective
from tests.test_template_scoped_inputs import choose, profile, run_graph


GOLD = Path(__file__).resolve().parents[1] / 'agent_test/e2e/golden_set'
QUESTIONS = {row['case_id']:row for row in json.loads((GOLD/'questions.json').read_text('utf8'))}


def question(number, index=0):
    return QUESTIONS[f'GRAPH-E2E-{number:02d}']['input']['turns'][index]['message']


def strict_plan(text,tid):
    with ConsultationSessions().checkout('test') as session:
        state,_=session.prepare_turn(text)
    state['consultation_context']=update_context(state,text)
    owner=uuid4()
    ports,agent,*_=bind(state,owner=owner,agent=profile(owner))
    sup=Supervisor(no_model,ports,adaptive=True,semantic_selector=choose((tid,text)),semantic_enabled=True,
                   strict_runtime=True,budget=ExecutionBudget(seconds=60,max_calls=20))
    result=sup.run(state,use_graph=False)
    observed={r['field']:r['value'] for call in agent.calls for r in call[1]}
    return result,observed


@pytest.mark.parametrize(('case','tid','expected'),[
    (10,'deposit_allocation',{'deposit_total_krw':10000000,'emergency_reserve_krw':3000000,'term_months':12}),
    (12,'loan_eligibility',{'jeonse_deposit_krw':150000000,'own_funds_krw':50000000}),
    (13,'maintain_and_add',{'contract_monthly_krw':300000,'additional_monthly_krw':200000,'new_term_months':12}),
    (14,'contract_switch',{'contract_rate_pct':4.2,'contract_elapsed_months':12,'horizon_months':12}),
])
def test_profile_to_strict_plan(case,tid,expected):
    result,observed=strict_plan(question(case),tid)
    assert result.next_node=='plan_validator'
    assert expected.items() <= observed.items()
    assert not result.update.get('pending_input')
    if case==12:
        assert all('100000000원' in t['objective'] for t in result.update['execution_plan']['tasks'])


def test_optional_field_has_definition_and_unused_literal():
    req=converted()
    tid='loan_eligibility'
    text='제가 보탤 금액으로 4천만원이 있어요.'
    req.update(user_text=text,objectives=[objective(tid,text)])
    req['internal_request']['information_requests']=[{**field('own_funds_krw',tid),'requirement':'optional'}]
    request,_=build_scoped_request(req,[])
    slot,=request['slots']
    assert '부담' in slot['meaning'] and slot['expressions']==['4천만원']


@pytest.mark.parametrize(('case','tid','expected'),[
    (10,'deposit_allocation',{'deposit_principal_krw':7000000,'term_months':12}),
    (13,'maintain_and_add',{'monthly_contribution_krw':200000,'term_months':12}),
])
def test_agent_inputs_survive_candidate_fanout(case,tid,expected):
    q=question(case)
    result,calls=run_graph(q,choose((tid,q)))
    assert result['final_advice']['validation']=='passed'
    assert any(c.get('candidate_scope') for c in calls)
    if case == 13:
        # The kept contract's own principal task sees only that contract, never the new budget.
        existing = [c for c in calls if c['task_id'] == 'intake__template_existing']
        assert len(existing) == 1 and '20만원' not in existing[0]['source_quotes']
        calls = [c for c in calls if c not in existing]
    for call in calls:
        if case == 13:
            assert set(call['source_quotes']) == {'20만원', '12개월'}
            assert '30만원' not in call['user_query'] and '24개월' not in call['user_query']
        assert {k:call['consultation_inputs'][k]['value'] for k in expected}==expected


def test_exit_rate_reinvested_without_double_counting():
    seen={}
    result=_run_switch(question(14),seen=seen)
    assert seen['deposit']['deposit_principal_krw']['value']==3644850
    answer=result['workflow_report']['response']['answer']
    assert '가정한 중도해지 이율 2.3%' in answer
    assert '예상 해지환급금 3,644,850원' in answer
    calculations={c['alias']:c['data'] for out in result['agent_results'].values()
                  for c in out['data'].get('calculations',[]) if c['status']=='completed'}
    assert calculations['keep_assumed_maturity']['gross_maturity_krw']==7515000
    assert calculations['keep_break_even']['refund_krw']==3644850
    assert calculations['switch_refund']['estimated_refund_krw']==3644850
    assert calculations['switch_redeposit']['principal_krw']==3644850
    assert calculations['switch_strategy_assets']['principal_krw']==7200000
    assert calculations['switch_strategy_assets']['projected_total_assets_krw']==7422446


def test_ambiguous_exit_rate_not_applied():
    text=question(14).replace('2.3%', '2.3% 또는 3%')
    assert 'comparison:assumed_early_termination_rate_pct' not in extract_registry(text,'t')['facts']
    result,_=strict_plan(text,'contract_switch')
    assert '중도해지 이율' in result.update['pending_input'][0]['question']


def test_two_public_lookups_have_no_dependency():
    d,ids=combined_lookup(question(8),{'phase':'planning'})
    assert ids==['product_facts_lookup','policy_facts_lookup']
    a,b=d['execution_plan']['tasks']
    assert a['task_id']!=b['task_id'] and not a['depends_on'] and not b['depends_on']
    assert 'rate_options' in a['search_spec']['fact_fields']
    assert 'application_method' in b['search_spec']['fact_fields']
    assert combined_lookup(question(8).replace('신청방법','내 자격'),{'phase':'planning'}) is None


def test_policy_identity_is_not_a_first_match():
    from agent.consultation.policy_identity import policy_label
    ids=parse_lookup(question(4))[1]['lookup_policy_ids']['value']
    assert len(ids)==3
    labels={policy_label(pid,'국민취업지원제도') for pid in ids}
    assert len(labels)==3 and any('제주' in label for label in labels)
    scoped=parse_lookup('고용노동부 '+question(4))[1]['lookup_policy_ids']['value']
    assert len(scoped)==2 and set(scoped)<set(ids)


def test_notice_with_keyword_is_not_a_delivered_fact():
    turn={'state':{'workflow_report':{'response':{'answer':'신청 기간을 확인해 주세요.'}}}}
    rule={'statuses':['partial'],'answer_fact_groups':[['application_period']]}
    checks=grade_turn(turn,rule)
    assert any(c['name']=='answer_fact_group_1' and c['status']=='fail' for c in checks)


def test_session_reuses_only_verified_same_consultation_amount():
    sessions=ConsultationSessions()
    with sessions.checkout('one') as session:
        first,_=session.prepare_turn(question(15))
        first.update(phase='completed',final_advice={'validation':'passed','advice_id':'a'},
                     execution_plan={'tasks':[{'task_id':'calculation','agent':'fund'}]},
                     workflow_report={'status':'completed','template_gate':{'continuity_template_ids':['savings_principal']}})
        session.commit(question(15),first,{'answer':'원금 계산 결과'})
        new,_=session.prepare_turn(question(15,1))
        decision=direct_decision('savings_principal',question(15,1),new)
        assert decision['kind']=='submit_plan'
        facts=new['consultation_context']['facts']
        assert facts['monthly_contribution_krw']['source_turn_id']==first['turn_id']
        assert facts['term_months']['value']==24
    with sessions.checkout('two') as other:
        new,_=other.prepare_turn(question(15,1))
        assert direct_decision('savings_principal',question(15,1),new)['kind']=='ask_user'


@pytest.mark.parametrize('text', ['친구의 현금 700만원', '현금 700만원 정도', '현금 700만원이라고 가정해줘'])
def test_unconfirmed_funds_never_seed_the_plan(text):
    from agent.consultation.context import extract_inputs
    from agent.supervisor.context.intake import extract
    assert 'deposit_total_krw' not in extract_inputs(text, 't')
    assert 'deposit_total_krw' not in extract(text, 'deposit_allocation')


def test_readability_is_logged_separately_from_factual_accuracy():
    from agent_test.e2e.graph_checks import readability_issues
    answer = '다만 월 납입액 질문에서 제시한 매달 45만원, 청년주택드림청약통장 청년주택드림청약통장'
    turn = {'state': {'workflow_report': {'response': {'answer': answer}}}}
    assert readability_issues(turn) == ['opening_contrast', 'repeated_monthly_label', 'repeated_phrase']
