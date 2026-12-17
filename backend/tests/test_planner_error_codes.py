"""검색 planner 실패 사유가 재시도 프롬프트와 실행 결과에 구체 코드로 남는지 확인한다."""
import json
from copy import deepcopy

import pytest

from agent.contracts.search_spec import delegate_spec
from agent.node_agents.financial_product_agent.financial_product_agent_main import build_financial_product_agent
from agent.node_agents.search.engine import FACT_LIMIT
from agent.node_agents.search.planner import PlanContractIssue, _validate_auto_plan


def _response(spec):
    plan = {'search_specs': [spec], 'supplied_profile': {}, 'clarification': ''}
    return {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'build_search_plan', 'arguments': json.dumps(plan, ensure_ascii=False)}]}


def test_retrieval_contract_violation_keeps_its_specific_code():
    # 추천 모드에서 exact 전략은 검색 계약 위반이다. 예전에는 SEARCH_SPEC_INVALID로 뭉개져 재시도 프롬프트가 원인을 알 수 없었다.
    spec = {'mode': 'recommendations', 'product_types': ['savings'],
            'targets': [{'kind': 'product_name', 'name': 'IBK중기근로자우대적금'}],
            'retrieval': {'strategy': 'exact', 'purpose': 'qualification', 'temporal_scope': 'current'}}
    with pytest.raises(PlanContractIssue) as exc:
        _validate_auto_plan('product', _response(spec), {})
    assert str(exc.value).startswith('SEARCH_RETRIEVAL_')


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


@pytest.mark.parametrize('error,expected', [
    ('PLAN_CONTRACT_INVALID:SEARCH_RETRIEVAL_EXACT_TARGET_REQUIRED', 'PLAN_CONTRACT_INVALID:SEARCH_RETRIEVAL_EXACT_TARGET_REQUIRED'),
    ('PLAN_OPENAI_HTTP_429', 'PLAN_OPENAI_HTTP_429'),
    ('PLAN_CONTRACT_INVALID:free text <b>', 'PLAN_CONTRACT_INVALID'),
    ('unexpected', 'PLAN_FAILED'),
])
def test_plan_errors_keep_fixed_detail_codes_only(error, expected):
    agent = build_financial_product_agent(lambda req: [], selector=lambda c: {}, planner=_Planner(error))
    assert agent.plan(_payload())['errors'] == [expected]
