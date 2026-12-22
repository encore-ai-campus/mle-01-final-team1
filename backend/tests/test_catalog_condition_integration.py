"""Regression checks against the actual main pipeline after applying the patch.
No live Neo4j, LLM, API key, or DB write is used.
"""
from types import SimpleNamespace
import unittest

from agent.node_agents.search.catalog_conditions import (
    KEY, SCOPE, catalog_records, public_review_checks,
)
from agent.node_agents.search.neo4j_searcher import product_hit, policy_hit
from agent.node_agents.search.engine import _eligibility, _candidate, _validate_hits
from agent.node_agents.search.validation import validate_constraint_checks
from agent.nodes.review_common import search_issues
from agent.nodes.presentation import condition_breakdown
from agent.node_agents.final_advice_agent.tools.response_builder import _resolve_token
from agent.node_agents.final_advice_agent.structured_response import public_rate_draft
from agent.node_agents.fund_agent.inputs.adapters import candidate_terms
from agent.node_agents.fund_agent.runtime.core import Blocked


def product(*, end=None, member=None, special=None, note=None, code='1', detail=True):
    row = {'id':'p1','name':'fixture','kind':'deposit','institution_id':'i1','institution_name':'fixture bank',
           'disclosure':{'disclosure_id':'d1','disclosure_month':'202611','disclosure_start_date':'2026-11-17','disclosure_end_date':end},
           'options':[{'rate_option_id':'r1','base_rate':4.21,'max_rate':4.21,'term_months':12,'rate_type':'복리',
                       'base_rate_basis':'advertised_base_rate','max_rate_basis':'advertised_max_rate'}]}
    p={'product_id':'p1','product_name':'fixture','eligible_member':member,'special_condition':special,
       'join_restriction_code':code,'additional_note':note}
    h=product_hit(row,'2026-12-03',{'product':p,'evidence':[]} if detail else None)
    h['eligibility']=_eligibility(h,{})
    h['selected_rate_option_id']='r1';h['disclosure_id']='d1'
    return h


def candidate(h):
    return _candidate(h,'fixture',1)


def envelope(c):
    return {'data':{'mode':'recommendations','candidates':[c],'facts':[],'search_meta':{'outcome':'found'}},
            'evidence_refs':c['evidence_refs']}


def entry(c):
    return {'candidate':c,'candidate_evidence_refs':c['evidence_refs'],'evidence_refs':c['evidence_refs'],
            'current_search':True,'source_task_id':'t','source_run_id':'r','issue':None}


class MainCatalogIntegrationTests(unittest.TestCase):
    def test_mapper_blank_conditions_and_unknown_availability(self):
        h=product();self.assertIsNotNone(catalog_records(h))
        self.assertEqual(h['eligibility']['status'],'eligible')
        self.assertEqual(h['eligibility']['assessment_scope'],SCOPE)
        self.assertEqual(h['eligibility']['unverified_conditions'],[])
        self.assertEqual(h['availability'],'unknown')
        hits,dropped=_validate_hits([h],'product',1);self.assertEqual((len(hits),dropped),(1,0))
        self.assertEqual(public_review_checks(h,'max_rate'),[])
        c=candidate(h);self.assertEqual(search_issues(envelope(c)),[])
        a=condition_breakdown(c,[]);self.assertTrue(a['complete']);self.assertEqual(a['availability_status'],'unknown')

    def test_preview_not_misclassified_and_expired_not_recommended(self):
        h=product(detail=False);self.assertNotIn(KEY,h['key_attributes']);self.assertEqual(h['eligibility']['status'],'needs_check')
        h=product(end='2026-11-30');self.assertEqual(h['availability'],'expired');self.assertEqual(h['eligibility']['status'],'ineligible')

    def test_policy_explicit_absence_and_real_age_limit(self):
        row={'id':'policy1','name':'fixture policy','score':0.9}
        p={'id':'policy1','name':'fixture policy','age_limit_flag':'N','min_age':0,'max_age':99,
           'income_condition_note':'소득 조건 없음','evidence':[],'regions':[],'institutions':[],'benefits':[],
           'application_period_code':'0057001','application_start_date':'2026-01-01','application_end_date':'2026-12-31'}
        h=policy_hit(row,'2026-12-03',p);self.assertEqual(_eligibility(h,{})['status'],'eligible')
        h=policy_hit(row,'2026-12-03',{**p,'age_limit_flag':'Y','min_age':19,'max_age':34})
        self.assertEqual(_eligibility(h,{'basic_profile':{'age':40}})['status'],'ineligible')
        self.assertEqual(_eligibility(h,{})['status'],'needs_check')

    def test_policy_with_no_verified_condition_is_not_confirmed_eligible(self):
        # 연령 표시 N + 소득 원문 미기재면 사용자와 대조한 조건이 하나도 없다. '가능'으로 확정하지 않는다.
        # '소득 조건 없음'처럼 조건 없음이 명시되었거나, 나이가 실제로 맞으면 지금처럼 '가능'이다.
        from agent.node_agents.search.engine import POLICY_NO_VERIFIED_CHECK
        row={'id':'policy1','name':'fixture policy','score':0.9}
        p={'id':'policy1','name':'fixture policy','age_limit_flag':'N','min_age':15,'max_age':39,
           'evidence':[],'regions':[],'institutions':[],'benefits':[],
           'application_period_code':'0057001','application_start_date':'2026-01-01','application_end_date':'2026-12-31'}
        e=_eligibility(policy_hit(row,'2026-12-03',p),{'basic_profile':{'age':26}})
        self.assertEqual((e['status'],e['unverified_conditions']),('needs_check',[POLICY_NO_VERIFIED_CHECK]))
        explicit=_eligibility(policy_hit(row,'2026-12-03',{**p,'income_condition_note':'소득 조건 없음'}),{'basic_profile':{'age':26}})
        self.assertEqual(explicit['status'],'eligible')
        aged=_eligibility(policy_hit(row,'2026-12-03',{**p,'age_limit_flag':'Y'}),{'basic_profile':{'age':26}})
        self.assertEqual(aged['status'],'eligible')

    def test_policy_without_application_end_date_is_never_confirmed_eligible(self):
        # 골든셋은 상시·종료일 없는 정책 152건을 한 번도 '가능'으로 판정하지 않았다(모집 여부 미확인).
        row={'id':'policy1','name':'fixture policy','score':0.9}
        base={'id':'policy1','name':'fixture policy','age_limit_flag':'N','income_condition_note':'소득 조건 없음',
              'evidence':[],'regions':[],'institutions':[],'benefits':[]}
        for extra in ({'application_period_code':'0057002'},                              # 상시, 기간 문구 없음 → unknown
                      {'application_period_code':'0057002','application_period':'상시'}):  # 상시 문구 → active
            e=_eligibility(policy_hit(row,'2026-12-03',{**base,**extra}),{})
            self.assertEqual(e['status'],'needs_check')
            self.assertEqual(e['unverified_conditions'].count('신청 종료일이 공시되지 않아 현재 모집 여부 확인 필요'),1)
        # 종료일이 있으면 지금처럼 판정한다.
        dated={**base,'application_period_code':'0057001','application_start_date':'2026-01-01','application_end_date':'2026-12-31'}
        self.assertEqual(_eligibility(policy_hit(row,'2026-12-03',dated),{})['status'],'eligible')

    def test_evidence_rejects_forged_assessment_scope(self):
        c=candidate(product());c['key_attributes'].pop(KEY)
        self.assertTrue(search_issues(envelope(c)))

    def test_verified_required_text_match_does_not_create_unknown(self):
        h=product(member='개인 가입 가능')
        ref=next(t['evidence_ref'] for t in h['review_text'] if t['field']=='eligible_member')
        spec={'review_constraints':[{'kind':'require_text','value':'개인 가입 가능','required':True}]}
        item={'constraint_checks':[{'index':0,'status':'matched','quote':'개인 가입 가능','evidence_ref':ref}]}
        self.assertEqual(validate_constraint_checks(h,item,spec,'product'),(True,[]))
        # Unconfirmed required text is conditional, not excluded; contrary evidence excludes.
        self.assertEqual(validate_constraint_checks(h,{'constraint_checks':[]},spec,'product'),(True,['필수 조건 확인 필요: 개인 가입 가능']))
        contrary={'constraint_checks':[{'index':0,'status':'not_matched','quote':'','evidence_ref':ref}]}
        self.assertFalse(validate_constraint_checks(h,contrary,spec,'product')[0])

    def test_fund_warning_removed_but_arithmetic_and_tax_assumption_remain(self):
        c=candidate(product(member='제한 없음',special='없음'))
        values,meta=candidate_terms(entry(c),kind='deposit',rate_basis='max_rate',principal_krw=7000000,tax_rate_pct=15.4,compounds_per_year=12)
        warnings=' '.join(meta['warnings'])
        self.assertNotIn('한도의 적용 단위 미확인',warnings)
        self.assertNotIn('가입 자격 미확인',warnings)
        self.assertNotIn('우대 최고금리 충족',warnings)
        self.assertEqual(float(values['annual_rate_pct']),4.21)
        self.assertEqual(values['term_months'],12)
        self.assertTrue(meta['calculation_assumptions'])
        self.assertEqual(meta['value_kind'],'assumed')

    def test_actual_limit_still_blocks(self):
        c=candidate(product(member='제한 없음',special='없음',note='최대 가입금액 100만원'))
        self.assertEqual(c['key_attributes']['principal_limit_krw']['value'],1000000)
        with self.assertRaises(Blocked):
            candidate_terms(entry(c),kind='deposit',rate_basis='base_rate',principal_krw=7000000,tax_rate_pct=15.4,compounds_per_year=12)

    def test_fast_composer_no_generic_candidate_suffix(self):
        c=candidate(product(member='제한 없음',special='없음'))
        item={'kind':'C','payload':{'candidate_id':c['candidate_id']},'context':{'name':c['name'],'eligibility':c['eligibility'],'availability':c['availability']},'internal':{'candidate':c,'agent':'product'}}
        self.assertEqual(_resolve_token(item),c['name'])
        resolved=SimpleNamespace(items={'C0001':item,'M0001':{'kind':'M','payload':{'name':'base_rate'},'internal':{'candidate_key':'C0001'}}})
        d=public_rate_draft(resolved,SimpleNamespace(product_type='deposit',sort_field='base_rate',count=1))
        self.assertIn('가입 대상 제한 없음',d['sections'][0]['body']);self.assertNotIn('확인 필요',d['sections'][0]['body']);self.assertEqual(d['warnings'],[])


if __name__ == '__main__':
    unittest.main()
