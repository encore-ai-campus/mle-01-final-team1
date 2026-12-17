"""Supervisor authority and conditional inputs; actual registered recipes, no DB/LLM."""
from copy import deepcopy
import unittest

from agent.supervisor.context.requirements import requirements
from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.planning.tasks.command_policy import append_scope, explicit_rate_sort, explicit_term
from agent.supervisor.planning.tasks.info_catalog import verify_info
from agent.supervisor.engine.execution.historical_runtime import historical_targets, history_tasks
from agent.supervisor.testing.regression.test_historical_reference import select
from agent.supervisor.testing.regression.test_scoped_jobs import CASES, build, source, input_for
from agent.supervisor.engine.execution.scoped_runtime import KEY, make_tasks, fund_calls
from agent.supervisor.planning.scoped_execution import source_key, extract_scoped


class AuthorityBoundaryTests(unittest.TestCase):
    def test_unstated_rate_not_pinned(self):
        p = compile_template('public_rate','금리 높은 적금 3개 추천해줘',{})
        spec = p['execution_plan']['tasks'][0]['search_spec']
        self.assertNotIn('sort', spec)
        self.assertEqual(spec['requested_limit'],3)
        self.assertEqual(spec['planning'],'agent')
        for word,field in (('기본금리','base_rate'),('최고금리','max_rate')):
            q = f'{word}가 가장 높은 12개월 적금 2개 알려줘'
            spec = compile_template('public_rate',q,{})['execution_plan']['tasks'][0]['search_spec']
            self.assertEqual(spec['sort'],[{'field':field,'direction':'desc'}])
            self.assertEqual(spec['requested_limit'],2)
            self.assertEqual(spec['filters'],[{'field':'term_months','op':'eq','value':12}])

    def test_not_pin_range_or_exclusion(self):
        for q in ('12개월 이상 적금','6개월~12개월 적금','1년 후 사용할 적금','1년과 2년 적금'):
            self.assertIsNone(explicit_term(q),q)
        self.assertIsNone(explicit_rate_sort('최고금리 높은 적금은 제외'))
        self.assertIsNone(explicit_rate_sort('기본금리 높은 것과 최고금리 높은 것'))

    def test_scope_once_and_preserve_other_constraint(self):
        q='월 50만원 2년 적금 추천'
        obj=append_scope('상품 검색. 사용자 요청: '+q,q,('정책 제외',))
        self.assertEqual(obj.count(q),1)
        self.assertIn('정책 제외',obj)
        self.assertEqual(obj,append_scope(obj,q,('정책 제외',)))

    def test_ground_aspects_and_counts(self):
        raw={'template_id':'product_lookup','targets':[{'domain':'product','name':'테스트 자유적금'}],
             'product_types':[],'aspects':['금리','가입조건'],'requested_limit':0}
        _,slots=verify_info('테스트 자유적금 금리 알려줘',raw)
        self.assertEqual(slots['info_aspects']['value'],['금리'])
        raw={'template_id':'product_search','targets':[],'product_types':['savings'],'aspects':[],'requested_limit':3}
        _,slots=verify_info('적금 13개 보여줘',raw)
        self.assertNotIn('info_requested_limit',slots)

    def test_loan_eligibility_no_mandatory_funding_amount(self):
        rs=requirements('loan_eligibility','전세대출 가입 자격이 궁금해')
        self.assertFalse(any(r.required for r in rs))
        rs=requirements('loan_eligibility','전세 부족액도 계산해줘')
        self.assertEqual({r.field for r in rs if r.required},{'jeonse_deposit_krw','own_funds_krw'})

    def test_history_only_requested_current_fields(self):
        q='지난번 추천한 적금의 금리 알려줘'
        s,_,_=select(q=q,info={'aspects':['금리','중도해지조건']})
        c=s.route.selections[0]
        spec=history_tasks(c,historical_targets(s)[c.scope])[0]['search_spec']
        self.assertEqual(set(spec['fact_fields']),{'product_name','institution_name','rate_options','rate_type'})
        self.assertEqual(spec['targets'],[{'kind':'product_id','id':'product:old1'}])

    def test_goal_debt_verified_middle_share(self):
        tid='goal_debt_allocation';_,vals=CASES[tid]
        q='저축 우선과 상환 우선 및 중간안 저축 70%, 추가상환 30% 비교'
        key=source_key(tid,'balanced_savings_share_pct')
        self.assertEqual(extract_scoped(tid,q)[key]['value'],70)
        tasks,m,missing=make_tasks(tid,q,source(tid,vals))
        self.assertFalse(tasks);self.assertIsNone(m);self.assertIn(key,missing)
        s,tasks=build(tid,q,{**vals,'balanced_savings_share_pct':70.0})
        b=next(t for t in tasks if t['scenario_id']=='balanced')
        p=input_for(s,b);self.assertEqual(p['consultation_inputs']['savings_share_pct']['value'],70)
        self.assertEqual(type(p['consultation_inputs']['savings_share_pct']['value']),int)
        self.assertEqual(fund_calls(p)[0]['arguments']['savings_share_pct'],{'ref':'consultation.savings_share_pct.value'})
        self.assertIn('70%',next(x for x in s['scenario_state']['scenarios'] if x['id']=='balanced')['label'])
        bad=deepcopy(p);bad['consultation_inputs']['savings_share_pct']['value']=50
        with self.assertRaisesRegex(ValueError,'SCOPED_FUND_FACT_MISMATCH'):fund_calls(bad)
        for question,value in ((q,60),('중간안 저축 70%, 추가상환 50% 비교',70),('저축 70%만 비교',70)):
            with self.subTest(question=question),self.assertRaisesRegex(ValueError,'CUSTOM_ALLOCATION'):
                make_tasks(tid,question,source(tid,{**vals,'balanced_savings_share_pct':value}))

    def test_funding_asks_only_for_positive_gap(self):
        tid='goal_funding_comparison';q,all_values=CASES[tid]
        v={k:all_values[k] for k in ('target_amount_krw','initial_goal_assets_krw','monthly_free_budget_krw','horizon_months')}
        tasks,_,missing=make_tasks(tid,q,source(tid,v))
        self.assertFalse(tasks);self.assertEqual(len(missing),5)
        v['target_amount_krw']=1000000
        s,tasks=build(tid,q,v);p=input_for(s,tasks[1]);args=fund_calls(p)[0]['arguments']
        self.assertEqual(set(args),set(v))
        self.assertIn('신규 대출 없음',s['scenario_state']['scenarios'][1]['label'])

    def test_housing_rate_required_only_when_needed(self):
        tid='housing_cost_comparison';q,all_values=CASES[tid];v=dict(all_values);v.pop('loan_annual_rate_pct')
        tasks,_,missing=make_tasks(tid,q,source(tid,v));self.assertFalse(tasks)
        self.assertEqual(missing,[source_key(tid,'loan_annual_rate_pct')])
        v['jeonse_deposit_krw']=10000000
        s,tasks=build(tid,q,v)
        args=fund_calls(input_for(s,tasks[1]))[0]['arguments'];self.assertEqual(args['loan_annual_rate_pct'],0)

    def test_explicit_principal_mode_ignores_irrelevant_optional_rates(self):
        tid='savings_plan_comparison';_,v=CASES[tid]
        v={**v,'a_annual_rate_pct':3,'b_annual_rate_pct':4,'interest_method':'simple','contribution_timing':'end'}
        s,tasks=build(tid,'원금만 비교',v)
        for t in tasks:self.assertEqual(fund_calls(input_for(s,t))[0]['name'],'calculate_savings_principal')
        s,tasks=build(tid,'저축안 A와 B 연 3% 수익 비교',v)
        for t in tasks:self.assertEqual(fund_calls(input_for(s,t))[0]['name'],'calculate_savings_maturity')

    def test_projection_expense_uses_existing_tool(self):
        tid='asset_projection';_,v=CASES[tid];key=source_key(tid,'additional_monthly_expense_krw')
        q='별도 추가 월 지출 10만원 포함한 자산 전망'
        self.assertEqual(extract_scoped(tid,q)[key]['value'],100000)
        tasks,_,missing=make_tasks(tid,q,source(tid,v));self.assertFalse(tasks);self.assertIn(key,missing)
        s,tasks=build(tid,q,{**v,'additional_monthly_expense_krw':100000})
        p=input_for(s,tasks[0]);self.assertEqual(p['consultation_inputs']['additional_monthly_expense_krw']['value'],100000)
        self.assertEqual(fund_calls(p)[0]['name'],'project_future_assets')
        self.assertNotIn('additional_monthly_expense_krw',p['consultation_inputs'][KEY]['body']['constants'])
        with self.assertRaisesRegex(ValueError,'MODE_UNSUPPORTED'):
            make_tasks(tid,'일회성 지출도 반영해 자산 전망',source(tid,v))

    def test_common_contract_keeps_reserved_rejection(self):
        self.assertIsNone(fund_calls({'task_id':'ordinary','objective':'normal'}))
        with self.assertRaisesRegex(ValueError,'MISSING_MANIFEST'):
            fund_calls({'task_id':'sv5_invalid','objective':'normal'})
        with self.assertRaisesRegex(ValueError,'UNEXPECTED_MANIFEST'):
            fund_calls({'task_id':'ordinary','objective':'normal','consultation_inputs':{KEY:{}}})
