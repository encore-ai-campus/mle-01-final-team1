"""Regression for the live policy-text composition failure (synthetic source IDs/URL)."""
from copy import deepcopy
import unittest
from agent.node_agents.final_advice_agent.agent import prepare_advice, run_final_advice, run_safe_fallback
from agent.node_agents.final_advice_agent.testing.fixtures import task, envelope, state, case, ReplayModel
from agent.nodes.output_guard import validate_advice, next_advice_stage
from agent.nodes.renderer import render_response


# The policy fixture search returns conditional (needs_check) candidates, so its
# search outcome is `partial` and so is the drafted answer's coverage (phase3).
POLICY_STATUS='partial'


def policy_state():
    t=task('youth_benefits','policy')
    def candidate(pid,name,description,*,income=None,dates=False):
        def ev(field):return f'youth_policy|{pid}|{field}|processed'
        refs=[ev('description')]
        attrs={'benefits':[{'benefit_id':pid+':001','description':description,'evidence_ref':ev('description')}],
               'age_limit_flag':'N','min_age':19,'max_age':39,'semantic_score':0.89,'region_codes':['12345']}
        if income:
            attrs['income_condition_note']=income;refs.append(ev('income_condition_note'))
        if dates:
            attrs.update(application_start_date='2026-03-10',application_end_date='2026-12-31',application_period='20260310 ~ 20261231',application_method='시청 홈페이지 신청')
            refs.extend(ev(f) for f in ('application_start_date','application_end_date','application_period','application_method'))
        return {'candidate_id':'policy:'+pid,'policy_id':pid,'name':name,'policy_category':'youth_policy',
                'eligibility':{'status':'needs_check','unverified_conditions':['지역과 소득 확인 필요']},
                'availability':'active' if dates else 'unknown','key_attributes':attrs,'evidence_refs':refs,
                'application_url':'https://example.invalid/policy'}
    candidates=[candidate('a','가상 청년 1인가구 안심계약 지원','가상시 거주(예정) 1인가구 청년 계약 상담',dates=True),
                candidate('b','가상 청년월세 지원','실제 납부하는 월세 최대 20만원까지 지원(※생애 1회, 최대 24개월)',income='청년 원가구 소득 기준 중위소득 100% 이하, 청년독립가구 소득 기준 중위소득 60% 이하'),
                candidate('c','가상 지역 월세 지원','경남 거주 19 ~ 39세 청년이 세대주인 가구\n  - 임차보증금 1억원 이하, 월 임차료 60만원 이하 주택\n  - 12개월 간 최대 20만원 지원',income='중위소득 60% 초과 150% 이하(건강보험료본인부담금 기준)')]
    out=envelope(t,{'mode':'recommendations','candidates':candidates,'facts':[],'search_meta':{'outcome':'partial'}},[r for c in candidates for r in c['evidence_refs']])
    return state('월 200정도 버는 자취청년이 어떤 혜택을 받을 수 있어?',[t],[out])


def draft(body,refs,title='검토 결과',summary='확인된 조건에 따라 안내합니다.',warnings=None):
    return {'summary':summary,'sections':[{'title':title,'body':body,'refs':refs}],'warnings':warnings or []}


def compose(s,d):
    capture=[]; r=run_final_advice(s,model=ReplayModel(d),draft_sink=capture.append)
    return r,capture


def verified_view(s,r,capture):
    s=deepcopy(s);s['final_advice']=r['final_advice'];v,issues=validate_advice(s,capture[0]);assert v and not issues,issues
    s['final_advice']=v;return render_response(s)


class PolicyTextTests(unittest.TestCase):
    def test_live_shape_reference_count_and_source_paths(self):
        r,_,ctx=prepare_advice(policy_state()); ts=[x for x in r.items.values() if x['kind']=='T']
        self.assertEqual(len(r.items),11);self.assertEqual(len(ts),8)
        self.assertTrue(all(x['payload']['source_path'].startswith('key_attributes.') for x in ts))
        self.assertFalse(any(x['field'] in ('min_age','max_age','semantic_score','region_codes') for x in ctx['references'] if x['kind']=='T'))
        self.assertNotIn('https://example.invalid',str(ctx))

    def test_all_policy_sources_guard_and_renderer(self):
        s=policy_state(); r,_,_=prepare_advice(s);keys=[k for k,v in r.items.items() if v['kind'] in ('C','T')]
        result,capture=compose(s,draft('\n'.join('[['+k+']]' for k in keys),keys));self.assertEqual(result['status'],POLICY_STATUS)
        view=verified_view(s,result,capture);self.assertEqual(len(view['candidate_cards']),3)
        for expected in ('1인가구','20만원','24개월','100%','60%','2026-12-31','19 ~ 39세'):
            self.assertIn(expected,view['answer'])
        self.assertIn('가상 청년 1인가구 안심계약 지원 (지원 자격 추가 확인 필요)', view['answer'])
        self.assertIn('가상 청년월세 지원 (지원 자격 추가 확인 필요 · 신청·모집 상태 확인 필요)', view['answer'])
        self.assertIn('가상 지역 월세 지원 (지원 자격 추가 확인 필요 · 신청·모집 상태 확인 필요)', view['answer'])
        self.assertEqual(len(view['sections'][0]['source_text_refs']),8)

    def test_policy_description_is_available_as_a_cited_benefit_source(self):
        s = policy_state()
        out = s['agent_results']['youth_benefits']
        candidate = out['data']['candidates'][1]
        description = '월 임차료 지원(최대 20만원/서울시 12개월, 국토부 24개월)'
        candidate['key_attributes']['policy_description'] = description
        ref = 'neo4j:YouthPolicy:b#policy_description'
        candidate['evidence_refs'].append(ref)
        out['evidence_refs'].append(ref)
        resolved, _, _ = prepare_advice(s)
        matches = [key for key, item in resolved.items.items()
                   if item['kind'] == 'T' and item['payload'].get('evidence_ref') == ref]
        self.assertEqual(len(matches), 1)
        result, capture = compose(s, draft('[[' + matches[0] + ']]', matches))
        self.assertIn(description, verified_view(s, result, capture)['answer'])

    def test_verified_policy_application_link_is_rendered_by_server(self):
        s = policy_state()
        out = s['agent_results']['youth_benefits']
        candidate = out['data']['candidates'][1]
        candidate['application_url'] = 'https://example.invalid/verified-policy'
        ref = 'neo4j:YouthPolicy:b#application_url'
        candidate['evidence_refs'].append(ref)
        out['evidence_refs'].append(ref)
        _, _, ctx = prepare_advice(s)
        info = next(row for row in ctx['references'] if row.get('ref') == 'C0002')
        self.assertTrue(info.get('has_application_url'))
        self.assertNotIn('https://example.invalid/verified-policy', str(ctx))
        result, capture = compose(s, draft('[[C0002]]', ['C0002']))
        view = verified_view(s, result, capture)
        self.assertIn('정책 신청 링크', view['answer'])
        self.assertIn(candidate['application_url'], view['answer'])

    def test_policy_amount_order_rejects_a_rank_without_comparable_source_data(self):
        s = policy_state()
        s['messages'][0]['content'] = '지급 기준이 같으면 지원 한도가 큰 순으로 정리해줘.'
        rejected, _ = compose(s, draft('[[C0002]]', ['C0002'], summary='두 후보는 월 지원 한도 기준으로 공동 상위입니다.'))
        self.assertEqual(rejected['status'], 'failed')
        self.assertEqual(rejected['diagnostics']['error_details']['reason'], 'unverified_policy_benefit_order')
        accepted, capture = compose(s, draft('[[C0002]]의 지원 조건은 추가 확인이 필요합니다.', ['C0002']))
        result = verified_view(s, accepted, capture)
        self.assertIn('같은 지급 기준으로 비교할 수 있는 정책 한도가 확인되지 않았습니다.', result['answer'])

    def test_policy_amount_order_renders_only_comparable_caps_in_descending_order(self):
        s = policy_state()
        s['messages'][0]['content'] = '월세 지원 한도가 큰 순으로 정리해줘.'
        low, high = s['agent_results']['youth_benefits']['data']['candidates'][1:]
        for candidate, amount in ((low, 10), (high, 30)):
            candidate['availability'] = 'active'
            candidate['key_attributes']['benefits'][0]['description'] = f'월세 지원금 월 최대 {amount}만원 최대 24개월 지원'
        result, capture = compose(s, draft('[[C0002]]과 [[C0003]]의 기준을 안내합니다.', ['C0002', 'C0003']))
        view = verified_view(s, result, capture)
        answer = view['answer']
        self.assertTrue(any(section['title'] == '같은 지급 기준의 정책 혜택 비교' for section in view['sections']))
        high_line = '- 가상 지역 월세 지원: 월 300,000원'
        low_line = '- 가상 청년월세 지원: 월 100,000원'
        self.assertLess(answer.index(high_line), answer.index(low_line))
        self.assertNotIn('가상 청년 1인가구 안심계약 지원: 월', answer)

    def test_exact_numeric_name_and_numbered_heading(self):
        r,capture=compose(policy_state(),draft('1. 가상 청년 1인가구 안심계약 지원\n2. 자격을 확인하세요.',['C0001'],title='1. 가상 청년 1인가구 안심계약 지원'))
        self.assertEqual(r['status'],POLICY_STATUS);self.assertIn('1인가구',r['final_advice']['sections'][0]['title']);self.assertTrue(r['final_advice']['sections'][0]['body'].startswith('- '))

    def test_exact_declared_benefit_phrase(self):
        s=policy_state(); resolved,_,_=prepare_advice(s);key,item=next((k,v) for k,v in resolved.items.items() if v['kind']=='T' and '24개월' in v['payload']['value'])
        r,capture=compose(s,draft(item['payload']['value'],[key]));self.assertEqual(r['status'],POLICY_STATUS)
        self.assertIn('가상 청년월세 지원',r['final_advice']['sections'][0]['body'])
        # Verified candidates of the same search run are all delivered; the server comparison
        # section references every comparable candidate, so the cited one is among the selected.
        cards=verified_view(s,r,capture)['candidate_cards']
        self.assertEqual({c['ref']['source_run_id'] for c in cards},{'run_youth_benefits'})
        self.assertIn('가상 청년월세 지원',[c['name'] for c in cards if c['selected_for_answer']])

    def test_bare_known_number_is_not_grounding(self):
        r,_=compose(policy_state(),draft('매월 20만원 확정 지급',['C0002','T0005']));self.assertEqual(r['status'],'failed');self.assertEqual(r['diagnostics']['error_details']['reason'],'unreferenced_number')
        self.assertEqual(r['diagnostics']['error_details']['field'],'sections[0].body');self.assertNotIn('20만원',str(r['diagnostics']))

    def test_missing_ref_rejects_numeric_name(self):
        r,_=compose(policy_state(),draft('가상 청년 1인가구 안심계약 지원',['C0002']));self.assertEqual(r['status'],'failed')

    def test_t_token_must_be_declared(self):
        r,_=compose(policy_state(),draft('[[T0001]]',['C0001']));self.assertEqual(r['diagnostics']['code'],'UNDECLARED_TEXT_REFERENCE')

    def test_summary_raw_number_recovered(self):
        s = policy_state()
        d = draft('[[C0001]]', ['C0001'], summary='20만원 지원')
        r, capture = compose(s, d)

        self.assertEqual(r['status'], POLICY_STATUS)
        self.assertNotIn('20만원', r['final_advice']['summary'])
        self.assertEqual(
            r['diagnostics']['draft_recovery'][0]['field'],
            'summary',
        )
        self.assertEqual(len(capture), 1)
        self.assertEqual(capture[0]['sections'], d['sections'])
        verified_view(s, r, capture)

    def test_warning_raw_number_rejected(self):
        d = draft('[[C0001]]', ['C0001'], warnings=['24개월 지원'])
        r, _ = compose(policy_state(), d)

        self.assertEqual(r['status'], 'failed')
        self.assertIsNone(r['final_advice'])
        self.assertEqual(
            r['diagnostics']['error_details']['field'],
            'warnings[0]',
        )

    def test_raw_link_and_written_money_still_rejected(self):
        for body in ('https://example.invalid/policy','이십만원 지원 확정','[[T1234]]'):
            r,_=compose(policy_state(),draft(body,['C0001']));self.assertEqual(r['status'],'failed')

    def test_date_without_field_specific_evidence_not_exposed(self):
        s=policy_state();o=s['agent_results']['youth_benefits'];c=o['data']['candidates'][0];ref='youth_policy|a|application_end_date|processed';c['evidence_refs'].remove(ref);o['evidence_refs'].remove(ref)
        r,_,_=prepare_advice(s);self.assertFalse(any(v['kind']=='T' and v['payload']['field']=='application_end_date' for v in r.items.values()))

    def test_benefit_missing_evidence_not_exposed(self):
        s=policy_state();s['agent_results']['youth_benefits']['data']['candidates'][1]['key_attributes']['benefits'][0]['evidence_ref']='bogus'
        r,_,_=prepare_advice(s);self.assertFalse(any(v['kind']=='T' and '24개월' in v['payload']['value'] for v in r.items.values()))

    def test_tampered_source_guard_rejects(self):
        s=policy_state();result,capture=compose(s,draft('[[T0005]]',['T0005']));s['final_advice']=result['final_advice'];s['agent_results']['youth_benefits']['data']['candidates'][1]['key_attributes']['benefits'][0]['description']='변경된 자료';v,issues=validate_advice(s,capture[0]);self.assertIsNone(v);self.assertTrue(issues)

    def test_retry_receives_safe_location_feedback(self):
        s=policy_state();bad,_=compose(s,draft('20만원 확정',['C0001']));model=ReplayModel(draft('[[T0001]]',['T0001']));r=run_final_advice(s,model=model,repair_code=bad['diagnostics']['code'],repair_details=bad['diagnostics']['error_details']);self.assertEqual(r['status'],POLICY_STATUS);self.assertEqual(model.context['repair_feedback']['details']['field'],'sections[0].body');self.assertNotIn('20만원 확정',str(model.context['repair_feedback']))

    def test_fallback_keeps_verified_candidates_and_conditions(self):
        s=policy_state();before=deepcopy(s);capture=[];r=run_safe_fallback(s,draft_sink=capture.append);self.assertEqual(r['status'],'partial');self.assertEqual(r['diagnostics']['model_calls'],0);self.assertEqual(s,before);view=verified_view(s,r,capture);self.assertEqual(len(view['candidate_cards']),3);self.assertIn('20만원',view['answer']);self.assertIn('자동 문장 작성에 실패',view['answer'])

    def test_fallback_does_not_bypass_review_or_pending(self):
        for modifier in (lambda s:s['review_results'].clear(),lambda s:s.update(pending_input=[{'status':'pending'}]),lambda s:s['intent'].update(profile_update_status='waiting')):
            s=policy_state();modifier(s);r=run_safe_fallback(s);self.assertIsNone(r['final_advice'])
        self.assertIsNone(run_safe_fallback(case('general'),general=True)['final_advice'])

    def test_fallback_fund_and_empty_search(self):
        for name in ('fund','no_match'):
            s=case(name);cap=[];r=run_safe_fallback(s,draft_sink=cap.append);self.assertEqual(r['status'],'partial');view=verified_view(s,r,cap);self.assertTrue(view['answer'])

    def test_product_text_direct_field_reference(self):
        s=case('candidate');o=s['agent_results']['product'];c=o['data']['candidates'][0];c['product_id']='fixture1'
        c['key_attributes']['eligible_member']='만 19세 이상 가입 가능'
        ref='neo4j:FinancialProduct:fixture1#eligible_member';c['evidence_refs'].append(ref);o['evidence_refs'].append(ref)
        resolved,_,_=prepare_advice(s);key,item=next((k,v) for k,v in resolved.items.items() if v['kind']=='T')
        self.assertEqual(item['payload']['evidence_ref'],ref)
        result,capture=compose(s,draft('[['+key+']]',[key]));self.assertEqual(result['status'],'draft_ready');self.assertIn('만 19세 이상',verified_view(s,result,capture)['answer'])

    def test_source_length_limit_is_disclosed(self):
        s=policy_state();s['agent_results']['youth_benefits']['data']['candidates'][0]['key_attributes']['benefits'][0]['description']='가'*2400
        r,_,_=prepare_advice(s);self.assertTrue(r.items['T0001']['payload']['may_be_truncated'])
        result,capture=compose(s,draft('[[T0001]]',['T0001']));self.assertIn('전체 원문 확인 필요',verified_view(s,result,capture)['answer'])

    def test_bounded_route(self):
        s={'phase':'failed','final_advice':None,'workflow_report':{'composition_status':'failed','advice_repairable':True,'advice_attempts':1}}
        self.assertEqual(next_advice_stage(s),'final_advice_stage');s['workflow_report']['advice_attempts']=2;self.assertEqual(next_advice_stage(s),'safe_fallback');s['workflow_report']['fallback_attempted']=True;self.assertEqual(next_advice_stage(s),'renderer')
        s['workflow_report'].update(fallback_attempted=False,general_route=True);self.assertEqual(next_advice_stage(s),'renderer');s['workflow_report']['general_route']=False;s['phase']='waiting_for_user';self.assertEqual(next_advice_stage(s),'renderer')


if __name__=='__main__':unittest.main()
