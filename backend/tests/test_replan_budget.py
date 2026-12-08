"""Savings recommendation in one pass, and no replan that discards verified results.

Live failure ("적금 추천, 매달 50만 원, 2년"): product search and principal check
completed, but every candidate calculation returned needs_input (unstated payment
timing; free-installment option blocked). The Supervisor replanned with a changed
plan (new revision -> every task runs again) and the re-run search hit
SEARCH_WORK_BUDGET_EXHAUSTED, so the answer had no verified result at all.
"""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest

from agent.graph.execution_policy import ExecutionBudget
from agent.graph.workflow import build_workflow
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.fund_agent.fund_agent_main import build_fund_binding
from agent.node_agents.search.bindings import build_search_bindings
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.supervisor.supervisor_main import Supervisor

AS_OF = date.today().isoformat()
QUESTION = '매달 30만원씩 12개월 적금 상품 추천해줘. 모아둔 돈은 없어요.'
SPEC = {'mode': 'recommendations', 'product_types': ['savings'], 'requested_limit': 2,
        'filters': [{'field': 'term_months', 'op': 'eq', 'value': 12}]}
PLAN = [
    {'task_id': 'product_search', 'agent': 'product', 'objective': '적금 후보', 'depends_on': [],
     'scenario_id': None, 'search_spec': SPEC},
    {'task_id': 'principal_check', 'agent': 'fund', 'objective': '월 납입 예정액과 기간으로 총 납입 원금 계산',
     'depends_on': [], 'scenario_id': None},
    {'task_id': 'candidate_calculation', 'agent': 'fund', 'objective': '후보별 만기금', 'depends_on': ['product_search'],
     'scenario_id': None, 'candidate_source_task_id': 'product_search'},
]
# The replanner changes a task, so the next revision re-runs everything.
REPLAN = PLAN[:2] + [{**PLAN[2], 'objective': '후보별 만기금. 납입 시점은 후보 계약 조건 확인 후 적용'}]


def _row(i, rate_type='S', saving_type='S', note='월 납입 한도 50만원'):
    pid = f'fss:saving:{i:03d}'
    return {'id': pid, 'name': f'청년적금{i}', 'kind': 'savings', 'institution_id': f'bank{i}',
            'institution_name': f'은행{i}', 'additional_note': note,
            'disclosure': {'disclosure_id': pid + ':202612', 'disclosure_month': '202612',
                           'disclosure_start_date': '2026-12-01', 'disclosure_end_date': '2026-12-31'},
            'options': [{'rate_option_id': f'{pid}:{rate_type}:12:{saving_type}', 'term_months': 12,
                         'base_rate': 3 + i / 10, 'max_rate': 4 + i / 10, 'base_rate_basis': 'advertised_base_rate',
                         'rate_type': {'S': '단리', 'M': '복리'}[rate_type], 'rate_type_code': rate_type,
                         'saving_type': {'S': '정액적립식', 'F': '자유적립식'}[saving_type],
                         'saving_type_code': saving_type}]}


class FundModel:
    """Like the live model: no payment timing (not stated by the user). With
    bad_terms it also overrides the disclosed rate, a call error only a new plan
    can repair (it is not a question for the user)."""
    def __init__(self, bad_terms=False):
        self.bad_terms = bad_terms

    def bind_tools(self, tools, tool_choice=None):
        return self

    def invoke(self, messages, config=None):
        ctx = json.loads(messages[1][1])
        refs = list(ctx.get('candidate_refs') or {})
        if refs:
            option = ctx['candidate_refs'][refs[0]]['candidate'].get('selected_rate_option_id')
            terms = {'candidate_ref': refs[0], 'kind': 'savings', 'rate_option_id': option, 'rate_basis': 'base_rate',
                     'monthly_contribution_krw': {'quote': '30만원'}}
            if self.bad_terms:
                terms['annual_rate_pct'] = {'quote': '3.5%'}
            calls = [{'name': 'calculate_savings_maturity', 'alias': 'm',
                      'args': {'arguments': {'candidate_terms': terms}}}]
        else:
            calls = [{'name': 'calculate_savings_principal', 'alias': 'p', 'args': {'arguments': {
                'monthly_contribution_krw': {'quote': '30만원'}, 'term_months': {'quote': '12개월'}}}}]
        return SimpleNamespace(tool_calls=calls, invalid_tool_calls=[])


class PassingReflection:
    def invoke(self, context, config=None):
        return {'reviews': [{'task_id': t['task_id'], 'target_run_id': t['target_run_id'], 'status': 'passed',
                             'issues': []} for t in context['targets']]}


def _elapse(budget, seconds):
    budget.start -= seconds
    budget.deadline -= seconds


def _run(search_seconds=0, rows=None, bad_terms=False, *, question=QUESTION, plans=(PLAN, REPLAN, REPLAN),
         fund_model=None, with_context=False, context=None):
    budget = ExecutionBudget(seconds=30, max_calls=18, terminal_seconds=5, review_seconds=5,
                             terminal_calls=1, review_calls=1)

    def retrieve(request):
        from agent.node_agents.search.retrieval import _ensure_time
        _ensure_time()
        _elapse(budget, search_seconds)  # a slow live retriever
        _ensure_time()
        return {'outcome': 'found', 'facts': [], 'warnings': [],
                'hits': [product_hit(r, AS_OF) for r in rows or [_row(i) for i in (1, 2, 3)]]}

    def select(context):
        return {'mode': 'recommendations', 'needed_fields': [],
                'selected': [{'source_id': h['source_id'], 'reason': '조건 부합'} for h in context['hits']]}

    plans = iter(plans)

    def decide(_):
        return {'kind': 'submit_plan', 'reason': 't', 'execution_plan': {'tasks': next(plans)},
                'intent': {'purpose': question, 'operation': 'new', 'supplied_values': {}}}

    agents = build_search_bindings(product_searcher=retrieve, policy_searcher=retrieve,
                                   product_selector=select, policy_selector=select)
    agents['fund'] = build_fund_binding(fund_model or FundModel(bad_terms))
    graph = build_workflow(configured_supervisor_factory=lambda cfg: Supervisor(
        decide=decide, budget=cfg['configurable']['execution_budget']),
        agents=agents, complete=True, advice_model=ReplayModel(), reflection_model=PassingReflection())
    state = {'messages': [{'role': 'user', 'content': question}], 'turn_id': 't1', 'consultation_id': 'c1'}
    if with_context:  # what the session extracts from the user's message before the graph runs
        from agent.consultation.context import collect_context
        state['consultation_context'] = collect_context(None, question, 't1', first=True)
    if context is not None:
        state['consultation_context'] = context
    out = graph.invoke(state,
                       config={'configurable': {'execution_budget': budget}})
    return out, budget


def test_unaffordable_replan_keeps_verified_results():
    out, budget = _run(search_seconds=12, bad_terms=True)  # 20s work budget, 12s already spent
    report = out['workflow_report']
    assert report['replans'] == []
    assert {'code': 'REPLAN_SKIPPED_BUDGET', 'reason': 'execution_blocked'} in budget.report()['diagnostics']
    tasks = {t['task_id']: t['status'] for t in out['execution_plan']['tasks']}
    assert tasks['product_search'] == tasks['principal_check'] == 'completed'
    assert report['status'] == 'partial'
    assert len(report['response']['candidate_cards']) == 2


def test_affordable_replan_still_runs():
    out, _ = _run(bad_terms=True)
    assert [r['reason'] for r in out['workflow_report']['replans']] == ['execution_blocked']
    assert out['workflow_report']['status'] == 'partial'
    assert out['workflow_report']['response']['candidate_cards']


@pytest.mark.parametrize('spent, expected', [(0, True), (9, True), (11, False)])
def test_can_replan_requires_budget_for_the_work_done_so_far(spent, expected):
    budget = ExecutionBudget(seconds=30, max_calls=18, terminal_seconds=5, review_seconds=5,
                             terminal_calls=1, review_calls=1)
    _elapse(budget, spent)  # 20s work budget: spent <= remaining work time to redo it
    assert budget.can_replan() is expected


def _candidates(out):
    results = out.get('agent_results') or {}
    return {t['candidate_scope']['rate_option_id']: (t['status'], results.get(t['task_id'], {}))
            for t in out['execution_plan']['tasks'] if t.get('candidate_scope')}


def test_savings_recommendation_completes_in_one_pass():
    """Unstated timing -> documented month-end assumption; a free-installment option
    uses the user's monthly amount as its schedule. No replan is needed."""
    out, _ = _run(rows=[_row(1), _row(2, saving_type='F')])
    assert out['workflow_report']['replans'] == []
    candidates = _candidates(out)
    assert {status for status, _ in candidates.values()} == {'completed'}
    # What the user sees: the dashboard calculation of each candidate.
    dashboard = out['workflow_report']['response']['dashboard']
    assumptions = {ref.split(':')[-1]: c.get('assumptions') or [] for c in dashboard['calculations']
                   for ref in c.get('candidate_refs') or []}
    assert '정액 적립 및 월말 납입 가정' in assumptions['001']
    assert {'자유적립식: 매월 같은 금액을 납입한다고 가정', '월말 납입 가정'} <= set(assumptions['002'])


def test_disclosure_gap_excludes_only_that_candidate_without_replan():
    """The stated amount is above one candidate's disclosed monthly limit; a new plan
    cannot change the disclosure, so no replan. The other candidate answers, so the
    gap is an excluded alternative (reason shown by name), not an incomplete answer."""
    out, _ = _run(rows=[_row(1), _row(2, note='월 납입 한도 20만원')])
    assert out['workflow_report']['replans'] == []
    candidates = _candidates(out)
    status, result = candidates['fss:saving:002:S:12:S']
    assert status == 'needs_input'
    assert {i['source'] for i in result['data']['missing_requirements']} == {'product'}
    assert candidates['fss:saving:001:S:12:S'][0] == 'completed'
    report = out['workflow_report']
    assert report['status'] == 'completed'
    coverage = report['response']['objective_coverage']
    assert coverage['status'] == 'covered'
    assert [t['reason_codes'] for t in coverage['tasks'] if t['status'] == 'excluded'] == [['CANDIDATE_DISCLOSURE_GAP']]
    assert any(w.startswith('청년적금2: 공시 조건상 계산에서 제외') for w in report['response']['warnings'])


def test_conditional_eligibility_is_a_complete_recommendation():
    """Candidates whose eligibility is only to be confirmed are delivered with their
    conditions; that alone does not make the answer partial."""
    out, _ = _run()
    report = out['workflow_report']
    search = out['agent_results']['product_search']
    assert 'ELIGIBILITY_OR_AVAILABILITY_UNVERIFIED' in search['warnings']
    assert search['data']['search_meta']['outcome'] == 'found'
    assert report['status'] == 'completed'
    assert report['response']['objective_coverage']['status'] == 'covered'


def test_every_candidate_excluded_is_still_partial():
    """With no candidate calculation left, the requested result really is missing."""
    out, _ = _run(rows=[_row(1, note='월 납입 한도 20만원'), _row(2, note='월 납입 한도 20만원')])
    assert out['workflow_report']['status'] == 'partial'


def test_undisclosed_compounding_uses_the_documented_monthly_assumption():
    out, _ = _run(rows=[_row(1), _row(2, rate_type='M')])
    status, result = _candidates(out)['fss:saving:002:M:12:S']
    assert status == 'completed'
    assert any('월복리' in w for w in result['warnings'])  # shown to the user as an assumption


def _deposit_row(i, note):
    pid = f'fss:deposit:{i:03d}'
    row = _row(i)
    option = {k: v for k, v in row['options'][0].items() if not k.startswith('saving_type')}
    return {**row, 'id': pid, 'kind': 'deposit', 'additional_note': note,
            'disclosure': {**row['disclosure'], 'disclosure_id': pid + ':202612'},
            'options': [{**option, 'rate_option_id': f'{pid}:S:12'}]}


class DepositModel:
    def bind_tools(self, tools, tool_choice=None):
        return self

    def invoke(self, messages, config=None):
        ctx = json.loads(messages[1][1])
        ref = next(iter(ctx['candidate_refs']))
        terms = {'candidate_ref': ref, 'kind': 'deposit', 'rate_basis': 'base_rate', 'principal_krw': {'quote': '1억원'},
                 'rate_option_id': ctx['candidate_refs'][ref]['candidate'].get('selected_rate_option_id')}
        return SimpleNamespace(tool_calls=[{'name': 'calculate_deposit_maturity', 'alias': 'm',
                                            'args': {'arguments': {'candidate_terms': terms}}}], invalid_tool_calls=[])


def test_amount_over_disclosed_limit_excludes_candidate_without_question_or_replan():
    """The user's stated amount exceeds one candidate's disclosed limit. The amount is
    not missing, so it is not asked again, and a new plan cannot change the
    disclosure: only that candidate is left out."""
    spec = {**SPEC, 'product_types': ['deposit']}
    plan = [{**PLAN[0], 'search_spec': spec}, PLAN[2]]
    out, _ = _run(rows=[_deposit_row(1, '가입한도 5천만원'), _deposit_row(2, '특이사항 없음')],
                  question='1억원을 12개월 예금에 넣고 싶어요. 예금 상품 추천해줘.', plans=[plan] * 3,
                  fund_model=DepositModel())
    assert out['workflow_report']['replans'] == []
    assert not out.get('pending_input')
    candidates = _candidates(out)
    status, result = candidates['fss:deposit:001:S:12']
    assert status == 'needs_input'
    assert {i['source'] for i in result['data']['missing_requirements']} == {'product'}
    assert candidates['fss:deposit:002:S:12'][0] == 'completed'


def test_amount_limit_filter_keeps_products_without_a_listed_limit():
    """Live case: the plan turned "월 50만 원" into `monthly_limit_krw gte`. A product
    whose disclosure lists no monthly limit (here the highest rate) was dropped as
    unverifiable. Only a known, smaller limit excludes; an unlisted one is a
    condition to confirm on the card."""
    spec = {**SPEC, 'filters': [*SPEC['filters'], {'field': 'monthly_limit_krw', 'op': 'gte', 'value': 300000}]}
    no_limit = {**_row(9), 'additional_note': '특이사항 없음'}
    small_limit = {**_row(8), 'additional_note': '월 납입 한도 20만원'}
    plan = [{**PLAN[0], 'search_spec': spec}, *PLAN[1:]]
    out, _ = _run(rows=[_row(1), small_limit, no_limit], plans=[plan] * 3)
    candidates = out['agent_results']['product_search']['data']['candidates']
    by_id = {c['product_id']: c for c in candidates}
    assert set(by_id) == {'fss:saving:009', 'fss:saving:001'}
    assert by_id['fss:saving:009']['rank'] == 1
    assert '월 납입 한도는 상품 공시에서 추가 확인이 필요합니다.' in by_id['fss:saving:009']['eligibility']['unverified_conditions']
    assert out['workflow_report']['status'] == 'completed'


def test_replan_cause_and_fund_failure_codes_reach_evaluation_diagnostics():
    from agent.consultation.recovery import execution_diagnostics
    from agent.graph.execution_policy import BudgetExceeded

    out, _ = _run(bad_terms=True)
    replans = execution_diagnostics(out)['replans']
    assert replans[0]['reason_code'] == 'execution_blocked'
    assert {i['field'] for t in replans[0]['tasks'].values() for i in t.get('missing_requirements', [])} == {'annual_rate_pct'}

    class OutOfBudget:
        def bind_tools(self, tools, tool_choice=None):
            return self

        def invoke(self, messages, config=None):
            raise BudgetExceeded('WORK_BUDGET_RESERVED')
    out, _ = _run(fund_model=OutOfBudget())
    result = out['agent_results']['principal_check']
    assert result['status'] == 'failed' and 'FUND_WORK_BUDGET_EXHAUSTED' in result['warnings']


class LiveLikeFundModel:
    """The live model's calls: flat maturity arguments (no candidate_terms, no payment
    timing, the user's term restated) and the principal with the user's quotes."""
    def bind_tools(self, tools, tool_choice=None):
        return self

    def invoke(self, messages, config=None):
        ctx = json.loads(messages[1][1])
        args = {'monthly_contribution_krw': {'quote': '30만원'}, 'term_months': {'quote': '12개월'}}
        name = 'calculate_savings_maturity' if ctx.get('candidate_refs') else 'calculate_savings_principal'
        return SimpleNamespace(tool_calls=[{'name': name, 'alias': 'c', 'args': {'arguments': args}}], invalid_tool_calls=[])


class EvidenceOnlyFundModel(LiveLikeFundModel):
    """The model only decides which calculation runs: it restates the candidate's
    identity and rate flat, sends nulls, and leaves the stated amount to the server."""
    def invoke(self, messages, config=None):
        ctx = json.loads(messages[1][1])
        scope = ctx.get('candidate_scope')
        if not scope:
            return SimpleNamespace(tool_calls=[{'name': 'calculate_savings_principal', 'alias': 'p', 'args': {'arguments': {}}}], invalid_tool_calls=[])
        ref = next(iter(ctx['candidate_refs']))
        args = {'candidate_ref': ref, 'rate_option_id': scope['rate_option_id'], 'annual_rate_pct': {'quote': '9.9%'},
                'interest_type': 'compound', 'tax_rate_pct': None, 'contribution_timing': None}
        return SimpleNamespace(tool_calls=[{'name': 'calculate_savings_maturity', 'alias': 'c', 'args': {'arguments': args}}], invalid_tool_calls=[])


@pytest.mark.parametrize('model', [LiveLikeFundModel, EvidenceOnlyFundModel])
def test_live_like_flat_calls_compute_in_one_pass(model):
    out, _ = _run(fund_model=model(), with_context=True)
    report = out['workflow_report']
    assert report['replans'] == []
    assert {t['status'] for t in out['execution_plan']['tasks']} == {'completed'}
    assert report['status'] == 'completed'


def test_evidence_governs_candidate_terms():
    # A model-restated rate is not evidence: both call shapes compute the option's maturity.
    def maturities(model):
        out, _ = _run(fund_model=model(), with_context=True)
        return {tid: c['data']['gross_maturity_krw'] for tid, r in out['agent_results'].items()
                for c in r['data'].get('calculations', []) if c.get('tool') == 'calculate_savings_maturity'}
    assert maturities(EvidenceOnlyFundModel) == maturities(LiveLikeFundModel) != {}


class LiveEval5FundModel(LiveLikeFundModel):
    """Eval #5 shapes: a nested 'terms' object, or a claim that inputs are missing.
    Candidate tasks must not depend on either: their input is all evidence."""
    candidate_calls = 0

    def invoke(self, messages, config=None):
        ctx = json.loads(messages[1][1])
        if ctx.get('candidate_scope'):
            type(self).candidate_calls += 1
            return SimpleNamespace(tool_calls=[{'name': 'calculate_savings_maturity', 'alias': 'c', 'args': {'arguments': {
                'monthly_contribution_krw': {'quote': '30만원'}, 'terms': {'annual_rate_pct': {'quote': '5%'}}}}}], invalid_tool_calls=[])
        # The principal: stated values are filled by the server from the consultation.
        return SimpleNamespace(tool_calls=[{'name': 'calculate_savings_principal', 'alias': 'p', 'args': {'arguments': {}}}], invalid_tool_calls=[])


def test_candidate_maturity_is_built_from_evidence_without_the_model():
    LiveEval5FundModel.candidate_calls = 0
    out, _ = _run(fund_model=LiveEval5FundModel(), with_context=True)
    assert LiveEval5FundModel.candidate_calls == 0
    assert out['workflow_report']['replans'] == []
    assert {t['status'] for t in out['execution_plan']['tasks']} == {'completed'}
    calcs = [c for r in out['agent_results'].values() for c in r['data'].get('calculations', [])
             if c.get('tool') == 'calculate_savings_maturity']
    assert len(calcs) == 2 and all(c['data']['gross_maturity_krw'] > 3_600_000 for c in calcs)


def test_without_a_stated_amount_the_model_path_is_kept():
    # No consultation evidence: the server does not invent an amount.
    LiveEval5FundModel.candidate_calls = 0
    _run(fund_model=LiveEval5FundModel(), with_context=False)
    assert LiveEval5FundModel.candidate_calls > 0


def test_option_term_other_than_stated_term_excludes_candidate_without_asking():
    # The user said 24 months; a 12-month option is the candidate's disclosure, not a question.
    out, _ = _run(fund_model=LiveEval5FundModel(), with_context=True,
                  question='매달 30만원씩 24개월 적금 상품 추천해줘. 모아둔 돈은 없어요.')
    report = out['workflow_report']
    assert report['replans'] == []
    assert not out.get('pending_input')
    candidates = [t for t in out['execution_plan']['tasks'] if t['task_id'].startswith('candidate__')]
    assert candidates and all(out['agent_results'][t['task_id']]['data']['missing_requirements'][0]['source'] == 'product' for t in candidates)


class Eval6DepositModel(DepositModel):
    """Eval #6: the principal task computes the split; candidate calls omit the rate."""
    candidate_calls = 0

    def invoke(self, messages, config=None):
        ctx = json.loads(messages[1][1])
        if not ctx.get('candidate_scope'):
            return SimpleNamespace(tool_calls=[{'name': 'calculate_deposit_allocation', 'alias': 'a', 'args': {'arguments': {}}}], invalid_tool_calls=[])
        type(self).candidate_calls += 1
        return SimpleNamespace(tool_calls=[{'name': 'calculate_deposit_maturity', 'alias': 'm',
                                            'args': {'arguments': {'principal_krw': {'quote': '700만 원'}}}}], invalid_tool_calls=[])


@pytest.mark.parametrize('answer', ['300만 원 정도는 언제든 꺼낼 수 있었으면 좋겠어요. 나머지 700만 원은 앞으로 1년 동안 사용할 계획이 없어요.',
                                    '300만 원 정도는 언제든 꺼낼 수 있었으면 좋겠어요. 1년 동안 예치하고 싶어요.'])
def test_deposit_branch_computes_every_candidate_from_the_stated_split(answer):
    """Eval #6: total 1,000만 원, 300만 원 kept liquid, the rest for 12 months. The
    deposit amount is the stated (or derived) 예치 예정 금액; a compound option without
    a disclosed period uses the monthly assumption. No replan, no question."""
    from agent.consultation.context import collect_context
    first = '취업하고 조금씩 모아서 1,000만 원 정도가 생겼어요. 그냥 통장에 두기보다 예금에 넣는 게 좋을까요?'
    context = collect_context(collect_context(None, first, 't1', first=True), answer, 't2', resume=True)
    spec = {**SPEC, 'product_types': ['deposit']}
    principal = {**PLAN[1], 'objective': '예치 원금 및 사용자가 지정한 비상금 분리액을 계산'}
    plan = [{**PLAN[0], 'search_spec': spec}, principal, PLAN[2]]
    rows = [_deposit_row(1, '특이사항 없음'), {**_deposit_row(2, '특이사항 없음'),
            'options': [{**_deposit_row(2, '')['options'][0], 'rate_type': '복리', 'rate_type_code': 'M'}]}]
    Eval6DepositModel.candidate_calls = 0
    out, _ = _run(rows=rows, question=first + ' ' + answer, plans=[plan] * 3, fund_model=Eval6DepositModel(), context=context)
    assert Eval6DepositModel.candidate_calls == 0
    assert out['workflow_report']['replans'] == []
    assert not out.get('pending_input')
    assert {t['status'] for t in out['execution_plan']['tasks']} == {'completed'}
    principals = {c['data']['principal_krw'] for r in out['agent_results'].values()
                  for c in r['data'].get('calculations', []) if c.get('tool') == 'calculate_deposit_maturity'}
    assert principals == {7_000_000}


def test_node_log_shows_each_state_change_and_cause_without_values():
    from agent.consultation.recovery import execution_diagnostics
    from agent.dev_evaluation.node_flow import flow_text, node_rows
    from agent.consultation.context import collect_context
    question = '1,000만 원 중 300만 원 정도는 언제든 꺼낼 수 있었으면 좋겠어요. 나머지 700만 원은 1년 동안 예치하고 싶어요.'
    spec = {**SPEC, 'product_types': ['deposit']}
    plan = [{**PLAN[0], 'search_spec': spec}, {**PLAN[1], 'objective': '예치 원금'}, PLAN[2]]
    out, _ = _run(rows=[_deposit_row(1, '가입한도 5백만원'), _deposit_row(2, '특이사항 없음')], question=question,
                  plans=[plan] * 3, fund_model=Eval6DepositModel(), context=collect_context(None, question, 't1', first=True))
    diag = execution_diagnostics(out)
    by_stage = {}
    for row in node_rows(diag):
        by_stage.setdefault(row['stage'], []).append(row)
    assert by_stage['supervisor'][0]['plan_revision'] == 'None→1'
    assert 'pending→running' in by_stage['dispatcher'][0]['tasks']
    gap = [r for r in by_stage['collector'] if 'source=product' in r['cause']]
    assert gap and 'needs_input' in gap[0]['cause']
    text = flow_text(diag)
    assert 'collector' in text and '7000000' not in str(diag) and '700만' not in str(diag)
