"""Resolve once per invocation, then evaluate individual and scenario layers."""
from __future__ import annotations
import json
from ..contracts import AdviceBlocked, AdviceContractError
from ..tools.result_resolver import resolve_state
from ..tools.input_conditions import collect_input_conditions
from ..tools.goal_targets import attach_goal_context
from ..tools.semantic_contract import compile_contract, context_view as semantic_context_view
from ..tools.comparison import compare_if_needed
from ..tools.response_builder import MAX_CONTEXT_BYTES, add_difference_refs, make_context
from ..scenario_synthesis.synthesizer import evaluate, context_view
from ..scenario_synthesis.metrics import assess_metrics
from ..scenario_synthesis.conditional_comparison import allows_conditional_comparison, has_optional_gaps, only_optional_gaps


def resolve_for_advice(state, *, general=False):
    """Native acceptance first; build branch evaluations from exactly those refs."""
    return _enrich_resolved(state, resolve_state(state, general=general), general=general)


def _enrich_resolved(state, resolved, *, general=False):
    from agent.candidates.partial_fund import mark_partial_omissions
    mark_partial_omissions(resolved)
    # Individual evaluation precedes any cross-branch numerical comparison.
    # D refs are cross-branch differences, never branch-local evidence.
    resolved.advice_hierarchy = evaluate(state, resolved, None)
    synthesis = resolved.advice_hierarchy['synthesis']
    if synthesis['native_contract'] == 'layout_rejected':
        raise AdviceBlocked('INVALID_ADVICE_SCENARIO_LAYOUT')
    if synthesis['execution_policy'] == 'guidance_only':
        raise AdviceBlocked('SCENARIO_EXECUTION_NOT_VERIFIED')
    comparison = compare_if_needed(resolved) if general or resolved.accepted else None
    synthesis['metric_comparison'] = (comparison or {}).get('status', 'not_requested')
    # Incomplete branches cannot authorize a cross-strategy difference or
    # ranking. Keep each approved branch's metrics and evidence intact.
    conditional = bool(synthesis['coverage'] == 'partial' and comparison
                       and allows_conditional_comparison(state, resolved, comparison, resolved.advice_hierarchy))
    if conditional:
        # Retain partial branch coverage and no overall ranking. Only native
        # compatible Fund estimates with a verified conservative assumption remain visible.
        comparison['warnings'].append('실제 해지 환급액이 확인되지 않은 보수적 가정의 예상 지표만 비교합니다. 실제 수령액이나 전체 전략 우열을 확정하지 않습니다.')
    # A supplementary public lookup never feeds the compared calculations.
    supplementary = bool(synthesis['coverage'] == 'partial' and comparison and not conditional
                         and only_optional_gaps(resolved, comparison, resolved.advice_hierarchy))
    if (conditional or supplementary) and has_optional_gaps(resolved):
        comparison['warnings'].append('함께 요청하신 추가 조회 일부는 확인하지 못했습니다. 비교한 계산 결과에는 사용되지 않은 정보입니다.')
    if (synthesis['coverage'] == 'partial' and comparison
            and comparison.get('kind') == 'scenario' and not (conditional or supplementary)):
        reason = ('시나리오 실행 식별자 검증이 완료되지 않아 종합 비교를 보류합니다.'
                  if synthesis['native_contract'] == 'identity_or_coverage_rejected'
                  else '일부 전략의 검증 결과가 부족하여 종합 차이 비교를 보류합니다.')
        comparison = {**comparison, 'status': 'not_comparable', 'rows': [],
                      'warnings': list(dict.fromkeys([*comparison['warnings'], reason]))}
        synthesis['metric_comparison'] = comparison['status']
    if synthesis['coverage'] == 'partial' and len(resolved.scenarios) > 1:
        resolved.warnings.append('일부 전략의 결과 또는 조건이 부족하여 전체 전략의 우열을 확정하지 않습니다.')
    add_difference_refs(resolved, comparison)
    attach_goal_context(resolved)
    resolved.input_conditions = collect_input_conditions(resolved)
    synthesis['metric_assessments'] = (assess_metrics(resolved, comparison)
                                       if synthesis['coverage'] != 'partial' else [])
    resolved.semantic_contract = compile_contract(resolved, comparison, state)
    return resolved, comparison


def validate_context_size(context):
    size = len(json.dumps(context, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode())
    if size > MAX_CONTEXT_BYTES:
        raise AdviceContractError('CONTEXT_LIMIT_EXCEEDED')
    return size


def prepare_advice(state, *, general=False):
    resolved, comparison = resolve_for_advice(state, general=general)
    return _prepare_context(state, resolved, comparison, general=general)


def prepare_resolved_advice(state, resolved):
    """Internal Reflection caller: same-state native resolver output only."""
    resolved, comparison = _enrich_resolved(state, resolved, general=False)
    return _prepare_context(state, resolved, comparison, general=False)


def _prepare_context(state, resolved, comparison, *, general=False):
    context = make_context(resolved, comparison) if general or resolved.accepted else None
    if context is not None:
        context['advice_hierarchy'] = compact_hierarchy_context(resolved.advice_hierarchy)
        if resolved.semantic_contract.blocks:
            context['semantic_contract'] = semantic_context_view(resolved.semantic_contract)
        if not general:
            from agent.nodes.presentation import build_coverage, assessments
            context['objective_coverage'] = build_coverage(state, resolved)
            context['condition_assessments'] = {
                key: {**{k: v for k, v in item.items() if k != 'conditions'},
                      'conditions': [{k: v for k, v in row.items() if k != 'source_text'} for row in item['conditions']]}
                for key, item in assessments(resolved).items()}
            context['coverage_instruction'] = (
                'objective_coverage와 condition_assessments의 판정을 유지하며 '
                '실제 제한·충돌·필수 미확인 항목만 설명하세요.')
        validate_context_size(context)
    return resolved, comparison, context


def compact_hierarchy_context(analysis):
    """Deduplicate guidance text without changing the published task partition.

    context_view can share objects with the internal hierarchy; copy before
    changing only the LLM-facing projection. No source inventory is removed.
    """
    from copy import deepcopy
    view = deepcopy(context_view(analysis))
    vocabulary, catalog = {}, {}

    def intern(text):
        if text not in vocabulary:
            key = f'guidance_{len(vocabulary) + 1}'
            vocabulary[text] = key
            catalog[key] = text
        return vocabulary[text]

    for branch in view['branches']:
        for hint in branch.get('hint_guidance', []):
            text = hint.pop('guidance', None)
            if isinstance(text, str) and text:
                hint['guidance_id'] = intern(text)
        for evaluation in branch.get('evaluations', []):
            text = evaluation.pop('guidance', None)
            if isinstance(text, str) and text:
                evaluation['guidance_id'] = intern(text)
    view['guidance_catalog'] = catalog
    return view
