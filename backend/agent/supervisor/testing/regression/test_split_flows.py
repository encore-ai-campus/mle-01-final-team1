"""Independent flow, scenario and command tests. No service/LLM calls."""
import sys
from pathlib import Path
import unittest
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[4]))
from agent.supervisor.planning.engine import PlanningEngine
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS,parse_calculation
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS,parse_lookup
from agent.supervisor.planning.tasks.catalog_view import all_templates
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.tasks.commands import validate
from agent.supervisor.planning.scenarios.registry import scenario_recipe
from agent.supervisor.engine.nodes.calculation_gate import calculation_decision
from agent.supervisor.testing.regression.test_template_planner import Q9


def source(question, *, resume=False, pending=None, latest=None):
    return {'phase':'waiting_for_user' if resume else 'planning','consultation_context':{'original_query':question,'latest_user_message':latest or question},
            'intent':{'purpose':question} if resume else {},'pending_input':pending or []}


class SplitFlowTests(unittest.TestCase):
    def setUp(self):
        def no_io(*_):raise AssertionError('unexpected profile/memory I/O')
        self.engine=PlanningEngine(no_io,no_io)
    def test_every_new_calculation_exact_match_and_fund_only(self):
        for tid,recipe in CALCULATIONS.items():
            with self.subTest(tid=tid):
                self.assertEqual(parse_calculation(recipe.example)[0],tid)
                r,_=self.engine.run(recipe.example)
                self.assertEqual(r['template_id'],tid);self.assertTrue(r['direct_template_match']);self.assertEqual(r['status'],'ready')
                self.assertEqual(r['context_calls'],{'profile':0,'memory':0});self.assertFalse(r['pending_input'])
                self.assertEqual({t['agent'] for t in r['execution_plan']['tasks']},{'fund'})
                self.assertTrue(all(not t['depends_on'] and 'search_spec' not in t for t in r['execution_plan']['tasks']))
                self.assertEqual(set(r['control_flow']['skipped_on_direct_path']),{'profile_read','memory_read','product','policy'})
                d=calculation_decision(tid,recipe.example,source(recipe.example))
                self.assertEqual(d['kind'],'submit_plan');self.assertEqual({t['agent'] for t in d['execution_plan']['tasks']},{'fund'})
    def test_user_example_only_term_then_fund(self):
        q='5만원씩 3%에 적금하면';r,s=self.engine.run(q)
        self.assertEqual(r['template_id'],'simple_calculation');self.assertEqual(r['status'],'waiting_for_user')
        self.assertEqual([x['fields'] for x in r['pending_input']],[['term_months']]);self.assertFalse(r['execution_allowed'])
        r,s=self.engine.run('1년이요',s);self.assertEqual(r['status'],'ready');self.assertEqual(r['facts']['term_months']['value'],12)
        self.assertEqual(r['facts']['calculation_amount_krw']['value'],50000);self.assertEqual(r['facts']['calculation_rate_pct']['value'],3.0)
        self.assertEqual(r['waves'],[['calculation']]);self.assertEqual(r['context_calls'],{'profile':0,'memory':0})
        self.assertEqual(r['node_commands'][0]['fund_command']['tool_hint'],'calculate_savings_maturity')
    def test_direct_gate_uses_validated_resolved_answer_only(self):
        q='5만원씩 3%에 적금하면';d=calculation_decision('simple_calculation',q,source(q))
        self.assertEqual(d['kind'],'ask_user');self.assertEqual(d['pending_input'][0]['fields'],['term_months'])
        row={'id':'ask_01','fields':['term_months'],'target':'supervisor','scenario_id':None,'status':'resolved','answers':{'term_months':12}}
        def validated(field,v):self.assertEqual(field,'term_months');self.assertEqual(v,12);return v
        d=calculation_decision('simple_calculation',q,source(q,resume=True,pending=[row],latest='1년이요'),answer_checker=validated)
        self.assertEqual(d['kind'],'submit_plan');self.assertIn('extra_answers.ask_01.term_months',d['execution_plan']['tasks'][0]['objective'])
        self.assertIsNone(calculation_decision('simple_calculation',q,source(q,resume=True,pending=[row],latest='금리는 4%로 하고 1년'),answer_checker=validated))
        self.assertIsNone(calculation_decision('simple_calculation',q,source(q,resume=True,pending=[row],latest='1년으로 하고 상품 추천해줘'),answer_checker=validated))
        changed=deepcopy(row);changed['fields']=['monthly_contribution_krw'];changed['answers']={'monthly_contribution_krw':100000}
        self.assertIsNone(calculation_decision('simple_calculation',q,source(q,resume=True,pending=[changed]),answer_checker=validated))
    def test_complete_phrase_variants(self):
        for q in ('5만원씩 3%에 적금하면 1년 뒤 얼마야?','매달 5만원씩 1년 동안 연 3% 적금을 들면 얼마야?','1000만원 1년 4% 예금 만기금 알려줘','월 5만원씩 연 3%로 12개월 적금하면 얼마야?'):
            with self.subTest(q=q):
                r,_=self.engine.run(q);self.assertTrue(r['direct_template_match']);self.assertEqual(r['status'],'ready')
                self.assertEqual(r['facts']['term_months']['value'],12)
    def test_no_accidental_direct_route_for_recommendation_or_corrections(self):
        for q in ('월 5만원 1년 3% 적금 추천해줘','내 적금 해지하고 3% 적금에 갈아탈까?','5만원씩 3%에 적금하면 좋을지 추천해줘','5만원씩 3%가 아니라 4%에 적금하면','100만원씩 3% 예금하면','5만원씩 130%에 적금하면'):
            with self.subTest(q=q):self.assertIsNone(parse_calculation(q))
    def test_savings_principal_explicitly_excludes_interest(self):
        questions = (
            '매달 10만 원씩 12개월 동안 저축하면 이자 제외한 납입 원금은 얼마인가요?',
            '10만 원씩 1년간 적금하면 이자를 제외하고 총 납입액을 알려주세요.',
        )
        for question in questions:
            with self.subTest(question=question):
                match = parse_calculation(question)
                self.assertIsNotNone(match)
                template, facts = match
                self.assertEqual(template, 'savings_principal')
                self.assertEqual(facts['monthly_contribution_krw']['value'], 100000)
                self.assertEqual(facts['monthly_contribution_krw']['quote'], '10만 원')
                self.assertEqual(facts['term_months']['value'], 12)
                decision = calculation_decision(template, question, source(question))
                self.assertEqual(decision['kind'], 'submit_plan')
                self.assertIsNone(decision['intent'].get('analysis_mode'))
                self.assertEqual([task['agent'] for task in decision['execution_plan']['tasks']], ['fund'])

    def test_principal_phrase_does_not_override_additional_requests(self):
        for question in (
            '매달 10만 원씩 12개월 저축하면 이자 제외한 원금은 얼마야? 적금도 추천해줘.',
            '매달 10만 원씩 12개월 저축하면 연 3% 이자를 포함한 원금은 얼마야?',
        ):
            with self.subTest(question=question):
                self.assertIsNone(parse_calculation(question))

    def test_fixed_rate_branch_independence(self):
        q=CALCULATIONS['fixed_rate_comparison'].example;r,_=self.engine.run(q)
        self.assertEqual(r['scenario_mode'],'strategy_compare');self.assertEqual(r['waves'],[['rate_a_calculation','rate_b_calculation']])
        branches=r['scenario_state']['scenarios'];self.assertEqual([s['assumptions']['horizon_months'] for s in branches],[24,24])
        self.assertEqual([s['id'] for s in branches],['rate_a','rate_b'])
        tasks=r['execution_plan']['tasks'];self.assertIn('3%',tasks[0]['objective']);self.assertNotIn('4%',tasks[0]['objective']);self.assertIn('4%',tasks[1]['objective']);self.assertNotIn('3%',tasks[1]['objective'])
        self.assertEqual(r['node_commands'][0]['fund_command']['arguments_from']['annual_rate_pct']['quote'],'3%')
        tasks[1]['depends_on']=[tasks[0]['task_id']]
        with self.assertRaises(ValueError):validate(tasks,branches)
    def test_invalid_amounts_are_not_promoted(self):
        for q,tid in [('보유자금 100만원에서 비상금 300만원 빼면 예치금 얼마야?','deposit_allocation_calculation'),('월 실수령액 0원 월 대출상환액 30만원이면 부채 부담률 얼마야?','debt_burden_calculation'),('대출 0원 연 5% 3년 원리금균등 상환하면 월 상환액 얼마야?','loan_payment_calculation')]:
            self.assertEqual(parse_calculation(q)[0],tid)
            self.assertIsNone(calculation_decision(tid,q,source(q)))
            r,_=self.engine.run(q);self.assertFalse(r['execution_allowed'])
    def test_direct_never_overwrites_pending_approval_or_existing_plan(self):
        q=CALCULATIONS['simple_calculation'].example;s=source(q)
        for key,value in [('intent',{'profile_update_status':'waiting'}),('execution_plan',{'tasks':[{'task_id':'old'}]}),('pending_input',[{'id':'old'}]),('scenario_state',{'scenarios':[{'id':'old'}]})]:
            s2={**s,key:value};self.assertIsNone(calculation_decision('simple_calculation',q,s2))
    def test_public_lookup_only_one_agent(self):
        for tid,lookup in LOOKUPS.items():
            with self.subTest(tid=tid):
                r,_=self.engine.run(lookup.example);self.assertEqual(r['template_id'],tid);self.assertTrue(r['direct_template_match']);self.assertEqual(r['status'],'ready');self.assertEqual(r['context_calls'],{'profile':0,'memory':0})
                t=r['execution_plan']['tasks'];self.assertEqual(len(t),1);self.assertEqual(t[0]['agent'],lookup.agent);self.assertEqual(t[0]['search_spec']['mode'],'facts');self.assertNotIn('semantic_query',t[0]['search_spec'])
                self.assertEqual(t[0]['search_spec']['targets'][0]['kind'],lookup.agent+'_name')
        self.assertIsNone(parse_lookup('정책 "청년 지원사업"의 자격조건에 저도 맞는지 알려줘'))
    def test_separate_scenario_registry_and_q9_connection(self):
        r,_=PlanningEngine.from_fixture().run(Q9);recipe=scenario_recipe('contract_switch')
        self.assertEqual([b.id for b in recipe.branches],[s['id'] for s in r['scenario_state']['scenarios']]);self.assertEqual(r['scenario_mode'],'strategy_compare')
        links=[l for l in r['node_connections'] if l['channel']=='verified_upstream_result'];self.assertEqual({l['from'] for l in links},{'early_terms','replacement_deposit','replacement_saving'});self.assertTrue(all(l['to']=='switch_projection' and l['scenario_id']=='switch' for l in links))
    def test_complete_catalog(self):
        rows=all_templates();self.assertEqual(len(rows),len(REGISTRY));self.assertEqual(len(rows),len({r['template_id'] for r in rows}))
        self.assertEqual({r['template_id'] for r in rows},set(REGISTRY));self.assertTrue(all('node_connections' in r and 'scenario_recipe' in r for r in rows))
    def test_contextual_catalog_examples(self):
        rows = {row['template_id']: row for row in all_templates()}
        expected = {
            'product_eligibility': [['eligibility_product']],
            'product_based_calculation': [['calculation_product_1'], ['product_calculation_1']],
            'policy_benefit_projection': [['benefit_policy'], ['benefit_projection']],
            'savings_capacity_planning': [['savings_capacity'], ['capacity_product']],
        }
        for tid, waves in expected.items():
            with self.subTest(tid=tid):
                row = rows[tid]
                self.assertEqual(row['waves'], waves)
                self.assertIsNone(row['execution_blocker'])
                self.assertEqual(row['mode'], 'recipe_guided')

    def test_ambiguous_preview_label(self):
        r,_=self.engine.run('5만원 적금 이자가 얼마인지 알려줘');self.assertEqual(r['template_id'],'simple_calculation');self.assertFalse(r['direct_template_match']);self.assertEqual(r['control_flow']['runtime_mode'],'recipe_guided_only_for_this_input')

if __name__=='__main__':unittest.main(verbosity=2)
