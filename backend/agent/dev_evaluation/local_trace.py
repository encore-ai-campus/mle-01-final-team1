"""Request-local, bounded consultation observations for local and Langfuse sinks.

Only enabled in development. Summary never includes arbitrary string/number values;
explicit detail is for synthetic data, not anonymization. Call observers never change
returned objects, call counts, routing, state, DB writes or exceptions.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import is_dataclass, replace
from datetime import datetime, timezone, timedelta, date
from functools import wraps
from pathlib import Path
from threading import Lock
from time import perf_counter
from uuid import uuid4
from hashlib import sha256
import json
import logging
import math
import os
import re
import sys

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2] / 'logs' / 'consultation_trace'
CONFIG_KEY = 'local_consultation_trace_id'
PARENT_KEY = 'local_consultation_trace_parent'
SCHEMA = 'consultation.trace.v1'
MAX_EVENTS = 512
MAX_BYTES = 4 * 1024 * 1024
MAX_EVENT_BYTES = 48 * 1024
_MAX_DEPTH = 13
_MAX_ITEMS = 36
_MAX_NODES = 2200
_MAX_TEXT = 2400
_LOCK = Lock()
_RUNS = {}
_ACTIVE = ContextVar('local_consultation_trace', default=None)
_PARENT = ContextVar('local_consultation_trace_span', default=None)
_TASK = ContextVar('local_consultation_trace_task', default=None)
_KST = timezone(timedelta(hours=9))
_REDACT = '[REDACTED]'
_OMIT = '[OMITTED]'

# Only fixed structural enums/counters are exposed in summary. No raw user text,
# financial values, arbitrary reasons, field values, IDs or memory contents.
_ENUM_KEYS = frozenset('status phase kind type role agent domain node stage mode route operation outcome availability retrieval_status composition_status validation comparison_status assessment_scope source direction planning value_kind amount_basis rate_basis unit saving_type_code rate_type_code confirmation_action income_basis supervisor_route next_node plan_source memory_status tool_name tool'.split())
_ENUMS = frozenset('''running completed failed cancelled skipped pending partial waiting_for_user needs_input needs_check eligible ineligible active expired upcoming unknown missing not_loaded not_registered available unavailable invalid access_denied found no_match not_requested unsupported_scope error insufficient_input passed rejected revise draft_ready blocked not_available not_applicable not_comparable side_by_side comparable_metrics not_needed approved suggested not_suggested saved duplicate human user ai assistant system product policy fund profile memory supervisor final_advice general consultation planning executing composing submit_plan call_tool ask_user compose invalid continue read inspect prepare update retrieve_memory profile_agent prepare_scenarios recommendations facts mixed agent request agent_model agent_rules agent_recovery structured_conditions vector_with_profile_filters public_rate guided_savings guided_deposit advanced followup semantic keyword hybrid graph exact auto desc asc boolean text number mapping sequence null catalog catalog_record policy_record user_reported profile_snapshot conditional estimated actual assumed planned month KRW KRW/month %/year S M confirm consult_only net gross current_user_report_for_consultation_only entry context_loader plan_validator dispatcher task_runner skip_unavailable collector replan_execution replan_review final_advice_stage output_guard renderer ask_user clarify_work safe_fallback comparison initial_memory prior_advice_snapshot reason tools plan finalize return error template_route requirements_gate template_compile context_join calculate_savings_principal calculate_deposit_allocation calculate_savings_maturity calculate_deposit_maturity calculate_loan_repayment project_future_assets'''.split())
_COUNTS = frozenset('count dropped_events rank limit candidate_limit fact_limit requested_limit retrieved_count reviewed_count selected_count excluded_count unknown_filter_count fact_count candidate_count plan_revision revision tool_calls reason_calls model_calls llm_calls total_tokens input_tokens output_tokens cached_input_tokens reasoning_tokens reference_count elapsed_ms duration_ms elapsed_seconds retries retry_count advice_attempts size'.split())
_BOOL_KEYS = frozenset('is_temporary change_requested request_profile_confirmation clarification_reply reused general_route adaptive conditions_complete benefits_complete profile_saved repairable advice_repairable fallback_attempted'.split())
_FIELD_KEYS = frozenset('fields required_fields optional_fields needed_fields missing_info missing_required_fields missing_optional_fields writes'.split())
_FIELDS = frozenset('''birth_date age region_sido region_sigungu employment_status household_size owns_home marital_status goals risk_tolerance available_assets_krw total_assets_krw total_debt_krw monthly_net_income_krw annual_gross_income_krw monthly_living_expenses_krw monthly_debt_payment_krw reported_monthly_savings_capacity_krw holdings liabilities policy_benefits monthly_contribution_krw term_months principal_krw deposit_total_krw emergency_reserve_krw target_amount_krw initial_savings_krw horizon_months loan_amount_krw contract_name contract_rate_pct contract_principal_krw contract_monthly_krw contract_term_months contract_elapsed_months early_termination_terms product_type rate_option_id base_rate max_rate min_rate average_rate'''.split())
# Common contract keys. Unknown keys in summary are counted, not revealed.
_STRUCT = frozenset('''input output arguments kwargs data request result response question user_query objective instruction messages content summary reason title body answer status phase kind type role agent domain stage mode route operation outcome availability retrieval_status composition_status validation comparison_status assessment_scope source direction planning value_kind amount_basis rate_basis unit saving_type_code rate_type_code confirmation_action income_basis profile profile_view basic_profile financial_profile current_profile supplied_profile field_status missing_inputs ambiguities extracted_info changes intent consultation_context consultation_inputs facts supplied_values search_spec search_criteria filters sort targets fact_fields product_types retrieval review_focus review_constraints selected selected_rate_option_id search_meta executed_spec plan_source candidates hits benefits key_attributes rate_options eligibility conditions matched_conditions unmatched_conditions unverified_conditions review_checks selected_rate_option_id source_id product_id policy_id candidate_id evidence_refs evidence_ref name category product_type policy_category warnings needed_fields upstream_results agent_results execution_plan tasks depends_on task_id run_id plan_revision scenario_id scenario_state scenarios revision acceptance review_results issues agent_outbox pending_input workflow_report stages stage_deltas writes delta output_guard composition template_gate contract_intake execution input_availability candidate_delivery clarification_origin diagnostics final_advice advice_draft sections metrics calculations provenance parameters series schedule asset_snapshots goal_results missing_requirements comparison comparisons candidate_cards dashboard profile_registration registration_count accepted_task_ids blocked_tasks omissions error_code error_type code node feedback query note task_ref consultation_ref turn_ref ref target_ref source_ref observations observation decision tool_name tool_input next_node fields required_fields optional_fields missing_info returned_fields memory retrieved memory_type memory_types memory_id metadata prior_advice_snapshot operation request_profile_confirmation clarification_reply answers profile_saved input_confirmation profile_save_unavailable count rank limit candidate_limit fact_limit requested_limit retrieved_count reviewed_count selected_count excluded_count unknown_filter_count fact_count candidate_count tool_calls reason_calls model_calls llm_calls total_tokens input_tokens output_tokens cached_input_tokens reasoning_tokens reference_count elapsed_ms duration_ms elapsed_seconds retries retry_count advice_attempts size is_temporary change_requested reused general_route adaptive conditions_complete benefits_complete repairable advice_repairable fallback_attempted value key label op domain search_specs clarification errors candidate_patch execution_waves scenario_execution profile_requested profile_status memory_status memory_reused parallel selected_calls aliases alias tool calculation_alias method calculation_evidence as_of'''.split()) | _FIELDS | _ENUM_KEYS | _COUNTS | _BOOL_KEYS | _FIELD_KEYS
# Reflection diagnostics are structural only; the transient advisory is never selected.
_ENUM_KEYS |= frozenset({'verdict', 'execution'})
_ENUMS |= frozenset({'reflection_stage', 'reviewed', 'shadow', 'off', 'active', 'budget_skipped',
                     'no_issue_detected', 'possible_issue', 'uncertain', 'PASS', 'ADVISORY', 'REPAIR',
                     'retry_admitted', 'confirmed_no_retry', 'shadow_confirmed', 'no_integrity_signal', 'not_confirmed', 'audit_unavailable'})
_COUNTS |= frozenset({'model_attempts', 'finding_count', 'suppressed_count', 'confirmed_count', 'affected_count'})
_BOOL_KEYS |= frozenset({'hint_staged', 'hint_consumed', 'hint_applied', 'reflection_hint_consumed', 'would_retry'})
_STRUCT |= _ENUM_KEYS | _COUNTS | _BOOL_KEYS | frozenset({'reflection', 'reflection_repair', 'integrity', 'usage', 'trigger_codes', 'signal_codes'})
# Fund calculation issues: only the argument name from the fixed Fund tool vocabulary,
# the machine error type (pydantic error type or internal CODE) and the issue origin.
# Never the free-text reason or a user value; anything else keeps the text summary.
_ISSUE_KEYS = frozenset({'issues', 'missing_requirements', 'missing_or_invalid_fields'})
_TOOL_ARGS = frozenset('''a_action a_keep_value_krw a_monthly_due_krw a_net_refund_krw additional_initial_cost_krw additional_monthly_expense_krw additional_monthly_income_krw after_term_months allocated_initial_krw amount_basis amount_krw annual_rate_pct as_of assume_other_assets_constant assumed_early_termination_rate_pct available_assets_krw available_cash_krw b_action b_keep_value_krw b_monthly_due_krw b_net_refund_krw benefit benefit_id benefits clawback_krw compounds_per_year confirmed_refund_krw contract_term_months contribution_timing delivery_type deposit_krw deposit_total_krw deposits effect_id elapsed_months eligible_expense_monthly_krw emergency_reserve_krw event_id events evidence_refs existing_debt_schedule existing_monthly_contribution_krw extra_repayment_fee_krw extra_repayment_permission fees_krw frequency goal_ref goals horizon_months housing_kind include_assumed include_assumed_benefits included_effect_ids initial_goal_assets_krw interest_krw interest_type jeonse_deposit_krw kind loan_annual_rate_pct loan_balance_krw loan_fees_krw loan_repayment_method loan_term_months loans max_months month monthly_budget_krw monthly_cash_support_krw monthly_contribution_krw monthly_debt_payment_krw monthly_free_budget_krw monthly_limit_krw monthly_living_expenses_krw monthly_net_income_krw monthly_payment_budget_krw monthly_rent_krw monthly_reserve_krw months new_monthly_debt_payment_krw own_funds_krw paid_months payment_count position_id positions post_goal_monthly_budget_krw prepayment_fee_krw prepayment_krw principal_krw principal_limit_krw priority rate_kind repayment_method savings savings_share_pct start_month status target_amount_krw target_date target_date_precision tax_rate_pct term_months terms total_assets_krw total_debt_krw usable_initial_support_krw usable_support_krw value_krw
    arguments input tool_name alias entity_ref candidate_terms candidate_goal_terms fact_option_terms rate_option_id rate_options rate_basis rate_type saving_type product_type record_status disclosure_month disclosure_id availability eligibility selected_rate_option_id base_rate max_rate min_rate average_rate repayment_type required_contribution_krw payment_timing duration_months financial_profile holdings liabilities upstream_results candidate_id fact_id facts deposit_principal_krw'''.split())
_ISSUE_SOURCES = frozenset({'input', 'supervisor', 'product', 'policy', 'profile'})
try:
    from typing import get_args as _get_args
    from pydantic_core.core_schema import ErrorType as _ErrorType
    _ERROR_TYPES = frozenset(_get_args(_ErrorType))
except ImportError:  # pragma: no cover - pydantic is a backend dependency
    _ERROR_TYPES = frozenset({'missing', 'literal_error', 'extra_forbidden', 'int_parsing', 'int_type',
                              'float_parsing', 'decimal_parsing', 'greater_than_equal', 'less_than_equal'})
_SENSITIVE = frozenset('''user_id authenticated_user_id owner_id account_id account_number bank_account account_no phone phone_number email address street_address resident_registration_number ssn birth_date birthday full_name username real_name password passwd secret api_key token access_token refresh_token authorization cookie session_cookie jwt jwt_secret_key baseline_ref change_baseline new_version embedding semantic_embedding vector prompt system_prompt reasoning chain_of_thought private_key db_uri neo4j_uri database_url connection_string current_user supervisor_ports execution_budget configurable config'''.split())
_SENSITIVE_PARTS = ('password', 'passwd', 'api_key', 'secret', 'access_token', 'refresh_token', 'authorization', 'private_key', 'embedding', 'credential', 'cookie', 'chain_of_thought')
_PATTERNS = (
    r'(?i)\b(?:sk|ghp|gho|ghs|github_pat|pk_live|sk_live)[-_][A-Za-z0-9_-]{8,}\b',
    r'(?i)\bbearer\s+[A-Za-z0-9._~-]{8,}',
    r'(?i)\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b',
    r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}',
    r'(?<!\d)\d{6}\s*[- ]?\s*[1-8]\d{6}(?!\d)',
    r'(?<!\d)(?:\+82[- ]?10|01[016789])[- ]?\d{3,4}[- ]?\d{4}(?!\d)',
    r'(?<!\d)\d{2,6}(?:[- ]\d{2,6}){2,5}(?!\d)',
    r'(?<!\d)\d{10,}(?!\d)',
    r'(?i)\b(?:postgres(?:ql)?|neo4j(?:\+s|\+ssc)?|bolt(?:\+s|\+ssc)?|mysql|redis)://[^\s"\']+',
    r'(?i)\b(?:password|passwd|api[_-]?key|secret|access[_-]?token|refresh[_-]?token)\s*[:=]\s*[^\s,;]+',
)
_REDACTIONS = tuple(re.compile(p) for p in _PATTERNS)
_SAFE_FIELD = re.compile(r'^(?:(?:basic|financial)_profile\.)?[a-z][a-z0-9_]{0,79}$')


def level():
    if os.getenv('APP_ENV', '').strip().lower() != 'development':
        return 'off'
    value = os.getenv('CONSULTATION_TRACE_LEVEL', 'summary').strip().lower()
    return value if value in ('summary', 'detail') else 'off'


def _console_enabled():
    return os.getenv('CONSULTATION_TRACE_CONSOLE', 'false').strip().lower() in ('1', 'true', 'yes', 'on')


def _alias(value):
    # Server-generated opaque consultation/turn IDs, not account/user identifiers.
    if isinstance(value, str) and value:
        return sha256(value.encode('utf-8', errors='replace')).hexdigest()[:16]
    return None


def _safe_field(value):
    return isinstance(value, str) and bool(_SAFE_FIELD.fullmatch(value)) and value.rsplit('.', 1)[-1] in _FIELDS


def _issue_field(value):
    """A Fund argument path built only from the fixed vocabulary (e.g. goals.0.term_months)."""
    if not isinstance(value, str) or not value or len(value) > 120:
        return False
    if value.startswith('required_tool:'):
        return bool(re.fullmatch(r'[a-z][a-z0-9_]{0,63}', value.removeprefix('required_tool:')))
    parts = value.split('.')
    return (len(parts) <= 5 and parts[0] in _TOOL_ARGS
            and all(p in _TOOL_ARGS or re.fullmatch(r'\d{1,3}', p) for p in parts))


def _issue_token(key, value):
    if value is None:
        return None
    if key == 'field' and _issue_field(value):
        return value
    if key == 'reason' and isinstance(value, str) and (
            value in _ERROR_TYPES or re.fullmatch(r'[A-Z][A-Z0-9_:]{0,79}', value)):
        return value
    if key == 'source' and value in _ISSUE_SOURCES:
        return value
    return {'type': 'text', 'chars': len(value)} if isinstance(value, str) else '[redacted]'


def _key_sensitive(key):
    low = key.lower().replace('-', '_')
    return low in _SENSITIVE or any(p in low for p in _SENSITIVE_PARTS)


def _text(value):
    # Remove secrets before clipping. Do not log raw exception text.
    # Cap regex workload even for maliciously long strings, without emitting a
    # potentially partial secret at the cut boundary.
    if len(value) > 16_000:
        return '[TEXT OMITTED: oversized]'
    value = ''.join(c if c.isprintable() or c in '\n\t' else ' ' for c in value)
    for pattern in _REDACTIONS:
        value = pattern.sub(_REDACT, value)
    return value if len(value) <= _MAX_TEXT else value[:_MAX_TEXT] + ' [TRUNCATED]'


def _project(value, trace_level, *, max_items=_MAX_ITEMS, max_nodes=_MAX_NODES):
    """Bounded data projection, no arbitrary repr(), no mutation."""
    budget = [max_nodes]
    flags = {'truncated': False, 'redacted': False}

    def walk(v, key='', depth=0):
        budget[0] -= 1
        if budget[0] < 0 or depth > _MAX_DEPTH:
            flags['truncated'] = True
            return _OMIT
        if v is None:
            return None
        if isinstance(v, Mapping):
            out = {}
            omitted = 0
            for idx, (k, x) in enumerate(v.items()):
                if idx >= max_items or budget[0] <= 0:
                    flags['truncated'] = True
                    omitted += max(0, len(v) - idx)
                    break
                if not isinstance(k, str) or _key_sensitive(k):
                    flags['redacted'] = True
                    omitted += 1
                    continue
                if k in ('consultation_id', 'turn_id'):
                    out[k.replace('_id', '_ref')] = _alias(x)
                    continue
                if trace_level == 'summary' and key in _ISSUE_KEYS and k in ('field', 'reason', 'source'):
                    out[k] = _issue_token(k, x)
                    continue
                if trace_level == 'summary' and k not in _STRUCT and not _safe_field(k):
                    # Preserve mapping size; unknown dictionary keys can be private text.
                    omitted += 1
                    continue
                clean = _text(k) if trace_level == 'detail' else k
                if clean != k:
                    flags['redacted'] = True
                    omitted += 1
                    continue
                out[clean] = walk(x, k, depth + 1)
            if omitted:
                out['_omitted_fields'] = omitted
            return out
        if isinstance(v, (list, tuple)):
            if trace_level == 'summary' and key in _FIELD_KEYS:
                names = [x for x in v[:max_items] if _safe_field(x) or _issue_field(x)]
                return {'count': len(v), 'known_fields': names}
            # Small lists of structural objects are useful in summary. No text
            # or number contents of unknown scalar lists are included.
            size = len(v)
            if trace_level == 'summary':
                if not size or not any(isinstance(x, Mapping) for x in v[:max_items]):
                    return {'count': size}
                n = min(size, 6)
            else:
                n = min(size, max_items)
            if n < size:
                flags['truncated'] = True
            items = [walk(v[i], key, depth + 1) for i in range(n)]
            if trace_level == 'summary' or n < size:
                return {'count': size, 'items': items}
            return items
        if isinstance(v, bool):
            return v if trace_level == 'detail' or key in _BOOL_KEYS else '[boolean]'
        if isinstance(v, (int, float)):
            if isinstance(v, float) and not math.isfinite(v):
                return '[nonfinite]'
            if trace_level == 'detail' or key in _COUNTS:
                return v
            return '[number]'
        if isinstance(v, str):
            if trace_level == 'detail':
                # Public, catalog-shaped policy IDs are not account numbers. Keep
                # their exact identity at the explicitly named catalog fields only.
                if key in ('source_id', 'policy_id', 'candidate_id', 'benefit_id') and re.fullmatch(r'(?:policy:)?\d{20}(?::\d{3})?', v):
                    return v
                clean = _text(v)
                flags['redacted'] |= _REDACT in clean
                flags['truncated'] |= '[TRUNCATED]' in clean or '[TEXT OMITTED' in clean
                return clean
            if (key in _ENUM_KEYS or _safe_field(key)) and v in _ENUMS:
                return v
            if key in ('error_type', 'error_code', 'supervisor_error_code', 'code') and len(v) <= 80:
                if re.fullmatch(r'[A-Z][A-Z0-9_:]{0,79}', v) or re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:Error|Exception|Interrupt|Timeout)', v):
                    return _text(v)
            if key in ('task_id', 'run_id', 'scenario_id', 'memory_id', 'candidate_id', 'source_id', 'product_id', 'policy_id'):
                return {'ref': _alias(v)}
            return {'type': 'text', 'chars': len(v)}
        if isinstance(v, (date, datetime)):
            return v.isoformat() if trace_level == 'detail' else '[date]'
        # Never invoke an SDK object serializer or arbitrary repr().
        return '[object]'

    return walk(value), flags


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _pick(value, keys):
    v = _mapping(value)
    return {k: v[k] for k in keys if k in v}


def _messages(state):
    result = []
    value = _mapping(state).get('messages') or []
    if isinstance(value, (list, tuple)):
        for m in value[-4:]:
            if isinstance(m, Mapping):
                role, content = m.get('type', m.get('role')), m.get('content')
            else:
                role, content = getattr(m, 'type', None), getattr(m, 'content', None)
            if role in ('user', 'human', 'assistant', 'ai') and isinstance(content, str):
                result.append({'role': role, 'content': content})
    return result


def _report(value):
    v = _mapping(value)
    fields = ('status', 'supervisor_route', 'template_gate', 'contract_intake', 'acceptance',
              'composition', 'composition_status', 'output_guard', 'reflection', 'reflection_repair', 'general_route', 'advice_attempts',
              'fallback_attempted', 'partial_followup', 'supervisor_error_code', 'input_availability')
    out = _pick(v, fields)
    for k in ('stages', 'stage_deltas', 'replans', 'waves'):
        items = v.get(k)
        if isinstance(items, list) and items:
            out[k] = items[-1:]
    return out


def _state_input(state, *, full=False):
    out = _pick(state, ('consultation_id', 'turn_id', 'phase', 'intent', 'consultation_context',
                        'basic_profile', 'financial_profile', 'memory', 'pending_input', 'scenario_state', 'execution_plan'))
    out['messages'] = _messages(state)
    if full:
        out.update(_pick(state, ('agent_results', 'review_results', 'final_advice', 'advice_draft')))
    return out


def _graph_output(result):
    out = _pick(result, ('consultation_id', 'turn_id', 'phase', 'final_advice', 'pending_input'))
    r = _mapping(_mapping(result).get('workflow_report'))
    out['workflow_report'] = _report(r)
    out['response'] = _pick(r.get('response'), ('answer', 'questions', 'candidate_cards', 'comparisons', 'dashboard'))
    out['execution'] = _pick(r.get('execution'), ('status', 'route', 'llm_calls', 'elapsed_ms', 'events', 'diagnostics'))
    return out


def _node_input(node, state):
    if node == 'task_runner':
        return {'agent': _mapping(state).get('agent'), 'input': _mapping(state).get('agent_input')}
    if node in ('supervisor', 'final_advice_stage', 'safe_fallback', 'output_guard'):
        return _state_input(state, full=node != 'supervisor')
    return _pick(state, ('phase', 'execution_plan', 'pending_input')) if node in ('plan_validator', 'dispatcher') else _pick(state, ('phase',))


def _node_output(node, state, result):
    update = result if isinstance(result, Mapping) else getattr(result, 'update', None)
    update = _mapping(update)
    if node == 'task_runner':
        return _pick(update, ('agent_outbox',))
    # Reuse the existing delta logic. It reads but never modifies State.
    from agent.graph.state_delta import summarize
    out = {'delta': summarize(state, update)}
    goto = getattr(result, 'goto', None)
    if isinstance(goto, str):
        out['next_node'] = goto
    if node == 'supervisor':
        out.update(_pick(update, ('intent', 'execution_plan', 'pending_input', 'memory', 'consultation_context', 'scenario_state')))
    elif node in ('final_advice_stage', 'safe_fallback', 'output_guard'):
        out.update(_pick(update, ('final_advice', 'advice_draft', 'phase')))
    elif node == 'collector':
        out.update(_pick(update, ('review_results',)))
    elif node == 'context_loader':
        # Do not copy an entire authentication/session snapshot.
        out.update(_pick(update, ('basic_profile', 'financial_profile', 'memory')))
    if 'workflow_report' in update:
        out['workflow_report'] = _report(update['workflow_report'])
    return out


def _task_identity(node, state):
    if node != 'task_runner':
        return None
    state = _mapping(state)
    item = _mapping(state.get('agent_input'))
    return {**_pick(item, ('task_id', 'run_id', 'plan_revision', 'scenario_id')), 'agent': state.get('agent')}


def _api_input(body):
    keys = ('message', 'consultation_id', 'answers', 'clarification_reply', 'request_profile_confirmation', 'confirmation_action', 'income_basis')
    result = {k: getattr(body, k, None) for k in keys}
    result['question'] = result.pop('message')
    return result


def _api_output(result):
    r = _mapping(result)
    return {**_pick(r, ('status', 'error_code', 'consultation_id', 'pending_input', 'final_advice')),
            'response': _pick(r.get('response'), ('answer', 'questions', 'candidate_cards', 'comparisons', 'dashboard', 'profile_saved', 'profile_save_unavailable')),
            'execution': _pick(r.get('execution'), ('status', 'route', 'clarification_origin', 'elapsed_ms', 'llm_calls', 'events', 'tasks', 'candidate_delivery', 'profile_registration', 'diagnostics')),
            'registration_count': len(r.get('profile_registration_suggestions') or [])}


_BUSINESS_STATUSES = frozenset('running completed failed cancelled skipped pending partial waiting_for_user needs_input needs_check eligible ineligible draft_ready blocked not_available passed rejected revise found no_match access_denied unavailable approved suggested not_suggested'.split())


def _result_status(data):
    """An observed status, never a guessed success from phase=return."""
    d = _mapping(data)
    candidates = [d.get('status'), d.get('retrieval_status')]
    report = _mapping(d.get('workflow_report'))
    candidates.append(report.get('status'))
    stages = report.get('stages') or []
    if isinstance(stages, list) and stages:
        candidates.append(_mapping(stages[-1]).get('status'))
    outbox = d.get('agent_outbox') or []
    if isinstance(outbox, list) and outbox:
        candidates.append(_mapping(outbox[0]).get('status'))
    candidates.extend((d.get('phase'), d.get('outcome')))
    return next((v for v in candidates if isinstance(v, str) and v in _BUSINESS_STATUSES), None)


class Trace:
    """One request, optional local files and cloud sink, serialized worker sequence."""
    def __init__(self, trace_level, source):
        self.id = 'trace_' + uuid4().hex
        self.level = trace_level
        self.source = source
        self.console = trace_level != 'off' and _console_enabled()
        self.lock = Lock()
        self.seq = 0
        self.size = 0
        self.dropped = 0
        self.closed = False
        self.started = perf_counter()
        self.cloud = None
        self.folder = self.json_file = self.md_file = None
        if trace_level == 'off':
            return
        stamp = datetime.now(_KST)
        self.folder = ROOT / stamp.strftime('%Y-%m-%d') / (stamp.strftime('%H%M%S') + '_' + self.id)
        self.folder.mkdir(parents=True, exist_ok=False, mode=0o700)
        try:
            self.json_file = self._open('trace.jsonl')
            self.md_file = self._open('trace.md')
            self.md_file.write(f'# Consultation trace\n\n- ID: {self.id}\n- Level: {trace_level}\n- Source: {source}\n- Detail is not anonymized. Synthetic development data only.\n- Input/return are observed call boundaries, not hidden reasoning.\n')
            self.md_file.flush()
        except Exception:
            for f in (self.json_file, self.md_file):
                if f is not None:
                    f.close()
            raise

    def _open(self, filename):
        fd = os.open(self.folder / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        return os.fdopen(fd, 'w', encoding='utf-8', newline='\n')

    def _announce(self, text):
        if self.console:
            # No user payload, credentials, arbitrary model text or exception detail.
            try:
                print(text, file=sys.stderr, flush=True)
            except Exception:
                pass

    def _write_md(self, row):
        if self.md_file is None:
            return
        try:
            phase = row['phase']
            duration = f" · {row['duration_ms']} ms" if 'duration_ms' in row else ''
            self.md_file.write(f"\n## {row['seq']:04d} · {row['event']} / {phase}{duration}\n\n")
            self.md_file.write(f"- Time: {row['timestamp']}\n- Span: `{row.get('span_id') or '-'}`\n- Parent: `{row.get('parent_span_id') or '-'}`\n")
            if 'result_status' in row:
                self.md_file.write(f"- Observed status: {row['result_status']}\n")
            if 'task' in row:
                self.md_file.write('\nTask identity:\n\n    ' + json.dumps(row['task'], ensure_ascii=False) + '\n')
            if row.get('truncated') or row.get('redacted'):
                self.md_file.write('- Data limited/redacted; see event flags.\n')
            # Indented code blocks cannot be broken out by Markdown in user text.
            self.md_file.write('\n' + '\n'.join('    ' + line for line in json.dumps(row.get('data'), ensure_ascii=False, indent=2).splitlines()) + '\n')
            self.md_file.flush()
        except Exception as exc:
            LOG.warning('Local trace Markdown unavailable: %s', type(exc).__name__)
            try:
                self.md_file.close()
            except Exception:
                pass
            self.md_file = None

    def emit(self, event, phase, data=None, *, span_id=None, parent_span_id=None, task=None, duration_ms=None, terminal=False):
        try:
            with self.lock:
                if self.closed or self.json_file is None:
                    return
                if not terminal and (self.seq >= MAX_EVENTS - 1 or self.size >= MAX_BYTES - MAX_EVENT_BYTES):
                    self.dropped += 1
                    return
                if terminal:
                    data = {**_mapping(data), 'dropped_events': self.dropped}
                projected, flags = _project(data, self.level)
                if len(json.dumps(projected, ensure_ascii=False).encode('utf-8')) > MAX_EVENT_BYTES:
                    # Keep a bounded prefix of actual detail before resorting to a
                    # structure-only fallback. Do not cut a JSON string mid-byte.
                    projected, smaller_flags = _project(data, self.level, max_items=8, max_nodes=450)
                    flags['redacted'] |= smaller_flags['redacted']
                    flags['truncated'] = True
                    if len(json.dumps(projected, ensure_ascii=False).encode('utf-8')) > MAX_EVENT_BYTES:
                        projected, summary_flags = _project(data, 'summary', max_items=8, max_nodes=450)
                        flags['redacted'] |= summary_flags['redacted']
                        projected = {'note': 'Detail exceeded the byte limit; structural fallback.', 'summary': projected}
                    if len(json.dumps(projected, ensure_ascii=False).encode('utf-8')) > MAX_EVENT_BYTES:
                        projected = {'note': 'Event data exceeded the byte limit; not copied.'}
                self.seq += 1
                row = {'schema_version': SCHEMA, 'seq': self.seq, 'trace_id': self.id, 'source': self.source,
                       'level': self.level, 'timestamp': datetime.now(timezone.utc).isoformat(timespec='microseconds'),
                       'event': event, 'phase': phase, 'span_id': span_id, 'parent_span_id': parent_span_id,
                       'data': projected, **flags}
                if task:
                    row['task'], task_flags = _project(task, self.level)
                    row['redacted'] |= task_flags['redacted']
                    row['truncated'] |= task_flags['truncated']
                if phase in ('return', 'event'):
                    status = _result_status(data)
                    if status is not None:
                        row['result_status'] = status
                if duration_ms is not None:
                    row['duration_ms'] = duration_ms
                line = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n'
                self.json_file.write(line)
                self.json_file.flush()
                self.size += len(line.encode('utf-8'))
                self._write_md(row)
                agent = _mapping(task).get('agent')
                agent_label = f' [{agent}]' if agent in ('product', 'policy', 'fund', 'profile', 'supervisor', 'final_advice') else ''
                result_label = f" ({row['result_status']})" if 'result_status' in row else ''
                self._announce(f'[TRACE {self.id[-8:]} #{self.seq:03d}]{agent_label} {event} {phase}{result_label}' + (f' {duration_ms}ms' if duration_ms is not None else ''))
                if terminal:
                    self.closed = True
        except Exception as exc:
            # Primary sink failed. Disable it without affecting the business call.
            LOG.warning('Local consultation trace write failed: %s', type(exc).__name__)
            try:
                with self.lock:
                    if self.json_file is not None:
                        self.json_file.close()
                        self.json_file = None
            except Exception:
                pass

    def finish(self, status):
        try:
            self.emit('trace.finish', 'event', {'status': status}, duration_ms=round((perf_counter() - self.started) * 1000, 2), terminal=True)
        finally:
            with _LOCK:
                _RUNS.pop(self.id, None)
            with self.lock:
                self.closed = True
                for f in (self.json_file, self.md_file):
                    if f is not None:
                        try:
                            f.close()
                        except Exception:
                            pass
            if self.folder is not None:
                self._announce(f'[TRACE {self.id[-8:]}] saved: {self.folder}')
                LOG.info('Local consultation trace: %s', self.folder)


def _new(source):
    """Independent sinks; neither needs a new environment setting or extra invocation."""
    try:
        chosen = level()
        try:
            trace = Trace(chosen, source)
        except Exception as exc:
            LOG.warning('Local consultation trace unavailable: %s', type(exc).__name__)
            # A local disk problem must not disable the independent cloud sink.
            trace = Trace('off', source)
        try:
            from services.consultation_io import CloudRun
            trace.cloud = CloudRun.create(trace.id, source)
        except Exception as exc:
            LOG.warning('Consultation Langfuse unavailable: %s', type(exc).__name__)
        if trace.level == 'off' and trace.cloud is None:
            return None
        with _LOCK:
            _RUNS[trace.id] = trace
        return trace
    except Exception as exc:
        LOG.warning('Consultation trace unavailable: %s', type(exc).__name__)
        return None


def _cfg():
    try:
        from langgraph.config import get_config
        return get_config()
    except Exception:
        return {}


def trace_for_config(config=None):
    cfg = _mapping(_mapping(config).get('configurable'))
    token = cfg.get(CONFIG_KEY)
    if isinstance(token, str):
        with _LOCK:
            return _RUNS.get(token)
    active = _ACTIVE.get()
    return active if active is not None and not active.closed else None


def _capture(builder):
    try:
        return builder()
    except Exception:
        return {'status': 'unavailable'}


def _emit(trace, *args, **kwargs):
    try:
        trace.emit(*args, **kwargs)
    except Exception as exc:
        LOG.warning('Local consultation event unavailable: %s', type(exc).__name__)


def _observe(trace, event, call, before, after, *, parent=None, task=None):
    if trace is None or trace.closed:
        return call()
    if parent is None:
        parent = _PARENT.get() if _ACTIVE.get() is trace else None
    if task is None and _ACTIVE.get() is trace:
        task = _TASK.get()
    span = 'span_' + uuid4().hex[:16]
    start = perf_counter()
    active_token = _ACTIVE.set(trace)
    parent_token = _PARENT.set(span)
    task_token = _TASK.set(task)
    try:
        input_data = _capture(before)
        cloud = trace.cloud
        handle = cloud.open(event, span, parent, input_data, task) if cloud is not None else None
        _emit(trace, event, 'input', input_data, span_id=span, parent_span_id=parent, task=task)
        try:
            result = call()
        except BaseException as exc:
            error = {'error_type': type(exc).__name__, 'status': 'failed'}
            _emit(trace, event, 'error', {'error_type': type(exc).__name__}, span_id=span, parent_span_id=parent,
                       task=task, duration_ms=round((perf_counter() - start) * 1000, 2))
            if cloud is not None:
                cloud.complete(handle, error, failed=True)
            raise
        output_data = _capture(lambda: after(result))
        _emit(trace, event, 'return', output_data, span_id=span, parent_span_id=parent,
                   task=task, duration_ms=round((perf_counter() - start) * 1000, 2))
        if cloud is not None:
            cloud.complete(handle, output_data, failed=_capture(lambda: _result_status(output_data)) in ('failed', 'rejected', 'blocked'))
        return result
    finally:
        _TASK.reset(task_token)
        _PARENT.reset(parent_token)
        _ACTIVE.reset(active_token)


def _root(trace, call):
    if trace is None:
        return call()
    status = 'failed'
    try:
        result = call()
        status = 'completed'
        try:
            r = _mapping(result)
            report = _mapping(r.get('workflow_report'))
            candidate = r.get('status') or report.get('status') or r.get('phase')
            if isinstance(candidate, str) and candidate in _ENUMS:
                status = candidate
        except Exception:
            pass
        return result
    except BaseException as exc:
        if not isinstance(exc, Exception):
            status = 'cancelled'
        raise
    finally:
        try:
            trace.finish(status)
        except Exception as exc:
            LOG.warning('Local consultation trace close failed: %s', type(exc).__name__)


def trace_api(fn):
    """Decorate synchronous chat service, shared by POST and SSE. Never log auth."""
    @wraps(fn)
    def wrapped(body, *args, **kwargs):
        trace = _new('web_chat')
        if trace is None:
            return fn(body, *args, **kwargs)
        return _root(trace, lambda: _observe(trace, 'api.chat', lambda: fn(body, *args, **kwargs),
                                             lambda: _api_input(body), _api_output))
    return wrapped


def run_graph(invoke, state, config, *, source):
    """Use the existing single invocation/stream. Pass only string tokens to workers."""
    trace = trace_for_config(config)
    owned = trace is None
    if owned:
        trace = _new(source)
    if trace is None:
        return invoke(state, config)

    def execute():
        cfg = {**config, 'configurable': {**_mapping(config.get('configurable')),
                                        CONFIG_KEY: trace.id, PARENT_KEY: _PARENT.get()}}
        return invoke(state, cfg)

    def run():
        return _observe(trace, 'graph.invoke', execute, lambda: _state_input(state), _graph_output)

    return _root(trace, run) if owned else run()


def wrap_node(node, fn):
    """Existing registered node wrapper. No new LangGraph node or State field."""
    @wraps(fn)
    def wrapped(*args, **kwargs):
        cfg = kwargs.get('config')
        if cfg is None and len(args) > 1 and isinstance(args[1], Mapping):
            cfg = args[1]
        if cfg is None:
            cfg = _cfg()
        trace = trace_for_config(cfg)
        if trace is None:
            return fn(*args, **kwargs)
        parent = _mapping(_mapping(cfg).get('configurable')).get(PARENT_KEY)
        state = args[0] if args else kwargs.get('state')
        return _observe(trace, 'node.' + node, lambda: fn(*args, **kwargs),
                        lambda: _node_input(node, state), lambda out: _node_output(node, state, out),
                        parent=parent, task=_capture(lambda: _task_identity(node, state)))
    return wrapped


def _search_input(event, args, kwargs):
    if event == 'search.plan':
        return {**dict(zip(('domain', 'question'), args)), **kwargs}
    return {'request': args[0] if args else kwargs, **({'kwargs': kwargs} if args and kwargs else {})}


def _port_input(name, args, kwargs):
    if name in ('get_profile_fields', 'get_profile_change_snapshot'):
        return {'fields': args[0] if args else kwargs.get('fields')}
    return {'request': args[0] if args else kwargs, **({'kwargs': kwargs} if args and kwargs else {})}


def trace_callable(event, fn):
    """Wrap existing search planner/retriever/selector without changing the call."""
    @wraps(fn)
    def wrapped(*args, **kwargs):
        trace = _ACTIVE.get()
        if trace is None or trace.closed:
            return fn(*args, **kwargs)
        return _observe(trace, event, lambda: fn(*args, **kwargs),
                        lambda: _search_input(event, args, kwargs), lambda result: result)
    return wrapped


def supervisor_sink(trace):
    """Structured Supervisor callback; emitted events are real observations."""
    parent = _PARENT.get()

    def sink(event):
        if trace is not None and isinstance(event, Mapping):
            # Node name itself is a fixed server code. Store the event in data,
            # not a model-provided field as the JSON/Markdown heading.
            step_parent = _PARENT.get() or parent
            _emit(trace, 'supervisor.step', 'event', event, parent_span_id=step_parent)
            if trace.cloud is not None:
                trace.cloud.event('supervisor.step', step_parent, event)
    return sink


def trace_ports(ports, trace=None):
    """Wrap only existing authenticated, request-bound read/prepare ports.

    Closures retain the trace and parent across Supervisor ThreadPoolExecutor
    calls. No additional DB calls, auth arguments or profile writes.
    """
    trace = trace if trace is not None else _ACTIVE.get()
    if trace is None or trace.closed or not is_dataclass(ports):
        return ports
    try:
        parent = _PARENT.get()
        changes = {}
        for name in ('profile_agent', 'get_profile_fields', 'get_profile_change_snapshot',
                     'retrieve_memory', 'load_memory_context', 'load_advice_snapshot', 'prepare_context'):
            fn = getattr(ports, name, None)
            if not callable(fn):
                continue

            def bind(name, fn):
                @wraps(fn)
                def wrapped(*args, **kwargs):
                    return _observe(trace, 'port.' + name, lambda: fn(*args, **kwargs),
                                    lambda: _port_input(name, args, kwargs), lambda result: result,
                                    parent=_PARENT.get() if _ACTIVE.get() is trace else parent)
                return wrapped

            changes[name] = bind(name, fn)
        return replace(ports, **changes) if changes else ports
    except Exception as exc:
        LOG.warning('Local trace port wrapping unavailable: %s', type(exc).__name__)
        return ports
