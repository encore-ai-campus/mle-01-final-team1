"""외부 연결 없이 현재 State/참조/비교/출력 경계의 회귀 검증."""
from __future__ import annotations
import json
import unittest
from copy import deepcopy
from unittest.mock import patch
from urllib.parse import quote
from ..agent import run_final_advice, prepare_advice, run_safe_fallback
from ..final_advice_agent_main import build_final_advice_node
from ..llm.openai_api import OpenAIAdviceModel, AdviceAPIError
from .fixtures import case, ReplayModel, DATE


class FinalAdviceTests(unittest.TestCase):
    def run_case(self,name,model=None,**kwargs):
        return run_final_advice(case(name),model=model or ReplayModel(),**kwargs)

    def test_general(self):
        model=ReplayModel(); out=self.run_case('general',model,general=True)
        self.assertEqual(out['status'],'draft_ready'); self.assertEqual(model.calls,1)
        self.assertEqual(out['final_advice']['validation'],'pending')

    def test_no_implicit_general(self):
        model=ReplayModel(); out=self.run_case('general',model)
        self.assertEqual(out['status'],'blocked'); self.assertEqual(model.calls,0)

    def test_general_cannot_bypass_analysis(self):
        self.assertEqual(self.run_case('scenario',general=True)['status'],'failed')

    def test_mixed(self):
        # The policy fixture search is `partial` (conditional eligibility): the answer is
        # drafted from all verified tasks and reported as partial coverage (phase3).
        model=ReplayModel(); out=self.run_case('mixed',model)
        self.assertEqual(out['status'],'partial'); self.assertEqual(model.calls,1)
        self.assertEqual(model.context['objective_coverage']['status'],'partial')
        self.assertEqual(len(out['diagnostics']['accepted_task_ids']),3)
        self.assertNotIn('schedule',json.dumps(model.context,ensure_ascii=False).replace('"field": "schedule"',''))
        self.assertNotIn('https://example.invalid',json.dumps(model.context))

    def test_fund_without_search(self):
        out=self.run_case('fund'); self.assertEqual(out['status'],'draft_ready')
        self.assertEqual(out['diagnostics']['comparison_status'],'not_requested')

    def test_candidate_comparison(self):
        out=self.run_case('candidate'); self.assertEqual(out['status'],'draft_ready')
        cmp=out['final_advice']['sections'][-1]['comparison']; self.assertEqual(cmp['status'],'side_by_side')
        self.assertEqual(len(cmp['groups'][0]['columns']),2)
        rate=next(r for r in cmp['groups'][0]['rows'] if r['name']=='base_rate')
        self.assertEqual(rate['status'],'same_rate_basis')
        self.assertEqual(rate['cells'][0]['metric']['value'],3.5)
        self.assertIn('가입·신청 자격 추가 확인 필요',out['final_advice']['sections'][0]['body'])
        self.assertNotIn('판매·모집 상태 확인 필요',out['final_advice']['sections'][0]['body'])

    def test_candidate_rate_mismatch(self):
        s=case('candidate'); s['agent_results']['product']['data']['candidates'][1]['key_attributes']['rate_options'][0]['base_rate_basis']='advertised_max_rate'
        _,c,_=prepare_advice(s); rate=next(r for r in c['groups'][0]['rows'] if r['name']=='base_rate')
        self.assertEqual(rate['status'],'side_by_side_only')

    def test_candidate_term_mismatch(self):
        s=case('candidate'); s['agent_results']['product']['data']['candidates'][1]['key_attributes']['rate_options'][0]['term_months']['value']=24
        _,c,_=prepare_advice(s); self.assertEqual(next(r for r in c['groups'][0]['rows'] if r['name']=='base_rate')['status'],'side_by_side_only')

    def test_scenario_comparison(self):
        out=self.run_case('scenario'); self.assertEqual(out['status'],'draft_ready'); cmp=out['final_advice']['sections'][-1]['comparison']
        self.assertEqual(cmp['status'],'comparable_metrics'); self.assertEqual(len(cmp['rows']),2)
        self.assertEqual(cmp['rows'][0]['differences'][0]['value'],500000)
        self.assertEqual(cmp['rows'][0]['differences'][0]['from_scenario_id'],'keep')
        self.assertEqual(cmp['rows'][0]['differences'][0]['to_scenario_id'],'switch')

    def test_scenario_horizon_mismatch(self):
        s=case('scenario'); s['scenario_state']['scenarios'][1]['assumptions']['horizon_months']=24
        out=run_final_advice(s,model=ReplayModel()); self.assertEqual(out['status'],'partial')
        self.assertEqual(out['diagnostics']['comparison_status'],'not_comparable')

    def test_scenario_start_mismatch(self):
        s=case('scenario'); out=s['agent_results']['switch']; ev=out['evidence_refs'][0]; out['data']['calculation_evidence'][ev]['inputs']['total_assets_krw']=9000000
        self.assertEqual(prepare_advice(s)[1]['status'],'not_comparable')

    def test_scenario_date_mismatch(self):
        s=case('scenario'); d=s['agent_results']['switch']['data']; d['as_of']='2026-11-29'
        for x in d['metrics']+d['series']: x['as_of']=d['as_of']
        self.assertEqual(prepare_advice(s)[1]['status'],'not_comparable')

    def test_scenario_tax_mismatch(self):
        s=case('scenario'); d=s['agent_results']['switch']['data']; d['calculations'][0]['data']['amount_basis']='gross'
        for x in d['metrics']+d['series']: x['amount_basis']='gross'
        self.assertEqual(prepare_advice(s)[1]['status'],'not_comparable')

    def test_scenario_infeasible(self):
        s=case('scenario'); d=s['agent_results']['switch']['data']; d['calculations'][0]['data']['feasible']=False
        for x in d['metrics']+d['series']: x['feasible']=False
        self.assertEqual(prepare_advice(s)[1]['status'],'not_comparable')

    def test_no_match_not_blocked(self):
        # no_match is not a failure: a draft is produced; coverage is partial (phase3).
        out=self.run_case('no_match'); self.assertEqual(out['status'],'partial'); self.assertIsNotNone(out['final_advice'])
        self.assertTrue(any('존재 여부' in w for w in out['final_advice']['warnings']))

    def test_search_outcome_without_references_uses_only_server_notice(self):
        from agent.nodes.output_guard import validate_advice
        from agent.nodes.renderer import render_response

        invented_claim = '조건에 맞는 적금을 찾았고 별도 가입 조건이 없습니다.'
        notices = {
            'no_match': '조건을 충족하는 금융상품 후보를 찾지 못했습니다.',
            'error': '금융상품 검색 중 오류가 발생했습니다.',
            'partial': '금융상품 검색에서 확인이 끝나지 않은 항목이 있습니다.',
            'unsupported_scope': '요청하신 조건이 현재 금융상품 검색 범위에 포함되지 않습니다.',
        }
        for outcome, notice in notices.items():
            with self.subTest(outcome=outcome):
                s = case('no_match')
                s['agent_results']['product']['data']['search_meta']['outcome'] = outcome
                model = ReplayModel({
                    'summary': invented_claim,
                    'sections': [{'title': '검토 결과', 'body': invented_claim, 'refs': []}],
                    'warnings': [],
                })
                drafts = []
                result = run_final_advice(s, model=model, draft_sink=drafts.append)
                self.assertEqual(result['status'], 'partial')
                self.assertEqual(model.calls, 0)
                self.assertEqual(result['diagnostics']['composition_mode'], 'search_outcome')
                validated, issues = validate_advice({**s, 'final_advice': result['final_advice']}, drafts[0])
                self.assertEqual(issues, [])
                response = render_response({**s, 'final_advice': validated})
                self.assertIn(notice, response['answer'])
                self.assertNotIn(invented_claim, response['answer'])
                self.assertEqual(response['candidate_cards'], [])

    def test_combined_empty_search_notices_appear_once_in_the_answer(self):
        from agent.nodes.output_guard import validate_advice
        from agent.nodes.renderer import render_response
        from .fixtures import policy, product, state, task

        product_task = task('product', 'product')
        policy_task = task('policy', 'policy')
        policies = policy(policy_task)
        policies['data']['candidates'] = []
        policies['data']['search_meta']['outcome'] = 'no_match'
        s = state('금융상품과 청년정책을 찾아줘.', [product_task, policy_task],
                  [product(product_task, count=0), policies])
        drafts = []
        result = run_final_advice(s, model=ReplayModel(), draft_sink=drafts.append)
        advice, issues = validate_advice({**s, 'final_advice': result['final_advice']}, drafts[0])
        self.assertEqual(issues, [])
        response = render_response({**s, 'final_advice': advice})
        for label in ('금융상품', '청년정책'):
            notice = f'조건을 충족하는 {label} 후보를 찾지 못했습니다.'
            self.assertEqual(response['answer'].count(notice), 1)

    def test_output_guard_rejects_replaced_search_outcome_text(self):
        from agent.nodes.output_guard import validate_advice

        s = case('no_match')
        drafts = []
        result = run_safe_fallback(s, draft_sink=drafts.append)
        self.assertEqual(result['status'], 'partial')
        draft = drafts[0]
        draft['sections'][0]['body'] = '조건에 맞는 적금을 찾았습니다.'
        advice, issues = validate_advice({**s, 'final_advice': result['final_advice']}, draft)
        self.assertIsNone(advice)
        self.assertEqual(issues, ['OUTPUT_CONTRACT_UNVERIFIED_EMPTY_SEARCH_DRAFT'])

    def test_unreviewed_blocks(self):
        s=case('fund'); s['review_results']={}; model=ReplayModel()
        out=run_final_advice(s,model=model); self.assertEqual(out['status'],'blocked'); self.assertEqual(model.calls,0)

    def test_stale_review(self):
        s=case('fund'); s['review_results']['fund']['target_run_id']='old'
        self.assertEqual(run_final_advice(s,model=ReplayModel())['status'],'blocked')

    def test_stale_run_and_revision(self):
        for k,v in [('run_id','old'),('plan_revision',0),('scenario_id','other')]:
            with self.subTest(k=k):
                s=case('fund'); s['agent_results']['fund'][k]=v
                self.assertEqual(run_final_advice(s,model=ReplayModel())['status'],'blocked')

    def test_rejected_dependency(self):
        s=case('mixed'); s['review_results']['product']['acceptance']['status']='revise'; m=ReplayModel(); out=run_final_advice(s,model=m)
        self.assertEqual(out['status'],'partial'); self.assertEqual(out['diagnostics']['accepted_task_ids'],['policy'])
        self.assertEqual(out['diagnostics']['blocked_tasks']['fund'],'UNVERIFIED_DEPENDENCY')
        self.assertTrue(all(r.get('agent')!='product' for r in m.context['references']))

    def test_needs_check_review_is_not_passed(self):
        s=case('fund'); s['review_results']['fund']['acceptance']['status']='needs_check'
        self.assertEqual(run_final_advice(s,model=ReplayModel())['status'],'blocked')

    def test_pending_user(self):
        s=case('fund'); s['pending_input']=[{'id':'q1','status':'pending'}]; m=ReplayModel()
        self.assertEqual(run_final_advice(s,model=m)['status'],'needs_input'); self.assertEqual(m.calls,0)

    def test_pending_profile(self):
        s=case('fund'); s['intent']['profile_update_status']='waiting'
        self.assertEqual(run_final_advice(s,model=ReplayModel())['status'],'needs_input')

    def test_tampered_metric_excluded(self):
        s=case('fund'); s['agent_results']['fund']['data']['metrics'][0]['value']=123; m=ReplayModel(); out=run_final_advice(s,model=m)
        self.assertEqual(out['status'],'partial'); self.assertTrue(any(o['code']=='FUND_METRIC_VALUE_MISMATCH' for o in out['diagnostics']['omissions']))
        self.assertTrue(all(r.get('value')!=123 for r in m.context['references']))

    def test_tampered_series_excluded(self):
        s=case('fund'); s['agent_results']['fund']['data']['series'][0]['point_count']=999
        resolved,_,_=prepare_advice(s); self.assertFalse(any(v['kind']=='S' for v in resolved.items.values()))

    def test_candidate_missing_evidence(self):
        s=case('candidate'); s['agent_results']['product']['data']['candidates'][0]['evidence_refs']=['fake']
        out=run_final_advice(s,model=ReplayModel()); self.assertEqual(out['status'],'partial')
        self.assertEqual(out['diagnostics']['comparison_status'],'not_comparable')

    def test_unknown_metric_candidate(self):
        s=case('mixed'); s['agent_results']['fund']['data']['metrics'][0]['candidate_refs']=['missing/run/candidate']
        out=run_final_advice(s,model=ReplayModel()); self.assertEqual(out['status'],'partial')
        self.assertTrue(any(o['code']=='UNVERIFIED_METRIC_CANDIDATE_REFERENCE' for o in out['diagnostics']['omissions']))

    def test_ineligible_candidate_excluded(self):
        s=case('candidate'); s['agent_results']['product']['data']['candidates'][0]['eligibility']['status']='ineligible'
        resolved,_,_=prepare_advice(s); self.assertEqual(sum(v['kind']=='C' for v in resolved.items.values()),1)

    def test_invalid_candidate_provenance_blocks_series(self):
        s=case('mixed'); f=s['agent_results']['fund']; f['data']['calculations'][0]['provenance']=[{'candidate_ref':'bad/old/candidate'}]
        resolved,_,_=prepare_advice(s)
        self.assertFalse(any(v['payload'].get('source_task_id')=='fund' for v in resolved.items.values()))

    def test_roadmap_row_refs(self):
        s=case('fund'); d=s['agent_results']['fund']['data']; d['calculations'][0]['data']['roadmap']=[{'goal_ref':'goal_test','monthly_allocation_krw':500000,'projected_goal_amount_krw':7000000}]
        resolved,_,_=prepare_advice(s); r=next(v for v in resolved.items.values() if v['kind']=='R')
        self.assertEqual(r['payload']['goal_ref'],'goal_test')
        self.assertTrue(any(v['payload'].get('name')=='monthly_allocation_krw' and v['payload'].get('value')==500000 for v in resolved.items.values()))

    def test_active_task_blocks_composition(self):
        s=case('mixed'); s['execution_plan']['tasks'][2]['status']='running'; model=ReplayModel()
        self.assertEqual(run_final_advice(s,model=model)['status'],'blocked'); self.assertEqual(model.calls,0)

    def test_compare_without_saved_baseline_same_start(self):
        s=case('scenario'); del s['scenario_state']['baseline_ref']
        self.assertEqual(prepare_advice(s)[1]['status'],'comparable_metrics')

    def test_verified_fact_reference(self):
        s=case('candidate'); out=s['agent_results']['product']; ev='fixture:contract'; out['evidence_refs'].append(ev)
        out['data']['facts']=[{'fact_id':'contract_rate','entity_ref':{'kind':'holding_id','id':'h1'},'field':'annual_rate_pct','status':'verified','value':3.2,'unit':'%/year','source_kind':'contract_snapshot','as_of':DATE,'evidence_ref':ev}]
        resolved,_,_=prepare_advice(s)
        f=next(v for v in resolved.items.values() if v['kind']=='F'); self.assertEqual(f['context']['value'],3.2)

    def test_catalog_rate_option_keeps_term_and_field_evidence_in_advice(self):
        s = case('candidate')
        s['intent'].update(operation='new', analysis_mode=None)
        out = s['agent_results']['product']
        product_id = 'fss:saving:0010001:fixture'
        s['execution_plan']['tasks'][0]['search_spec'] = {'mode': 'facts', 'targets': [{'kind': 'product_id', 'id': product_id}], 'fact_fields': ['rate_options']}
        out['data'].update(mode='facts', candidates=[])
        parent_ref = 'fixture:disclosure'
        product_id = 'fss:saving:0010001:fixture'
        disclosure_id = f'{product_id}:202610'
        out['evidence_refs'] = [parent_ref]
        out['data']['facts'] = [{
            'fact_id': 'catalog_rates',
            'entity_ref': {'kind': 'product_id', 'id': product_id},
            'field': 'rate_options',
            'status': 'verified',
            'source_kind': 'catalog',
            'target_name': '가상 적금',
            'evidence_ref': parent_ref,
            'value': [
                {
                    'rate_option_id': f'{disclosure_id}:S:{term}:{code}',
                    'disclosure_id': disclosure_id,
                    'rate_type': '단리',
                    'saving_type': saving_type,
                    'term_months': {'value': term, 'unit': 'month', 'evidence_ref': f'neo4j:RateOption:{quote(f"{disclosure_id}:S:{term}:{code}", safe="")}#term_months'},
                    'base_rate': {'value': 2.45, 'unit': '%/year', 'evidence_ref': f'savings|{disclosure_id}:S:{term}:{code}|base_rate|processed'},
                    'max_rate': {'value': 3.85, 'unit': '%/year', 'evidence_ref': f'savings|{disclosure_id}:S:{term}:{code}|max_rate|processed'},
                    'average_rate': {'value': 99, 'unit': '%/year'},
                }
                for term, code, saving_type in [(6, 'F', '자유적립식'), (12, 'F', '자유적립식'), (12, 'S', '정액적립식')]
            ],
        }]

        class RateModel:
            def invoke(self, context, config=None):
                selected = [r['ref'] for r in context['references'] if r.get('term_months') == 12]
                return {
                    'summary': '공시 금리를 안내합니다.',
                    'sections': [{'title': '공시 금리', 'body': '\n'.join(f'[[{ref}]]' for ref in selected), 'refs': selected}],
                    'warnings': [],
                }

        drafts = []
        result = run_final_advice(s, model=RateModel(), draft_sink=drafts.append)
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        s['final_advice'] = result['final_advice']
        from agent.nodes.output_guard import validate_advice
        verified, issues = validate_advice(s, drafts[0])
        self.assertEqual(issues, [])
        section = verified['sections'][0]
        for expected in ('2026년 10월 공시', '12개월', '단리', '자유적립식', '정액적립식', '기본금리 2.45%/년', '최고금리 3.85%/년'):
            self.assertIn(expected, section['body'])
        self.assertNotIn('6개월', section['body'])
        self.assertNotIn('99%', section['body'])
        self.assertEqual(
            set(section['evidence_refs']),
            {parent_ref, *(
                f'savings|{disclosure_id}:S:12:{code}|{field}|processed'
                for code in ('F', 'S') for field in ('base_rate', 'max_rate')
            ), *(
                f'neo4j:RateOption:{quote(f"{disclosure_id}:S:12:{code}", safe="")}#term_months'
                for code in ('F', 'S')
            )},
        )
        fallback = run_safe_fallback(s)
        self.assertEqual(fallback['status'], 'partial', fallback['diagnostics'])
        fallback_section = fallback['final_advice']['sections'][0]
        self.assertIn('최고금리 3.85%/년', fallback_section['body'])
        self.assertIn(f'savings|{disclosure_id}:S:12:F|max_rate|processed', fallback_section['evidence_refs'])

    def test_fact_conflict_not_exposed(self):
        s=case('candidate'); out=s['agent_results']['product']; out['data']['facts']=[{'fact_id':'bad','field':'annual_rate_pct','status':'conflicting','value':99}]
        r,_,_=prepare_advice(s); self.assertFalse(any(x['kind']=='F' for x in r.items.values()))

    def test_input_not_mutated(self):
        s=case('scenario'); before=deepcopy(s); run_final_advice(s,model=ReplayModel()); self.assertEqual(s,before)

    def test_invalid_draft_refs(self):
        model=ReplayModel({'summary':'안내합니다.','sections':[{'title':'결과','body':'[[M9999]]','refs':['M9999']}],'warnings':[]})
        out=self.run_case('fund',model); self.assertEqual(out['status'],'failed'); self.assertIsNone(out['final_advice'])

    def test_model_raw_number_rejected(self):
        model=ReplayModel({'summary':'안내합니다.','sections':[{'title':'결과','body':'5000000원','refs':['M0001']}],'warnings':[]})
        self.assertEqual(self.run_case('fund',model)['status'],'failed')

    def test_model_raw_url_rejected(self):
        model=ReplayModel({'summary':'안내합니다.','sections':[{'title':'결과','body':'https://fake.invalid','refs':['M0001']}],'warnings':[]})
        self.assertEqual(self.run_case('fund',model)['status'],'failed')

    def test_unlisted_token_rejected(self):
        model=ReplayModel({'summary':'안내합니다.','sections':[{'title':'결과','body':'[[M0001]]','refs':['M0002']}],'warnings':[]})
        self.assertEqual(self.run_case('fund',model)['status'],'failed')

    def test_series_reference_only(self):
        model=ReplayModel({'summary':'안내합니다.','sections':[{'title':'자산 변화','body':'예상 자산 그래프입니다.','refs':['S0001']}],'warnings':[]})
        out=self.run_case('fund',model); self.assertEqual(out['status'],'draft_ready')
        ref=out['final_advice']['sections'][0]['series_refs'][0]
        self.assertNotIn('points',ref); self.assertEqual(ref['point_count'],12)

    def test_node_patch(self):
        patch=build_final_advice_node(ReplayModel())(case('fund'))
        self.assertEqual(set(patch),{'phase','final_advice'}); self.assertEqual(patch['phase'],'composing')

    def test_model_error_not_mocked(self):
        class Failure:
            def invoke(self,*a,**kw): raise AdviceAPIError('OPENAI_HTTP_429')
        out=self.run_case('fund',Failure()); self.assertEqual(out['status'],'failed'); self.assertEqual(out['diagnostics']['code'],'OPENAI_HTTP_429')

    def test_api_adapter_request(self):
        class Reply:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self): return json.dumps({'status':'completed','output':[{'type':'function_call','name':'submit_advice','arguments':json.dumps({'summary':'안내','sections':[],'warnings':[]})}]}).encode()
        with patch('agent.node_agents.final_advice_agent.llm.openai_api.urlopen',return_value=Reply()) as send:
            model=OpenAIAdviceModel('fake-test-only','model-fixture'); model.invoke({'question':'test'})
            payload=json.loads(send.call_args.args[0].data)
            self.assertFalse(payload['store']); self.assertFalse(payload['parallel_tool_calls']); self.assertEqual(payload['tools'][0]['name'],'submit_advice')

if __name__=='__main__': unittest.main()
