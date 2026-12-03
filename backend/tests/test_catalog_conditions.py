"""Pure regression tests for canonical catalog condition semantics (no DB/LLM)."""
from copy import deepcopy
import unittest

from agent.node_agents.search.catalog_conditions import (
    KEY, SCOPE, capture_catalog_conditions, catalog_records, unresolved_eligibility,
    grounded_review_checks, public_review_checks, rate_caveat, catalog_presentation,
    public_condition_summary,
)


def fixture(record=None, *, category='deposit', domain='product', detail=True,
            availability='unknown', base=4.21, maximum=4.21, limit=None):
    record = record if record is not None else {'product_name': 'sample'}
    attrs = {k: deepcopy(v) for k, v in record.items() if k != 'product_name' and v is not None}
    refs = ['name', 'rate:base', 'rate:max']
    reviews = []
    for field, value in record.items():
        if field != 'product_name' and isinstance(value, str) and value.strip():
            refs.append('source:'+field)
            reviews.append({'field': field, 'text': value, 'evidence_ref': 'source:'+field})
    if domain == 'product':
        attrs['rate_options'] = [{'rate_option_id': 'r', 'base_rate': {'value': base, 'unit': '%/year', 'evidence_ref': 'rate:base'},
                                  'max_rate': {'value': maximum, 'unit': '%/year', 'evidence_ref': 'rate:max'}}]
        if limit is not None:
            field = 'monthly_limit_krw' if category == 'savings' else 'principal_limit_krw'
            attrs[field] = {'value': limit, 'unit': 'KRW/month' if category == 'savings' else 'KRW', 'evidence_ref': 'source:limit'}
            refs.append('source:limit')
    else:
        attrs['benefits'] = []
    hit = {'domain': domain, 'category': category, 'source_id': 'p', 'name': 'sample',
           'product_id' if domain == 'product' else 'policy_id': 'p',
           'key_attributes': attrs, 'review_text': reviews, 'evidence_refs': refs,
           'conditions': [], 'conditions_complete': False, 'availability': availability,
           'eligibility': {'status': 'eligible', 'assessment_scope': SCOPE, 'checks': [], 'unverified_conditions': []}}
    return capture_catalog_conditions(hit, record, detail_loaded=detail, ref_for_field=lambda f: 'source:'+f)


def fields(hit):
    return {r['field']:r for r in catalog_records(hit)}


class CatalogConditionsTests(unittest.TestCase):
    def test_optional_blank_is_not_listed_not_unknown(self):
        h = fixture({'product_name':'sample','eligible_member':None,'special_condition':'  ','additional_note':'미기재'})
        r = fields(h)
        for name in ('eligible_member','special_condition','principal_limit_krw'):
            self.assertEqual(r[name]['status'],'not_listed')
        self.assertEqual(unresolved_eligibility(h),[])
        self.assertNotIn('evidence_ref',r['eligible_member'])
        self.assertEqual(public_review_checks(h,'max_rate'),[])
        self.assertFalse(rate_caveat(h))

    def test_explicit_negative_and_code_are_kept(self):
        h=fixture({'product_name':'sample','eligible_member':'가입 대상 제한 없음.','special_condition':'우대조건 없음','join_restriction_code':'1'})
        r=fields(h)
        self.assertEqual(r['eligible_member']['status'],'no_restriction')
        self.assertEqual(r['special_condition']['status'],'no_preferential_condition')
        self.assertIn(r['eligible_member']['evidence_ref'],h['evidence_refs'])
        self.assertEqual(r['join_restriction_code']['status'],'no_restriction')
        self.assertFalse(rate_caveat(h))

    def test_blank_and_explicit_unknown_remain_distinct(self):
        h=fixture({'product_name':'sample','eligible_member':'미확인','special_condition':'확인 필요'})
        self.assertEqual(fields(h)['eligible_member']['status'],'unknown')
        self.assertEqual(fields(h)['special_condition']['status'],'unknown')
        self.assertIn('가입 대상 확인 필요',unresolved_eligibility(h))
        self.assertTrue(rate_caveat(h))

    def test_preview_or_failed_detail_is_not_assessed(self):
        h=fixture({'product_name':'sample'},detail=False)
        self.assertNotIn(KEY,h['key_attributes'])
        self.assertIsNone(unresolved_eligibility(h))
        self.assertIsNone(catalog_presentation(h))

    def test_restriction_code_conflict_is_not_no_restriction(self):
        h=fixture({'product_name':'sample','eligible_member':'누구나 가입 가능','join_restriction_code':'3'})
        self.assertEqual(fields(h)['eligible_member']['status'],'ambiguous')
        self.assertTrue(unresolved_eligibility(h))

    def test_restriction_code_with_missing_member_is_real_unknown(self):
        h=fixture({'product_name':'sample','join_restriction_code':2})
        self.assertEqual(fields(h)['eligible_member']['status'],'not_listed')
        self.assertTrue(fields(h)['join_restriction_code']['unresolved'])
        self.assertTrue(unresolved_eligibility(h))
        self.assertNotIn('별도 가입 제한 기재 없음',public_condition_summary(h))

    def test_mixed_negative_with_exception_is_disclosed(self):
        h=fixture({'product_name':'sample','eligible_member':'가입 제한 없음. 단, 신규 고객만 가입 가능','special_condition':'우대조건 없음 또는 우대 있음'})
        self.assertEqual(fields(h)['eligible_member']['status'],'disclosed')
        self.assertEqual(fields(h)['special_condition']['status'],'disclosed')
        self.assertTrue(public_review_checks(h,'max_rate'))

    def test_explicit_no_limit_separate_from_missing_limit(self):
        h=fixture({'product_name':'sample','additional_note':'예치 한도 없음'})
        self.assertEqual(fields(h)['principal_limit_krw']['status'],'no_limit')
        self.assertEqual(fields(h)['additional_note']['status'],'no_limit')
        self.assertNotIn('principal_limit_krw',h['key_attributes'])  # not an invented numeric limit
        self.assertEqual(grounded_review_checks(h,[{'condition':'한도 확인 필요','evidence_ref':'source:additional_note'}]),[])

    def test_numeric_limit_preserved(self):
        h=fixture({'product_name':'sample','additional_note':'최대 가입금액 100만원'},limit=1000000)
        self.assertEqual(fields(h)['principal_limit_krw']['status'],'disclosed')
        self.assertEqual(h['key_attributes']['principal_limit_krw']['value'],1000000)

    def test_non_numeric_but_real_limit_not_absent(self):
        h=fixture({'product_name':'sample','additional_note':'예치 한도는 가입 채널별 상이'})
        self.assertEqual(fields(h)['principal_limit_krw']['status'],'disclosed')

    def test_unknown_note_does_not_become_no_limit(self):
        h=fixture({'product_name':'sample','additional_note':'미확인'})
        self.assertEqual(fields(h)['principal_limit_krw']['status'],'unknown')

    def test_policy_age_flag_and_income_no_limit(self):
        h=fixture({'name':'sample','age_limit_flag':'N','min_age':0,'max_age':99,
                   'income_condition_note':'소득 제한 없음','regions':[]},domain='policy',category='youth_policy')
        self.assertEqual(fields(h)['age_limit_flag']['status'],'no_restriction')
        self.assertEqual(fields(h)['income_condition_note']['status'],'no_restriction')
        self.assertEqual(fields(h)['region_codes']['status'],'not_listed')
        self.assertEqual(unresolved_eligibility(h),[])

    def test_policy_age_true_missing_bounds_and_contradiction(self):
        for data,expected in [({'min_age':None,'max_age':None},'unknown'),({'min_age':35,'max_age':19},'ambiguous')]:
            h=fixture({'name':'sample','age_limit_flag':'Y','regions':[],**data},domain='policy',category='youth_policy')
            self.assertEqual(fields(h)['age_limit_flag']['status'],expected)
            self.assertTrue(unresolved_eligibility(h))

    def test_region_applies_to_not_automatic_residency_requirement(self):
        h=fixture({'name':'sample','regions':['11'],'age_limit_flag':'N'},domain='policy',category='youth_policy')
        self.assertEqual(fields(h)['region_codes']['scope'],'applicability')
        self.assertEqual(unresolved_eligibility(h),[])

    def test_drop_generic_and_absent_condition_checks(self):
        h=fixture({'product_name':'sample','eligible_member':'누구나','special_condition':'없음','additional_note':'없음'})
        checks=[{'condition':'개인 자격 확인 필요','evidence_ref':'name'},
                {'condition':'우대조건 확인 필요','evidence_ref':'source:special_condition'},
                {'condition':'기타조건 확인 필요','evidence_ref':'source:additional_note'}]
        self.assertEqual(grounded_review_checks(h,checks),[])

    def test_keep_real_condition_and_dedup(self):
        h=fixture({'product_name':'sample','eligible_member':'직장인 대상','special_condition':'급여이체 우대'})
        check={'condition':'직장인 여부','evidence_ref':'source:eligible_member'}
        self.assertEqual(grounded_review_checks(h,[check,check]),[check])
        self.assertEqual(len(public_review_checks(h,'max_rate')),2)
        self.assertEqual(len(public_review_checks(h,'base_rate')),1)

    def test_fast_path_note_text_survives_projection(self):
        h=fixture({'product_name':'sample','additional_note':'가입 대상은 기존 고객에 한함'})
        h['key_attributes'].pop('additional_note')  # same as review_hits projection
        self.assertEqual(len(public_review_checks(h,'base_rate')),1)

    def test_higher_max_rate_still_needs_rate_caveat(self):
        h=fixture({'product_name':'sample','special_condition':'없음'},base=3.5,maximum=4.21)
        self.assertTrue(rate_caveat(h))

    def test_presentation_keeps_eligibility_and_availability_separate(self):
        h=fixture({'product_name':'sample','eligible_member':'제한 없음','special_condition':'없음'},availability='unknown')
        a=catalog_presentation(h)
        self.assertEqual(a['eligibility_status'],'eligible')
        self.assertEqual(a['availability_status'],'unknown')
        self.assertTrue(a['complete'])
        self.assertFalse(a['preferential_rate_caveat'])
        self.assertNotIn('확인 필요',public_condition_summary(h))
        self.assertIn('별도 우대조건 없음',public_condition_summary(h))

    def test_forged_or_malformed_assessment_not_accepted(self):
        h=fixture({'product_name':'sample','eligible_member':'누구나'})
        fields(h)['eligible_member']['evidence_ref']='invented'
        self.assertIsNone(catalog_records(h))

    def test_explicit_no_condition_requires_field_evidence(self):
        h=fixture({'product_name':'sample','special_condition':'없음'})
        fields(h)['special_condition'].pop('evidence_ref')
        self.assertIsNone(catalog_records(h))

    def test_explicit_text_check_kept_on_card(self):
        h=fixture({'product_name':'sample','eligible_member':'직장인만 가입 가능'})
        h['eligibility']['status']='needs_check'
        h['eligibility']['text_review_checks']=[{'condition':'직장인 여부','evidence_ref':'source:eligible_member'}]
        r={c['field']:c for c in catalog_presentation(h)['conditions'] if 'field' in c}
        self.assertEqual(r['eligible_member']['status'],'needs_check')
        self.assertFalse(catalog_presentation(h)['complete'])


if __name__ == '__main__':
    unittest.main()
