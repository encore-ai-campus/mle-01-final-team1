"""Pure scope and DAG augmentation regressions; no LLM, database or network."""
from copy import deepcopy
import unittest

from agent.consultation_scope import (
    extract_registry, update_context, project_inputs, roadmap_ready,
    add_independent_work, add_candidate_fallbacks, deterministic_calls,
    projected_quotes, completed_independent, covered_goal_requirement,
    covered_blocker, ROADMAP_MARKER, KEEP_MARKER, CANDIDATE_MARKER,
)

GOALS = '월 실수령은 270만원이고 매달 최대 100만원 저축할 수 있습니다. 지금 모아둔 돈은 없어요. 여행 1년 뒤 300만원, 독립 2년 뒤 2,000만원을 모으고 싶어요.'
HOLDING = '푸른 정기적금에 가입해서 월 30만원씩 납입 중입니다. 2년짜리 적금이고 1년 동안 납입했습니다. 연 4.2%입니다. 앞으로 1년 뒤 유지할지 갈아탈지 비교해 주세요.'


def task(tid, agent='fund', sid=None, deps=(), **kw):
    return dict(task_id=tid, agent=agent, scenario_id=sid, depends_on=list(deps),
                status='pending', run_id=None, objective='예상 만기 전망', **kw)


def state(text, mode='roadmap', **kw):
    return dict(intent={'analysis_mode': mode}, consultation_context={'scoped_registry':extract_registry(text, 'turn_a')}, **kw)


def plan(*tasks):return {'revision':1,'tasks':list(tasks)}


def validate(p,sc):
    """A minimal fixture validator; the production graph still calls its own validator."""
    if len(p['tasks'])>12:raise ValueError('cap')
    ids={t['task_id'] for t in p['tasks']}
    if len(ids)!=len(p['tasks']) or any(set(t['depends_on'])-ids for t in p['tasks']):raise ValueError('invalid dag')


def complete(t):
    t.update(status='completed',run_id='run_'+t['task_id'])
    return {k:t[k] for k in ('task_id','run_id','scenario_id','status')} | {'plan_revision':1,'data':{'metrics':[],'calculations':[{'status':'completed','tool':'allocate_goal_schedule' if t['objective'].startswith(ROADMAP_MARKER) else 'calculate_savings_maturity','data':{'test':1},'evidence_ref':'calc:test'}]},'evidence_refs':['calc:test']}


class ScopeTests(unittest.TestCase):
    def test_named_goal_deadlines(self):
        r=extract_registry(GOALS,'turn_a');self.assertTrue(roadmap_ready(r))
        self.assertEqual([(g['label'],r['facts'][g['amount_ref']]['value'],r['facts'][g['term_ref']]['value']) for g in r['goals']], [('여행',3000000,12),('독립',20000000,24)])
        self.assertEqual(r['facts']['roadmap:monthly_budget_krw']['value'],1000000)

    def test_equal_deadlines_separate_entities(self):
        r=extract_registry(GOALS.replace('독립 2년','독립 1년'),'t')
        self.assertEqual(len({g['goal_ref'] for g in r['goals']}),2)

    def test_ambiguous_or_hypothetical(self):
        self.assertFalse(extract_registry('만약 '+HOLDING,'t'))
        self.assertFalse(extract_registry(GOALS+' 정정합니다.','t'))
        self.assertFalse(roadmap_ready(extract_registry(GOALS.replace('지금 모아둔 돈은 없어요.',''),'t')))

    def test_old_new_amount_distinction(self):
        s=state(HOLDING+' 추가로 월 20만원 저축 가능합니다.')
        r=s['consultation_context']['scoped_registry'];h=r['reported_holding']
        self.assertEqual(r['facts'][h['fields']['monthly_contribution_krw']]['value'],300000)
        self.assertEqual(r['facts'][h['fields']['contract_term_months']]['value'],24)
        self.assertEqual(r['facts'][h['fields']['elapsed_months']]['value'],12)
        self.assertEqual(r['facts'][h['fields']['remaining_months']]['value'],12)
        self.assertEqual(r['facts']['comparison:horizon_months']['value'],12)
        self.assertFalse(h['persist'])
        x=project_inputs(s,task('cand',candidate_source_task_id='search'),{'term_months':{'value':24},'monthly_contribution_krw':{'value':300000}})
        self.assertNotIn('term_months',x);self.assertEqual(x['monthly_contribution_krw']['value'],200000)

    def test_new_savings_explicit(self):
        r=extract_registry(HOLDING+' 새 적금에도 월 20만원씩 납입합니다.','t')
        self.assertEqual(r['facts']['new_savings:monthly_contribution_krw']['value'],200000)
        self.assertIsNotNone(r['reported_holding'])

    def test_new_candidate_quote_isolated(self):
        s=state(HOLDING+' 추가로 월 20만원 저축 가능합니다.')
        t=task('cand',candidate_source_task_id='search');t['candidate_scope']={'candidate_id':'x'}
        req={**t,'consultation_inputs':project_inputs(s,t,{})}
        self.assertEqual(projected_quotes(req),['20만원'])
        t['scenario_id']='other'
        self.assertNotIn('monthly_contribution_krw',project_inputs(s,t,{}))

    def test_switch_same_budget_explicit_only(self):
        r=extract_registry(HOLDING+' 월 납입액은 그대로 유지할게요.','t')
        self.assertEqual(r['facts']['switch_savings:monthly_contribution_krw']['value'],300000)
        s=state(HOLDING+' 월 납입액은 그대로 유지할게요.','strategy_compare',scenario_state={'scenarios':[{'id':'switch','label':'갈아타기','assumptions':{}}]})
        t=task('cand',sid='switch',candidate_source_task_id='search')
        self.assertEqual(project_inputs(s,t,{})['monthly_contribution_krw']['value'],300000)
        s['scenario_state']['scenarios'][0]['overrides']={'anything':1}
        self.assertNotIn('monthly_contribution_krw',project_inputs(s,t,{}))
        self.assertNotIn('switch_savings:monthly_contribution_krw',extract_registry(HOLDING,'t')['facts'])

    def test_keep_constraint_is_not_correction(self):
        r=extract_registry(HOLDING+' 해지하지 않을게요. 추가로 월 20만원 저축 가능합니다.','t')
        self.assertIsNotNone(r.get('reported_holding'))
        self.assertEqual(r['facts']['new_savings:monthly_contribution_krw']['value'],200000)

    def test_roadmap_independent_and_idempotent(self):
        s=state(GOALS);original=plan(task('search','product'),task('fund',deps=['search']))
        new,ids=add_independent_work(original,s,None,validate)
        self.assertEqual(len(ids),1);self.assertEqual(new['tasks'][0]['depends_on'],[])
        self.assertEqual(new['tasks'][1:],original['tasks'])
        self.assertEqual(add_independent_work(new,s,None,validate)[1],[])
        p=new['tasks'][0];req={**p,'consultation_inputs':project_inputs(s,p,{})}
        calls=deterministic_calls(req);self.assertEqual(calls[0]['name'],'allocate_goal_schedule')
        self.assertEqual(len(calls[0]['arguments']['goals']),2)
        self.assertIn('100만원',projected_quotes(req))

    def test_keep_exact_horizon(self):
        s=state(HOLDING,'strategy_compare');sc={'scenarios':[{'id':'keep','label':'유지','assumptions':{'horizon_months':12}},{'id':'switch','label':'갈아타기','assumptions':{'horizon_months':12}}]}
        p=plan(task('fact','product','keep'),task('fund',sid='keep',deps=['fact']),task('switch_fund',sid='switch'))
        n,ids=add_independent_work(p,s,sc,validate);self.assertEqual(len(ids),1);k=n['tasks'][0]
        self.assertEqual(k['scenario_id'],'keep');self.assertEqual(k['depends_on'],[])
        calls=deterministic_calls({**k,'consultation_inputs':project_inputs(s,k,{})})
        self.assertEqual(calls[1]['arguments']['term_months']['quote'],'2년')
        self.assertEqual(calls[1]['arguments']['contribution_timing'],'beginning')
        sc['scenarios'][0]['assumptions']['horizon_months']=6
        self.assertFalse(add_independent_work(p,s,sc,validate)[1])
        sc['scenarios'][0]['assumptions']['horizon_months']=12;sc['scenarios'][0]['overrides']={'financial_profile':{'monthly_contribution_krw':500000}}
        self.assertFalse(add_independent_work(p,s,sc,validate)[1])

    def test_scope_not_broadcast(self):
        s=state(HOLDING,'strategy_compare')
        self.assertEqual(project_inputs(s,task('ordinary',sid='switch'),{}),{})
        self.assertIsNone(deterministic_calls(task('ordinary',sid='keep')))

    def test_cap_preserved(self):
        p=plan(*(task(str(i)) for i in range(12)))
        n,ids=add_independent_work(p,state(GOALS),None,validate)
        self.assertFalse(ids);self.assertEqual(n,p)

    def test_resume_placeholder(self):
        s={'phase':'waiting_for_user','turn_id':'turn_b','consultation_context':{'original_query':GOALS}}
        ctx=update_context(s,'추가 질문에 대한 답변입니다.')
        self.assertTrue(roadmap_ready(ctx['scoped_registry']))
        self.assertIsNone(ctx['scoped_registry']['facts']['roadmap:monthly_budget_krw']['source_turn_id'])
        s['pending_input']=[{'status':'resolved','answers':{'monthly_budget_krw':200000}}]
        self.assertNotIn('scoped_registry',update_context(s,'추가 질문에 대한 답변입니다.'))

    def test_new_substantive_input_not_stale(self):
        s={'phase':'waiting_for_user','turn_id':'b','consultation_context':{'original_query':GOALS,'scoped_registry':extract_registry(GOALS,'a')}}
        self.assertNotIn('scoped_registry',update_context(s,'목표를 수정할게요.'))

    def _candidate_fixture(self):
        f=task('facts','product','switch',search_spec={'mode':'facts','targets':[{'kind':'product_name','name':'example'}]});f['status']='failed'
        p=task('new','product','switch',search_spec={'mode':'recommendations','product_types':['savings']});out=complete(p);out['data']['candidates']=[{'candidate_id':'x'}]
        w=task('fund',sid='switch',deps=['new','facts'],candidate_source_task_id='new');w['status']='skipped'
        return plan(f,p,w),{'new':out}

    def test_public_facts_failure_fallback(self):
        p,outs=self._candidate_fixture();s=state(HOLDING,'strategy_compare')
        n,ids=add_candidate_fallbacks(p,s,outs,None,validate)
        self.assertEqual(len(ids),1);self.assertEqual(n['tasks'][:-1],p['tasks'])
        self.assertEqual(n['tasks'][-1]['depends_on'],['new'])
        self.assertEqual(n['tasks'][-1]['candidate_source_task_id'],'new')
        self.assertFalse(add_candidate_fallbacks(n,s,outs,None,validate)[1])

    def test_no_fallback_for_private_or_stale(self):
        p,outs=self._candidate_fixture();s=state(HOLDING)
        p['tasks'][0]['search_spec']['targets']=[{'kind':'holding_id','id':'private'}]
        self.assertFalse(add_candidate_fallbacks(p,s,outs,None,validate)[1])
        p,outs=self._candidate_fixture();outs['new']['plan_revision']=0
        self.assertFalse(add_candidate_fallbacks(p,s,outs,None,validate)[1])

    def test_covered_only_by_current_completed(self):
        p,outs=self._candidate_fixture();n,ids=add_candidate_fallbacks(p,state(HOLDING),outs,None,validate)
        t=n['tasks'][-1];outs[t['task_id']]=complete(t)
        s={'execution_plan':n,'agent_results':outs}
        self.assertTrue(covered_blocker(s,'fund'))
        saved=deepcopy(outs[t['task_id']]);outs[t['task_id']]['data']['calculations']=[]
        self.assertFalse(covered_blocker(s,'fund'))
        outs[t['task_id']]=saved
        outs[t['task_id']]['plan_revision']=0
        self.assertFalse(covered_blocker(s,'fund'))

    def test_goal_missing_coverage_only_exact_tool(self):
        s=state(GOALS);old=task('fund');old.update(status='needs_input',run_id='old')
        n,ids=add_independent_work(plan(old),s,None,validate);t=n['tasks'][0]
        s.update(execution_plan=n,agent_results={t['task_id']:complete(t),'fund':{'status':'needs_input','run_id':'old','plan_revision':1,'needed_fields':['term_months'],'data':{'missing_requirements':[{'tool':'allocate_goal_schedule','field':'term_months'}]}}})
        self.assertTrue(covered_goal_requirement(s,'fund'))
        s['agent_results']['fund']['data']['missing_requirements'][0]['tool']='calculate_savings_maturity'
        self.assertFalse(covered_goal_requirement(s,'fund'))

if __name__=='__main__': unittest.main()
