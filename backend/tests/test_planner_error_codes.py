"""검색 planner 실패 사유가 재시도 프롬프트와 실행 결과에 구체 코드로 남는지 확인한다."""
import json
from copy import deepcopy

import pytest

from agent.contracts.search_spec import delegate_spec
from agent.node_agents.financial_product_agent.financial_product_agent_main import build_financial_product_agent
from agent.node_agents.search.engine import FACT_LIMIT
from agent.node_agents.search.planner import (
    PlanContractIssue, _standalone_spec_schema, _target_quoted_names, _validate_auto_plan, quoted_names,
)


def _response(spec, profile=None):
    plan = {'search_specs': [spec], 'supplied_profile': profile or {}, 'clarification': ''}
    return {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'build_search_plan', 'arguments': json.dumps(plan, ensure_ascii=False)}]}


def test_retrieval_contract_violation_keeps_its_specific_code():
    # 대상 없는 추천 모드의 exact 전략은 검색 계약 위반이다. 예전에는 SEARCH_SPEC_INVALID로 뭉개져 재시도 프롬프트가 원인을 알 수 없었다.
    spec = {'mode': 'recommendations', 'product_types': ['savings'],
            'retrieval': {'strategy': 'exact', 'purpose': 'qualification', 'temporal_scope': 'current'}}
    with pytest.raises(PlanContractIssue) as exc:
        _validate_auto_plan('product', _response(spec), {})
    assert str(exc.value).startswith('SEARCH_RETRIEVAL_')


def test_named_targets_planned_as_recommendations_become_facts():
    # P-026 "청포도 청년적금이랑 애큐온 청년플랜적금 중에 어디가 나아요?" — 이름 지정 비교는 사실 조회다.
    spec = {'mode': 'recommendations', 'product_types': ['savings'],
            'targets': [{'kind': 'product_name', 'name': '청포도 청년적금'}, {'kind': 'product_name', 'name': '애큐온 청년플랜적금'}],
            'filters': [{'field': 'term_months', 'op': 'eq', 'value': 6}], 'sort': [{'field': 'max_rate', 'direction': 'desc'}],
            'review_focus': ['6개월 납입 기준 금리 비교'], 'requested_limit': 2,
            'retrieval': {'strategy': 'exact', 'purpose': 'recommendation', 'temporal_scope': 'current'}}
    repairs = []
    out = _validate_auto_plan('product', _response(spec), {}, repairs)['search_specs'][0]
    assert out['mode'] == 'facts' and out['targets'] == spec['targets']
    assert not any(k in out for k in ('filters', 'sort', 'requested_limit', 'product_types'))
    assert {'rate_options', 'eligible_member'} <= set(out['fact_fields'])
    assert out['review_focus'] == spec['review_focus']
    assert out['retrieval']['strategy'] == 'exact' and 'purpose' not in out['retrieval']
    assert repairs == ['PLAN_REPAIRED:NAMED_TARGET_TO_FACTS']


@pytest.mark.parametrize('mode,retrieval', [
    # P-022: 정확 조회에 상품명·질문 항목을 키워드로 덧붙임
    ('facts', {'strategy': 'exact', 'purpose': 'qualification', 'keywords': {'required': ['NH1934월복리적금', '가입 대상']}}),
    # P-024: 이름 지정 대상을 키워드 검색 + 추천 모드로 계획
    ('recommendations', {'strategy': 'keyword', 'purpose': 'qualification', 'keywords': {'required': ['NH1934월복리적금']}}),
])
def test_named_targets_drop_keywords_and_stay_exact(mode, retrieval):
    spec = {'mode': mode, 'targets': [{'kind': 'product_name', 'name': 'NH1934월복리적금'}], 'retrieval': retrieval}
    if mode == 'facts': spec['fact_fields'] = ['eligible_member']
    else: spec['product_types'] = ['savings']
    repairs = []
    out = _validate_auto_plan('product', _response(spec), {}, repairs)['search_specs'][0]
    assert out['mode'] == 'facts' and out['retrieval']['strategy'] == 'exact' and 'keywords' not in out['retrieval']
    assert 'PLAN_REPAIRED:NAMED_TARGET_LEXICAL_DROPPED' in repairs


def test_verified_id_targets_are_not_repaired():
    # 사용자·Supervisor가 준 ID 지정은 해석 대상이 아니므로 바로잡지 않고 계약 오류로 남긴다.
    spec = {'mode': 'recommendations', 'product_types': ['savings'],
            'targets': [{'kind': 'product_id', 'id': 'fss:saving:0010001:WR0001F'}],
            'retrieval': {'strategy': 'exact', 'temporal_scope': 'current'}}
    with pytest.raises(PlanContractIssue):
        _validate_auto_plan('product', _response(spec), {})


def test_retrieval_schema_offers_only_the_domain_strategies():
    product = _standalone_spec_schema('product')['properties']['retrieval']['properties']
    policy = _standalone_spec_schema('policy')['properties']['retrieval']['properties']
    assert not {'semantic', 'hybrid', 'graph'} & set(product['strategy']['enum']) and 'target_regions' not in product
    assert 'structured' not in policy['strategy']['enum'] and 'target_regions' in policy
    assert {'semantic', 'hybrid', 'graph', 'keyword'} <= set(policy['strategy']['enum'])


@pytest.mark.parametrize('retrieval', [
    # P-010: 목적 질문("결혼 자금")을 의미 검색으로 계획 — 검색어는 상품명이 아니다
    {'strategy': 'semantic', 'purpose': 'recommendation', 'keywords': {'preferred': ['결혼 자금 마련', '36개월 적금']}},
    # P-047: 전세 지역을 상품 검색의 지역 조건으로 계획
    {'strategy': 'structured', 'purpose': 'recommendation', 'target_regions': ['서울']},
])
def test_policy_only_retrieval_in_product_plan_falls_back_to_auto(retrieval):
    spec = {'mode': 'recommendations', 'product_types': ['savings'],
            'filters': [{'field': 'term_months', 'op': 'eq', 'value': 36}], 'retrieval': retrieval}
    repairs = []
    out = _validate_auto_plan('product', _response(spec), {}, repairs)['search_specs'][0]
    assert out['filters'] == spec['filters']
    assert 'keywords' not in out['retrieval'] and 'target_regions' not in out['retrieval']
    assert out['retrieval']['strategy'] in {'auto', 'structured'}
    assert repairs == ['PLAN_REPAIRED:POLICY_RETRIEVAL_IN_PRODUCT']


def test_policy_plan_keeps_its_semantic_retrieval():
    spec = {'mode': 'recommendations', 'semantic_query': '서울 청년 월세 지원',
            'retrieval': {'strategy': 'hybrid', 'target_regions': ['서울']}}
    repairs = []
    out = _validate_auto_plan('policy', _response(spec), {}, repairs)['search_specs'][0]
    assert out['retrieval']['strategy'] == 'hybrid' and out['retrieval']['target_regions'] == ['서울'] and repairs == []


def test_policy_semantic_with_region_becomes_hybrid():
    # Y-018: "의미로 찾되 관악구 정책" — 의미 검색 + 지역은 hybrid다.
    spec = {'mode': 'recommendations', 'semantic_query': '관악구 대학 졸업 청년 취업 준비 지원 정책',
            'retrieval': {'strategy': 'semantic', 'purpose': 'recommendation', 'target_regions': ['서울특별시 관악구']}}
    repairs = []
    out = _validate_auto_plan('policy', _response(spec), {}, repairs)['search_specs'][0]
    assert out['retrieval']['strategy'] == 'hybrid' and out['retrieval']['target_regions'] == ['서울특별시 관악구']
    assert out['semantic_query'] == spec['semantic_query']
    assert repairs == ['PLAN_REPAIRED:SEMANTIC_WITH_LEXICAL_TO_HYBRID']


def test_policy_semantic_without_region_is_unchanged():
    spec = {'mode': 'recommendations', 'semantic_query': '청년 창업 지원', 'retrieval': {'strategy': 'semantic'}}
    repairs = []
    out = _validate_auto_plan('policy', _response(spec), {}, repairs)['search_specs'][0]
    assert out['retrieval']['strategy'] == 'semantic' and repairs == []


def test_named_policy_in_mixed_mode_becomes_facts():
    # Y-029: "'부산 청년 중개보수 및 이사비 지원' 신청할 수 있어요?" — 이름 지정 자격 확인은 사실 조회다.
    spec = {'mode': 'mixed', 'targets': [{'kind': 'policy_name', 'name': '부산 청년 중개보수 및 이사비 지원'}],
            'fact_fields': ['policy_name', 'eligibility_conditions'], 'semantic_query': '부산 청년 이사비 지원',
            'review_focus': ['사하구 거주자의 거주요건 충족 여부'],
            'retrieval': {'strategy': 'exact', 'purpose': 'qualification', 'temporal_scope': 'current',
                          'target_regions': ['부산광역시', '부산광역시 사하구']}}
    repairs = []
    out = _validate_auto_plan('policy', _response(spec), {}, repairs)['search_specs'][0]
    assert out['mode'] == 'facts' and out['targets'] == spec['targets'] and 'semantic_query' not in out
    assert {'policy_name', 'eligibility_conditions', 'application_status'} <= set(out['fact_fields'])
    assert out['retrieval']['strategy'] == 'exact' and 'target_regions' not in out['retrieval']
    assert repairs == ['PLAN_REPAIRED:NAMED_TARGET_TO_FACTS', 'PLAN_REPAIRED:NAMED_TARGET_LEXICAL_DROPPED']


@pytest.mark.parametrize('domain,extra', [
    # 이름 지정 사실 조회에 상품 종류·필터를 덧붙여 SEARCH_SPEC_FACTS_ONLY로 반복 실패
    ('product', {'product_types': ['savings'], 'filters': [{'field': 'term_months', 'op': 'eq', 'value': 12}]}),
    # 정책 사실 조회에 의미 검색어를 덧붙임
    ('policy', {'semantic_query': '청년 재무상담 지원'}),
])
def test_named_facts_plan_drops_recommendation_fields(domain, extra):
    kind = 'product_name' if domain == 'product' else 'policy_name'
    spec = {'mode': 'facts', 'targets': [{'kind': kind, 'name': '이름 지정 대상'}], 'fact_fields': [f'{domain}_name'], **extra}
    repairs = []
    out = _validate_auto_plan(domain, _response(spec), {}, repairs)['search_specs'][0]
    assert out['mode'] == 'facts' and out['targets'] == spec['targets']
    assert not set(extra) & set(out)
    assert repairs == ['PLAN_REPAIRED:NAMED_TARGET_FACTS_EXTRA_DROPPED']


def test_named_target_with_unknown_mode_becomes_facts():
    # 허용 목록 밖의 모드(SEARCH_SPEC_INVALID_MODE)도 이름 지정 대상이면 사실 조회다.
    spec = {'mode': 'eligibility', 'targets': [{'kind': 'policy_name', 'name': '청년드림은행'}], 'fact_fields': ['policy_name']}
    repairs = []
    out = _validate_auto_plan('policy', _response(spec), {}, repairs)['search_specs'][0]
    assert out['mode'] == 'facts' and {'policy_name', 'application_status'} <= set(out['fact_fields'])
    assert repairs == ['PLAN_REPAIRED:NAMED_TARGET_TO_FACTS']


def test_unknown_mode_without_named_target_still_fails():
    spec = {'mode': 'eligibility', 'semantic_query': '청년 재무상담'}
    with pytest.raises(PlanContractIssue):
        _validate_auto_plan('policy', _response(spec), {})


def test_amount_limit_equality_becomes_a_bound():
    # P-004: "매달 10만 원씩 넣으려면"을 월 납입 한도 = 10만 원으로 계획해 0건이 됐다.
    spec = {'mode': 'recommendations', 'product_types': ['savings'], 'filters': [
        {'field': 'monthly_limit_krw', 'op': 'eq', 'value': 100000},
        {'field': 'min_subscription_amount_krw', 'op': 'eq', 'value': 100000},
        {'field': 'term_months', 'op': 'eq', 'value': 6}]}
    repairs = []
    out = _validate_auto_plan('product', _response(spec), {}, repairs)['search_specs'][0]
    assert [(f['field'], f['op']) for f in out['filters']] == [
        ('monthly_limit_krw', 'gte'), ('min_subscription_amount_krw', 'lte'), ('term_months', 'eq')]
    assert repairs == ['PLAN_REPAIRED:AMOUNT_LIMIT_EQ_TO_BOUND']


def test_reversed_amount_limit_bound_is_flipped():
    # P-017: "월 50 안쪽으로"를 월 납입 한도 ≤ 50만 원으로 계획해 한도 미기재 상품이 모두 미확인, 0건이 됐다.
    spec = {'mode': 'recommendations', 'product_types': ['savings'], 'filters': [
        {'field': 'monthly_limit_krw', 'op': 'lte', 'value': 500000},
        {'field': 'min_subscription_amount_krw', 'op': 'gte', 'value': 500000},
        {'field': 'term_months', 'op': 'lte', 'value': 24}]}
    repairs = []
    out = _validate_auto_plan('product', _response(spec), {}, repairs)['search_specs'][0]
    assert [(f['field'], f['op']) for f in out['filters']] == [
        ('monthly_limit_krw', 'gte'), ('min_subscription_amount_krw', 'lte'), ('term_months', 'lte')]
    assert repairs == ['PLAN_REPAIRED:AMOUNT_LIMIT_REVERSED_BOUND']


def test_amount_limit_range_is_left_as_written():
    spec = {'mode': 'recommendations', 'product_types': ['savings'], 'filters': [
        {'field': 'monthly_limit_krw', 'op': 'gte', 'value': 100000},
        {'field': 'monthly_limit_krw', 'op': 'lte', 'value': 500000}]}
    repairs = []
    out = _validate_auto_plan('product', _response(spec), {}, repairs)['search_specs'][0]
    assert [f['op'] for f in out['filters']] == ['gte', 'lte'] and repairs == []


def test_invalid_benefit_type_is_dropped_and_the_rest_of_the_plan_is_kept():
    # Y-010: 혜택 유형 하나가 허용 목록 밖이라 계획 전체가 SEARCH_SPEC_INVALID_BENEFIT로 실패했다.
    spec = {'mode': 'recommendations', 'semantic_query': '청년 이자 지원',
            'review_focus': ['기혼'],
            'review_constraints': [
                {'kind': 'require_benefit_type', 'value': '금리 지원', 'required': True},
                {'kind': 'exclude_benefit_type', 'value': 'tax_benefit', 'required': False},
                {'kind': 'join_condition', 'value': '직장인', 'required': True}]}
    repairs = []
    out = _validate_auto_plan('policy', _response(spec), {}, repairs)['search_specs'][0]
    assert out['semantic_query'] == '청년 이자 지원'
    assert [(c['kind'], c['value']) for c in out['review_constraints']] == [
        ('exclude_benefit_type', 'tax_benefit'), ('join_condition', '직장인')]
    assert out['review_focus'] == ['기혼', '원하는 혜택: 금리 지원']
    assert repairs == ['PLAN_REPAIRED:INVALID_BENEFIT_TYPE_DROPPED']


def test_valid_or_aliased_benefit_types_are_not_repaired():
    spec = {'mode': 'recommendations', 'semantic_query': '청년 이자 지원', 'review_constraints': [
        {'kind': 'require_benefit_type', 'value': 'interest_support', 'required': True}]}
    repairs = []
    out = _validate_auto_plan('policy', _response(spec), {}, repairs)['search_specs'][0]
    assert out['review_constraints'][0]['value'] == 'interest_subsidy' and 'review_focus' not in out
    assert repairs == []


def test_only_invalid_benefit_type_leaves_no_empty_constraint_list():
    spec = {'mode': 'recommendations', 'semantic_query': '청년 지원', 'review_constraints': [
        {'kind': 'exclude_benefit_type', 'value': '대출', 'required': True}]}
    out = _validate_auto_plan('policy', _response(spec), {}, [])['search_specs'][0]
    assert 'review_constraints' not in out and out['review_focus'] == ['제외할 혜택: 대출']


@pytest.mark.parametrize('text, names', [
    ("'청년 희망옷장'을 신청할 수 있어요?", ['청년 희망옷장']),
    ('“청년드림은행(청년재무상담소)”과 「청년  월세」', ['청년드림은행(청년재무상담소)', '청년 월세']),
    ("I'm 25 and it's my first job", []),
    ("'123' 원", []),
])
def test_quoted_names_are_names_not_contractions_or_numbers(text, names):
    assert quoted_names(text) == names


def test_quoted_name_without_target_becomes_named_facts_lookup():
    specs = [{'mode': 'recommendations', 'semantic_query': '청년 월세 지원', 'requested_limit': 3},
             {'mode': 'recommendations', 'semantic_query': '신혼부부 주거 지원'}]
    repairs = []
    out = _target_quoted_names('policy', "28살 직장인이에요. '청년 월세지원' 신청할 수 있어요?", None, specs, repairs)
    assert out[0]['mode'] == 'facts' and out[0]['targets'] == [{'kind': 'policy_name', 'name': '청년 월세지원'}]
    assert 'semantic_query' not in out[0] and 'requested_limit' not in out[0]
    assert out[1] == specs[1] and repairs == ['PLAN_REPAIRED:QUOTED_NAME_TO_TARGET']


@pytest.mark.parametrize('request_, specs', [
    ({'mode': 'recommendations'}, [{'mode': 'recommendations', 'semantic_query': '청년 월세'}]),   # Supervisor가 모드를 정함
    (None, [{'mode': 'facts', 'targets': [{'kind': 'policy_name', 'name': '청년 월세'}],
             'fact_fields': ['benefits']}]),                                                   # 이미 대상이 있음
])
def test_quoted_name_repair_keeps_given_mode_and_existing_targets(request_, specs):
    repairs = []
    assert _target_quoted_names('policy', "'청년 월세지원' 알려줘", request_, specs, repairs) == specs
    assert repairs == []


class _RepairingPlanner:
    def __call__(self, domain, question, **kwargs):
        return {'search_specs': [{'mode': 'facts', 'targets': [{'kind': 'product_name', 'name': 'NH1934월복리적금'}],
                                  'fact_fields': ['eligible_member']}],
                'supplied_profile': {}, 'clarification': '', 'repairs': ['PLAN_REPAIRED:NAMED_TARGET_TO_FACTS']}


def test_plan_reports_repairs_separately_from_errors():
    agent = build_financial_product_agent(lambda req: [], selector=lambda c: {}, planner=_RepairingPlanner())
    plan = agent.plan(_unmoded_payload())
    assert plan['source'] == 'agent_model' and plan['errors'] == []
    assert plan['repairs'] == ['PLAN_REPAIRED:NAMED_TARGET_TO_FACTS']


POLICY_SPEC = {'mode': 'recommendations', 'semantic_query': '연수구 청년 창업 지원 정책'}
PROPS = {'basic_profile.age': {}, 'basic_profile.employment_status': {}, 'basic_profile.region_sido': {}}


@pytest.mark.parametrize('profile', [
    {'basic_profile': {'age': 30, 'employment_status': '직장인', 'region_sido': '인천광역시'}},   # 중첩 + 허용되지 않는 값
    {'basic_profile.age': 30, 'basic_profile.employment_status': '직장인', 'basic_profile.region_sido': '인천광역시'},
    {'basic_profile.age': 30, 'basic_profile.region_sido': '인천광역시', 'basic_profile.nickname': 'x'},  # 허용되지 않는 필드
])
def test_invalid_supplied_profile_fields_are_dropped_without_discarding_the_plan(profile):
    # supplied_profile은 invoke가 쓰지 않는 콘솔 전용 값이다. 필드 하나 때문에 검색 계획 전체를 버리지 않는다.
    out = _validate_auto_plan('policy', _response(POLICY_SPEC, profile), PROPS)
    assert out['search_specs'][0]['semantic_query'] == POLICY_SPEC['semantic_query']
    assert out['supplied_profile']['basic_profile'].get('age') == 30
    assert out['supplied_profile']['basic_profile'].get('region_sido') == '인천광역시'
    assert 'employment_status' not in out['supplied_profile']['basic_profile']


def test_valid_employment_status_is_kept():
    profile = {'basic_profile.employment_status': 'employed'}
    out = _validate_auto_plan('policy', _response(POLICY_SPEC, profile), PROPS)
    assert out['supplied_profile']['basic_profile']['employment_status'] == 'employed'


class _Planner:
    def __init__(self, error):
        self.error = error

    def __call__(self, domain, question, **kwargs):
        raise ValueError(self.error)


def _payload():
    spec = delegate_spec('product', {'mode': 'recommendations', 'product_types': ['savings']})
    return {'task_id': 't', 'run_id': 'r', 'plan_revision': 1, 'scenario_id': None, 'objective': '적금 추천',
            'user_query': '적금 추천', 'profile_view': {'basic_profile': {}, 'financial_profile': {}},
            'search_spec': spec, 'candidate_limit': 3, 'fact_limit': deepcopy(FACT_LIMIT)}


def _unmoded_payload():
    # Supervisor가 목적(mode)을 정하지 않은 단독 질문: 계획의 facts 모드가 그대로 쓰인다.
    return {**_payload(), 'search_spec': {'planning': 'agent'}, 'objective': 'NH1934월복리적금 가입할 수 있어요?',
            'user_query': 'NH1934월복리적금 가입할 수 있어요?'}


@pytest.mark.parametrize('error,expected', [
    ('PLAN_CONTRACT_INVALID:SEARCH_RETRIEVAL_EXACT_TARGET_REQUIRED', 'PLAN_CONTRACT_INVALID:SEARCH_RETRIEVAL_EXACT_TARGET_REQUIRED'),
    ('PLAN_OPENAI_HTTP_429', 'PLAN_OPENAI_HTTP_429'),
    ('PLAN_CONTRACT_INVALID:free text <b>', 'PLAN_CONTRACT_INVALID'),
    ('unexpected', 'PLAN_FAILED'),
])
def test_plan_errors_keep_fixed_detail_codes_only(error, expected):
    agent = build_financial_product_agent(lambda req: [], selector=lambda c: {}, planner=_Planner(error))
    assert agent.plan(_payload())['errors'] == [expected]


def test_review_instruction_is_not_a_required_policy_condition():
    from agent.node_agents.search.planner import _repair_known_slips
    ask = {'kind': 'contract_condition', 'value': '매달 45만원씩 24개월 적립을 고려하는 청년에게 적합한 정책인지 확인', 'required': True}
    real = {'kind': 'contract_condition', 'value': '대출이 아닌 지원금', 'required': True}
    repairs = []
    spec = _repair_known_slips('policy', {'mode': 'recommendations', 'review_constraints': [ask, real]}, repairs)
    assert spec['review_constraints'] == [real]
    assert spec['review_focus'] == [ask['value']]
    assert repairs == ['PLAN_REPAIRED:REVIEW_INSTRUCTION_MOVED']
    untouched = {'mode': 'recommendations', 'review_constraints': [ask]}
    assert _repair_known_slips('product', untouched, []) == untouched
