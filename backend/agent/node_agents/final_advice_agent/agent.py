"""Stable Final Advice entry points; hierarchy evaluation is deterministic."""
from __future__ import annotations

from copy import deepcopy
from time import perf_counter

from .contracts import AdviceResult, AdviceContractError, AdviceBlocked
from .tools.response_builder import build_advice, search_outcome_draft
from .tools.draft_recovery import compose_with_recovery
from .llm.openai_api import OpenAIAdviceModel, AdviceAPIError
from .tools.safe_fallback import fallback_draft
from .tools.transport import can_degrade
from .tools.semantic_contract import diagnostics as semantic_diagnostics
from .composition_scope import composition_view
from .orchestration.preparation import resolve_for_advice, prepare_advice, validate_context_size


def _diagnostics(resolved=None, *, code=None, model_calls=0, comparison=None):
    result = {'code': code, 'model_calls': model_calls,
              'accepted_task_ids': list(resolved.accepted) if resolved else [],
              'blocked_tasks': dict(resolved.blocked) if resolved else {},
              'omissions': list(resolved.omissions) if resolved else [],
              'reference_count': len(resolved.items) if resolved else 0,
              'comparison_status': comparison['status'] if comparison else 'not_requested'}
    if resolved is not None and hasattr(resolved, 'model_context_bytes'):
        result['model_context_bytes'] = resolved.model_context_bytes
    if resolved is not None and hasattr(resolved, 'model_invoke_seconds'):
        result['model_invoke_seconds'] = resolved.model_invoke_seconds
    if getattr(resolved, 'phase_seconds', None):
        result['phase_seconds'] = dict(resolved.phase_seconds)
    if getattr(resolved, 'composition_timing', None):
        result['composition_timing'] = dict(resolved.composition_timing)
    if getattr(resolved, 'recovery_outcome', None) is not None:
        result['recovery_outcome'] = deepcopy(resolved.recovery_outcome)
    if getattr(resolved, 'reflection_hint_consumed', False):
        result['reflection_hint_consumed'] = True
    contract = getattr(resolved, 'semantic_contract', None)
    if contract is not None:
        result['semantic_contract'] = semantic_diagnostics(contract)
        if getattr(resolved, 'semantic_delivery', None) is not None:
            result['semantic_contract']['delivery'] = resolved.semantic_delivery
    hierarchy = getattr(resolved, 'advice_hierarchy', None)
    if hierarchy:
        result['advice_hierarchy'] = {
            'schema_version': hierarchy['schema_version'],
            'synthesis': deepcopy(hierarchy['synthesis']),
            'branches': [{'stage_id': b['stage_id'], 'status': b['status'],
                          'template_ids': [e['template_id'] for e in b['evaluations'] if e['template_id']],
                          'bindings': [e['binding'] for e in b['evaluations']],
                          'candidate_count': sum(len(g['candidates']) for g in b['candidate_groups'])}
                         for b in hierarchy['branches']],
        }
    return result



def _result(status, advice, resolved=None, *, code=None, calls=0, comparison=None, **extra):
    return {'status': status, 'final_advice': advice,
            'diagnostics': {**_diagnostics(resolved, code=code, model_calls=calls, comparison=comparison), **extra}}


def _repair_feedback(context, code, details):
    if code is None:
        return
    instruction = ('실패한 필드에서 원본 C/M/F/T/D 또는 입력 조건 I 토큰을 사용하고 해당 refs에 선언하세요. '
                   '자료의 숫자를 직접 복사하거나 근거 없는 수치·링크를 넣지 마세요. '
                   'summary는 실제 토큰을 summary_refs에 선언하고 warnings는 정성적인 문장만 작성하세요.')
    if code == 'UNVERIFIED_POLICY_BENEFIT_ORDER':
        instruction = '순위·우열을 삭제하고 각 후보의 자료상 금액과 지급 조건을 참조로 설명하세요. 검증된 비교는 서버가 붙입니다.'
    if (details or {}).get('reason') == 'unauthorized_candidate_or_strategy_decision':
        instruction = '서버가 검증한 후보 및 비교 기준을 유지하세요. 새 순위, 탈락, 전체 전략 승자를 단정하지 말고 근거와 조건을 설명하세요.'
    context['repair_feedback'] = {'code': str(code)[:120], 'instruction': instruction, 'details': details or {}}


def _principal_draft(state, resolved):
    """A single accepted principal calculation needs no free-form interpretation."""
    gate = (state.get('workflow_report') or {}).get('template_gate') or {}
    if (gate.get('template_id') != 'savings_principal' or gate.get('decision') != 'direct'
            or resolved.scenarios or resolved.blocked or resolved.omissions or len(resolved.accepted)!=1):
        return None
    records = next(iter(resolved.accepted.values()))['data'].get('calculations') or []
    if len(records)!=1 or records[0].get('tool')!='calculate_savings_principal' or records[0].get('status')!='completed':
        return None
    keys = [key for key,item in resolved.items.items() if item['kind']=='M' and item['payload'].get('name')=='principal_krw']
    if len(keys)!=1:
        return None
    return {'summary':'이자를 제외한 납입 원금을 계산했습니다.',
            'sections':[{'title':'납입 원금','body':'[['+keys[0]+']]입니다.', 'refs':keys}], 'warnings':[]}


def run_final_advice(state, *, model=None, config=None, general=False, draft_sink=None,
                     repair_code=None, repair_details=None, reflection_advisory=None) -> AdviceResult:
    resolved = comparison = None
    calls = 0
    try:
        started = perf_counter()
        resolved, comparison, context = prepare_advice(state, general=general)
        resolved.phase_seconds = {'prepare': round(perf_counter() - started, 6)}
        if context is None:
            return _result('blocked', None, resolved, code='NO_VERIFIED_RESULTS')
        if not general and not resolved.items and not resolved.outcomes:
            return _result('blocked', None, resolved, code='NO_USABLE_REFERENCES')
        status_draft = search_outcome_draft(resolved)
        if status_draft is not None:
            advice = build_advice(resolved, status_draft, comparison)
            if draft_sink is not None:
                draft_sink(deepcopy(status_draft))
            return _result('partial', advice, resolved, comparison=comparison,
                           composition_mode='search_outcome')
        _repair_feedback(context, repair_code, repair_details)
        draft = _principal_draft(state,resolved)
        if resolved.info_template in ('product_lookup', 'policy_lookup'):
            draft = fallback_draft(resolved, lookup=True)
        elif resolved.info_template in ('policy_facts_lookup', 'product_facts_lookup'):
            from agent.supervisor.planning.tasks.lookup_catalog import parse_lookup, split_lookups
            if parse_lookup(resolved.question) or split_lookups(resolved.question):
                draft = fallback_draft(resolved, lookup=True)
        if draft is None:
            started = perf_counter()
            if resolved.info_template:
                context['response_instruction'] = '사용자가 물은 상품이나 정책이 무엇이고 어떤 조건이 있는지 소개하세요. 목록은 항목별로 짧게 설명하세요.'
            # Only the model-facing view is projected. Native input acceptance,
            # diagnostics and guard reconstruction still use the full inventory.
            context = composition_view(context)
            resolved.model_context_bytes = validate_context_size(context)
            # Read an advisory supplied by the graph; never execute Reflection here.
            # An optional context addition cannot invalidate a previously valid context.
            if reflection_advisory is not None:
                try:
                    augmented = {**context, 'reflection_review': reflection_advisory}
                    size = validate_context_size(augmented)
                except Exception:
                    pass
                else:
                    context = augmented
                    resolved.model_context_bytes = size
                    resolved.reflection_hint_consumed = True
            resolved.phase_seconds['context_projection'] = round(perf_counter() - started, 6)
            if model is None:
                model = OpenAIAdviceModel.from_env()
            calls = 1
            try:
                started = perf_counter()
                try:
                    draft = model.invoke(context, config=config)
                finally:
                    resolved.model_invoke_seconds = round(perf_counter() - started, 6)
            except AdviceAPIError as exc:
                if general or not can_degrade(exc):
                    raise
                try:
                    draft = fallback_draft(resolved)
                    if draft is None:
                        raise exc
                    advice = build_advice(resolved, draft, comparison)
                except AdviceContractError:
                    # Preserve original transport diagnosis if no verified
                    # fallback can be built. Never send an unvalidated draft.
                    raise exc from None
                if draft_sink is not None:
                    draft_sink(deepcopy(draft))
                return _result('partial', advice, resolved, calls=calls, comparison=comparison,
                               composition_mode='transport_fallback', transport_error=str(exc),
                               transport_details=getattr(exc, 'details', {}))
        started = perf_counter()
        try:
            advice, draft, repairs = compose_with_recovery(resolved, draft, comparison)
        finally:
            elapsed = perf_counter() - started
            resolved.phase_seconds['compose_total'] = round(elapsed, 6)
            timing = getattr(resolved, 'composition_timing', {})
            if 'builder_seconds' in timing:
                resolved.phase_seconds['builder_validate_render'] = round(timing['builder_seconds'], 6)
                resolved.phase_seconds['compose_other'] = round(max(0.0, elapsed - timing['builder_seconds']), 6)
        if draft_sink is not None:
            draft_sink(deepcopy(draft))
        partial = bool(resolved.blocked or resolved.omissions or
                       (comparison and comparison['status'] == 'not_comparable') or
                       (context.get('objective_coverage') or {}).get('status') == 'partial' or
                       any(b['status'] != 'completed' for b in resolved.advice_hierarchy['branches']) or
                       resolved.advice_hierarchy['synthesis']['coverage'] == 'partial')
        extra = {'draft_recovery': repairs, 'recovered_field_count': len(repairs)} if repairs else {}
        return _result('partial' if partial else 'draft_ready', advice, resolved, calls=calls, comparison=comparison, **extra)
    except AdviceBlocked as exc:
        return _result('needs_input' if exc.needs_input else 'blocked', None, resolved, code=exc.code, calls=calls, comparison=comparison)
    except (AdviceContractError, AdviceAPIError) as exc:
        extra = {'error_details': exc.details} if getattr(exc, 'details', None) else {}
        attempted_repairs = getattr(resolved, 'draft_recovery_attempts', None)
        if attempted_repairs:
            extra['draft_recovery_attempts'] = list(attempted_repairs)
        return _result('failed', None, resolved, code=str(exc), calls=calls, comparison=comparison, **extra)
    except Exception as exc:
        return _result('failed', None, resolved, code='ADVICE_ERROR:' + type(exc).__name__, calls=calls, comparison=comparison)


def run_safe_fallback(state, *, general=False, draft_sink=None) -> AdviceResult:
    resolved = comparison = None
    try:
        resolved, comparison = resolve_for_advice(state, general=general)
        draft = fallback_draft(resolved)
        if draft is None:
            return _result('blocked', None, resolved, code='FALLBACK_NO_VERIFIED_DISPLAY', comparison=comparison)
        advice = build_advice(resolved, draft, comparison)
        if draft_sink is not None:
            draft_sink(deepcopy(draft))
        return _result('partial', advice, resolved, comparison=comparison, composition_mode='safe_fallback')
    except AdviceBlocked as exc:
        return _result('needs_input' if exc.needs_input else 'blocked', None, resolved, code=exc.code, comparison=comparison)
    except Exception as exc:
        return _result('failed', None, resolved, code='FALLBACK_ERROR:' + type(exc).__name__, comparison=comparison)
