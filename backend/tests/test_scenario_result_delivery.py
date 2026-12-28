"""Scenario x candidate results keep their owner from the fan-out to the answer."""
import re
from copy import deepcopy
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.graph.execution_policy import ExecutionBudget
from agent.graph.workflow import AgentBinding, build_workflow
from agent.node_agents.final_advice_agent.contracts import AdviceContractError
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.final_advice_agent.tools.metric_display import METRIC_LABELS
from agent.node_agents.final_advice_agent.tools.result_owners import validate_heading_owner, validate_result_owners
from agent.node_agents.fund_agent import run_calculations
from agent.node_agents.fund_agent.fund_agent_main import build_finance_bindings
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.supervisor import Supervisor
from agent.supervisor.candidate_budget import FACT_LIMIT
from agent.supervisor.engine.execution.scenario_options import Option, _expected_tasks
from agent.supervisor.planning.tasks.lookup_catalog import parse_lookup
from agent.supervisor.runtime import make_input
from agent.supervisor.tools.ports import SupervisorPorts
from api.consultation_followup_final import prepare_turn
from api.consultation_sessions import ConsultationSessions
from tests.test_prepared_template_routes import SWITCH_TOTAL, _hit, no_model

MONTHLY = {None: 100_000, 'small': 100_000, 'large': 300_000}
LABELS = {'small': '소액 저축', 'large': '고액 저축'}


class NoFundModel:
    def bind_tools(self, *args, **kwargs):
        raise AssertionError('the calculation is server-owned here')


class Advice(ReplayModel):
    """Writes one section from the references it was really given."""

    def __init__(self, write):
        super().__init__()
        self.write = write

    def invoke(self, context, config=None):
        self.calls += 1
        self.context = deepcopy(context)
        title, body, refs = self.write([r for r in context['references']
                                        if r['kind'] == 'M' and r['name'] == 'net_maturity_krw'])
        return {'summary': '확인된 만기액을 정리했습니다.', 'warnings': [],
                'sections': [{'title': title, 'body': body, 'refs': refs}]}


def savings(i):
    option = {'rate_option_id': f'p{i}:12', 'term_months': 12, 'base_rate': 3.0 + i / 2,
              'base_rate_basis': 'advertised_base_rate', 'rate_type_code': 'S', 'saving_type_code': 'S'}
    return product_hit({'id': f'p{i}', 'name': f'적금상품{"가나다"[i]}', 'kind': 'savings', 'institution_id': 'bank',
                        'disclosure': {'disclosure_id': f'd{i}', 'disclosure_month': '202612',
                                       'disclosure_start_date': '2026-01-01', 'disclosure_end_date': '2099-12-31'},
                        'options': [option]}, date.today().isoformat())


def fan_out(advice, scenarios=(None,), limit=2):
    """scenario x candidate: one search per branch, one calculation per product."""
    agents = build_finance_bindings(
        model=NoFundModel(),
        product_searcher=lambda _: {'outcome': 'found', 'hits': [savings(i) for i in range(3)], 'facts': [], 'warnings': []},
        product_selector=lambda c: {'mode': 'recommendations', 'needed_fields': [], 'selected': [
            {'source_id': h['source_id'], 'reason': '공시 조건 확인'} for h in c['hits'][:limit]]})

    def fund(payload, config):
        scope = payload['candidate_scope']
        ref = f"{scope['source_task_id']}/{scope['source_run_id']}/{scope['candidate_id']}"
        return run_calculations(payload, [{'name': 'calculate_savings_maturity', 'alias': 'interest', 'arguments': {
            'candidate_terms': {'candidate_ref': ref, 'kind': 'savings', 'rate_option_id': scope['rate_option_id'],
                                'rate_basis': 'base_rate', 'monthly_contribution_krw': MONTHLY[payload['scenario_id']],
                                'contribution_timing': 'beginning', 'tax_rate_pct': 15.4}}}], trusted=True)

    agents['fund'] = AgentBinding(prepare=agents['fund'].prepare, invoke=fund)
    tasks = []
    for sid in scenarios:
        tasks += [{'task_id': f'find_{sid}', 'agent': 'product', 'objective': '적금 후보 조회', 'depends_on': [], 'scenario_id': sid,
                   'search_spec': {'mode': 'recommendations', 'product_types': ['savings'], 'requested_limit': limit}},
                  {'task_id': f'calc_{sid}', 'agent': 'fund', 'objective': '후보별 만기 계산', 'depends_on': [f'find_{sid}'],
                   'scenario_id': sid, 'candidate_source_task_id': f'find_{sid}'}]
    branches = [{'id': s, 'label': LABELS[s], 'overrides': {}, 'assumptions': {'horizon_months': 12}} for s in scenarios if s]
    decision = {'kind': 'submit_plan', 'reason': 'test', 'execution_plan': {'tasks': tasks},
                'intent': {'purpose': '적금 비교', 'operation': 'compare' if branches else 'new', 'supplied_values': {},
                           'analysis_mode': 'strategy_compare' if branches else None, 'profile_update_status': 'not_needed'},
                **({'scenario_state': {'scenarios': branches}} if branches else {})}
    graph = build_workflow(configured_supervisor_factory=lambda _: Supervisor(decide=lambda _: deepcopy(decision)),
                           agents=agents, complete=True, fixed_plan_retries=True, advice_model=advice)
    result = graph.invoke(make_input(None, '적금 만기액을 비교해줘'), {'recursion_limit': 128, 'configurable': {
        'execution_budget': ExecutionBudget(seconds=120, max_calls=18, terminal_seconds=15, terminal_calls=1)}})
    return result['workflow_report']


def money(report, name=None):
    """{owner line: maturity} pairs exactly as the reader sees them."""
    return [(line, re.findall(r'세후 만기액 ([\d,]+)원', line)) for line in report['response']['answer'].splitlines()
            if '세후 만기액' in line and (name is None or name in line)]


# --- a sentence about one strategy or product cites its own result -------

def product_draft(swap, title='후보별 만기액'):
    def write(metrics):
        ids = [m['calculation_candidate_keys'][0] for m in metrics]
        cited = metrics[::-1] if swap else metrics
        return title, '\n'.join(f'[[{c}]]의 결과는 [[{m["ref"]}]]입니다.' for c, m in zip(ids, cited)), [*ids, *(m['ref'] for m in metrics)]
    return write


@pytest.mark.parametrize('swap', [False, True])
def test_product_sentence_shows_the_result_of_that_product(swap):
    advice = Advice(product_draft(swap))
    report = fan_out(advice)
    assert report['status'] == 'completed' and report['output_guard']['status'] == 'passed' and advice.calls == 1
    # 100,000 x 12 at 3.5% and 4.0%, start of month, 15.4% tax
    assert [v for _, v in money(report, '적금상품나')] == [['1,219,246']]
    assert [v for _, v in money(report, '적금상품다')] == [['1,221,996']]


@pytest.mark.parametrize('swap', [False, True])
def test_strategy_sentence_shows_the_result_of_that_strategy(swap):
    def write(metrics):
        own = {m['scenario_id']: m['ref'] for m in metrics}
        small, large = (own['large'], own['small']) if swap else (own['small'], own['large'])
        return '전략별 만기액', f'소액 저축 전략은 [[{small}]]이고, 고액 저축 전략은 [[{large}]]입니다.', [small, large]
    advice = Advice(write)
    report = fan_out(advice, ('small', 'large'), limit=1)
    answer = report['response']['answer']
    assert report['output_guard']['status'] == 'passed' and advice.calls == 1
    for label, value in (('소액 저축', '1,221,996'), ('고액 저축', '3,665,988')):
        before = answer[:answer.index(value)]
        assert max(LABELS.values(), key=before.rfind) == label


OWNED = SimpleNamespace(general=False, scenarios=[{'id': k, 'label': v} for k, v in LABELS.items()], items={
    'M0001': {'kind': 'M', 'payload': {'name': 'net_maturity_krw', 'value': 1, 'scenario_id': 'small'}, 'context': {}, 'internal': {}},
    'M0002': {'kind': 'M', 'payload': {'name': 'net_maturity_krw', 'value': 2, 'scenario_id': 'large'}, 'context': {}, 'internal': {}}})


@pytest.mark.parametrize('text', [
    '소액 저축보다 고액 저축이 [[M0002]]로 큽니다.', '결과는 [[M0001]], [[M0002]]입니다.', '소액 저축은 [[M0001]]입니다.',
    '소액 저축은 [[M0001]]이고, 고액 저축은 [[M0002]]입니다.', '소액 저축과 비교하면 다른 전략은 [[M0002]]입니다.'])
def test_owner_check_leaves_comparisons_and_unnamed_sentences_alone(text):
    validate_result_owners(OWNED, text, field='sections[0].body')
    validate_heading_owner(OWNED, '전략 비교', text, field='sections[0].title')


def test_owner_check_rejects_another_owners_result_under_a_name_or_heading():
    with pytest.raises(AdviceContractError):
        validate_result_owners(OWNED, '소액 저축은 [[M0002]]입니다.', field='sections[0].body')
    with pytest.raises(AdviceContractError):
        validate_heading_owner(OWNED, '소액 저축', '이 전략의 결과는 [[M0002]]입니다.', field='sections[0].title')


# --- every product keeps its own heading, also without a usable draft ----

@pytest.mark.parametrize('usable', [True, False])
def test_each_product_of_each_strategy_is_named_next_to_its_figures(usable):
    bad = ReplayModel({'summary': '만기액은 999원', 'warnings': [], 'sections': [{'title': '답', 'body': '999원', 'refs': []}]})
    report = fan_out(ReplayModel() if usable else bad, ('small', 'large'))
    answer = report['response']['answer']
    assert '999' not in answer and 'small' not in answer and 'large' not in answer
    headings = [line for line in answer.splitlines() if '적금상품' in line and any(v in line for v in LABELS.values())]
    owned = {(label, product) for label in LABELS.values() for product in ('적금상품나', '적금상품다')
             if any(label in line and product in line for line in headings)}
    assert owned == {(label, product) for label in LABELS.values() for product in ('적금상품나', '적금상품다')}


# --- a supplementary lookup never cancels a finished comparison ----------

def switch_with_extra(outcome):
    lookup = '상품 "가상 신규 예금"의 금리와 가입조건 알려줘'
    template, values = parse_lookup(lookup, scoped=True)
    extra = _expected_tasks((Option(template, 'switch', lookup, values),))
    for task in extra:
        task.update(candidate_limit=0, fact_limit=FACT_LIMIT, status='pending', run_id=None)

    def retrieve(request):
        spec = request['search_spec']
        if spec['mode'] == 'facts':
            return {'outcome': 'no_match', 'hits': [], 'facts': [], 'warnings': []}
        hits = [_hit('deposit', 3.0)] if spec['product_types'] == ['deposit'] else [_hit('savings', 3.5, 'S')]
        return {'outcome': 'found', 'hits': hits, 'facts': [], 'warnings': []}

    agents = build_finance_bindings(model=NoFundModel(), product_searcher=retrieve, product_selector=lambda c: {
        'mode': 'recommendations', 'needed_fields': [],
        'selected': [{'source_id': h['source_id'], 'reason': '공시 조건 확인'} for h in c['hits']]})
    product = agents['product']

    def invoke(payload, config):
        if outcome == 'error' and payload['task_id'] in {t['task_id'] for t in extra}:
            raise RuntimeError('lookup unavailable')
        return product.invoke(payload, config)

    agents['product'] = AgentBinding(prepare=product.prepare, invoke=invoke)

    class WithExtra(Supervisor):
        def run(self, state, use_graph=True):
            result = super().run(state, use_graph=use_graph)
            result.update['execution_plan']['tasks'] += deepcopy(extra)
            return result

    advice = ReplayModel()
    graph = build_workflow(configured_supervisor_factory=lambda _: WithExtra(
        no_model, SupervisorPorts(), adaptive=True, budget=ExecutionBudget(seconds=60, max_calls=20)),
        agents=agents, complete=True, fixed_plan_retries=True, advice_model=advice)
    with ConsultationSessions().checkout('extra') as session:
        state, _ = prepare_turn(session, SWITCH_TOTAL)
    return graph.invoke(state, {'configurable': {'execution_budget': ExecutionBudget(seconds=120, max_calls=20)}})


@pytest.mark.parametrize('outcome', ['no_match', 'error'])
def test_missing_supplementary_lookup_keeps_the_strategy_comparison(outcome):
    response = switch_with_extra(outcome)['workflow_report']['response']
    comparison, = [c for c in response['comparisons'] if c['kind'] == 'scenario']
    assert comparison['status'] == 'comparable_metrics'
    rows = {row['name']: {c['scenario_id']: c['metric']['value'] for c in row['cells']} for row in comparison['rows']}
    assert rows['projected_total_assets_krw'] == {'keep': 7_515_000, 'switch': 7_376_250}
    assert any('추가 조회 일부는 확인하지 못했습니다' in w for w in comparison['warnings'])
    assert '추가 조회 일부는 확인하지 못했습니다' in response['answer']


# --- names of figures ----------------------------------------------------

def test_screen_and_answer_can_name_every_figure():
    """The screen's table and the answer text are maintained in two languages."""
    source = (Path(__file__).parents[2] / 'frontend/src/components/consultationView.ts').read_text('utf8')
    table = source[source.index('export const names'):source.index('export const agentNames')]
    shown = dict(re.findall(r"(\w+):'([^']+)'", table))
    assert set(METRIC_LABELS) - set(shown) == set()
    for name in ('remaining_months', 'keep_interest_krw', 'refund_krw', 'break_even_rate_pct', 'monthly_budget_krw'):
        assert name in METRIC_LABELS and name in shown
