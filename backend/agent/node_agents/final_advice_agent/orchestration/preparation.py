"""Resolve once per invocation, then evaluate individual and scenario layers."""
from __future__ import annotations
import json
from ..contracts import AdviceBlocked, AdviceContractError
from ..tools.result_resolver import resolve_state
from ..tools.comparison import compare_if_needed
from ..tools.response_builder import MAX_CONTEXT_BYTES, add_difference_refs, make_context
from ..scenario_synthesis.synthesizer import evaluate, context_view
from ..scenario_synthesis.metrics import assess_metrics
from ..scenario_synthesis.conditional_comparison import allows_conditional_comparison


def resolve_for_advice(state, *, general=False):
    """Native acceptance first; build branch evaluations from exactly those refs."""
    resolved = resolve_state(state, general=general)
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
    if (synthesis['coverage'] == 'partial' and comparison
            and comparison.get('kind') == 'scenario' and not conditional):
        reason = ('시나리오 실행 식별자 검증이 완료되지 않아 종합 비교를 보류합니다.'
                  if synthesis['native_contract'] == 'identity_or_coverage_rejected'
                  else '일부 전략의 검증 결과가 부족하여 종합 차이 비교를 보류합니다.')
        comparison = {**comparison, 'status': 'not_comparable', 'rows': [],
                      'warnings': list(dict.fromkeys([*comparison['warnings'], reason]))}
        synthesis['metric_comparison'] = comparison['status']
    if synthesis['coverage'] == 'partial' and len(resolved.scenarios) > 1:
        resolved.warnings.append('일부 전략의 결과 또는 조건이 부족하여 전체 전략의 우열을 확정하지 않습니다.')
    add_difference_refs(resolved, comparison)
    synthesis['metric_assessments'] = (assess_metrics(resolved, comparison)
                                       if synthesis['coverage'] != 'partial' else [])
    return resolved, comparison


def validate_context_size(context):
    if len(json.dumps(context, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()) > MAX_CONTEXT_BYTES:
        raise AdviceContractError('CONTEXT_LIMIT_EXCEEDED')


def prepare_advice(state, *, general=False):
    resolved, comparison = resolve_for_advice(state, general=general)
    context = make_context(resolved, comparison) if general or resolved.accepted else None
    if context is not None:
        context['advice_hierarchy'] = context_view(resolved.advice_hierarchy)
        if not general:
            from agent.nodes.presentation import build_coverage, assessments
            context['objective_coverage'] = build_coverage(state, resolved)
            context['condition_assessments'] = {
                key: {**{k: v for k, v in item.items() if k != 'conditions'},
                      'conditions': [{k: v for k, v in row.items() if k != 'source_text'} for row in item['conditions']]}
                for key, item in assessments(resolved).items()}
            context['coverage_instruction'] = (
                '부분 성공은 확인된 계산을 우선 설명하고 실제로 누락된 목적만 명시하세요. '
                'condition_assessments의 catalog_record 판정을 유지합니다. not_listed는 공시상 별도 조건 미기재로 상담을 진행하고, '
                '명시적으로 없는 조건은 없음으로 전달합니다. 실제 제한·충돌·필수 미확인 항목만 구체적으로 안내하며 '
                '가입 자격과 판매 상태를 분리합니다. 수치와 원문 인용은 기존 참조 토큰 규칙을 따르세요.')
        validate_context_size(context)
    return resolved, comparison, context


