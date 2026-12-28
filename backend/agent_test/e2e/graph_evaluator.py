"""Run the real compiled consultation graph, with synthetic read-only user stores.

Only API transport/authentication and persistence are excluded. No gold answers
or model-output fixtures are provided to production agents. Fault injection is
an explicit, separately labelled case kind within the graph suite.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import re
import shutil
import tempfile
from threading import Lock
from time import perf_counter, monotonic_ns
from unittest.mock import patch
from uuid import uuid4

from ..common.metrics import check
from ..common.evaluation_budget import graph_budget, graph_budget_mode
from ..common.options import NotSupported
from ..common.report import record
from ..common.schema import safe_json
from ..common.trace import current_trace
from .flow import describe_turn, external_failure, first_problem
from .graph_checks import GOAL_GROUPS, SUCCESS, VERSION, grade_turn, pending, readability_issues, validate_case
from .stability import EXTERNAL


class SyntheticProfileDB:
    """Read-only, owner-scoped profile fixture. None is known missing, never zero."""

    def __init__(self, owner, profile):
        self.user_id = owner
        self.profile = deepcopy(profile)
        self.reads = []

    def get_profile_fields(self, fields):
        self.reads.append(list(fields))
        result = {}
        for path in fields:
            domain, field = path.split('.', 1)
            if domain not in ('basic_profile', 'financial_profile'):
                raise ValueError('E2E_UNKNOWN_PROFILE_DOMAIN')
            if field in self.profile.get(domain, {}):
                result.setdefault(domain, {})[field] = deepcopy(self.profile[domain][field])
        return result

    def get_profile_save_snapshot(self, fields):
        profiles = {}
        versions = {}
        for path in fields:
            domain, field = path.split('.', 1)
            profiles.setdefault(domain, {})[field] = deepcopy(self.profile.get(domain, {}).get(field))
            versions[domain] = 1 if domain in self.profile else None
        self.reads.append(list(fields))
        return {'user_id': str(self.user_id), 'profiles': profiles, 'versions': versions}

    def get_profile_change_snapshot(self, fields):
        """Same shape as the DB service: an absent row is absent, NULL stays None."""
        self.reads.append(list(fields))
        result = {}
        for path in fields:
            domain, field = path.split('.', 1)
            if domain in self.profile:
                result.setdefault(domain, {'version': 1})[field] = deepcopy(self.profile[domain].get(field))
        return result

    def save_validated_profile_fields(self, *args, **kwargs):
        raise AssertionError('E2E_PROFILE_WRITE_FORBIDDEN')

    def legacy_read(self, fields):
        profile = self.get_profile_fields(fields)
        statuses = {p: 'missing' if profile.get(p.split('.')[0], {}).get(p.split('.', 1)[1]) is None else 'available' for p in fields}
        return {'profile': profile, 'missing_info': [p for p, s in statuses.items() if s == 'missing'], 'field_status': statuses}


class EmptyMemory:
    """Empty synthetic account memory, not a mock success or real DB service."""

    def __init__(self, owner):
        self.owner = str(owner)
        self.reads = []

    def search_consultation_memories(self, request, *, authenticated_user_id, embedding_service=None):
        if str(authenticated_user_id) != self.owner:
            return {'retrieval_status': 'access_denied', 'retrieved': [], 'search_mode': request['search_mode']}
        self.reads.append(deepcopy(request))
        return {'retrieval_status': 'no_match', 'search_mode': request['search_mode'], 'retrieved': []}

    def legacy_read(self, request):
        self.reads.append(deepcopy(request))
        return {'retrieval_status': 'no_match', 'retrieved': []}

    def save_memory_records(self, *args, **kwargs):
        raise AssertionError('E2E_MEMORY_WRITE_FORBIDDEN')

    def ensure_memory_embedding(self, *args, **kwargs):
        raise AssertionError('E2E_MEMORY_EMBED_WRITE_FORBIDDEN')


class PlannerAudit:
    """Observe this baseline's actual search-planner HTTP attempts and reservations.

    No request contents, headers, API keys or model responses are recorded.
    Per-call ContextVar plus a lock allows same-instance overlap detection even
    when LangGraph runs several task_runner threads. This is intentionally scoped
    to AutoPlanner and is not advertised as a universal network audit.
    """

    def __init__(self):
        self.local = ContextVar('graph_e2e_planner_call', default=None)
        self.lock = Lock()
        self.active = {}
        from .usage import UsageAudit
        self.usage = UsageAudit()
        self.records = []

    def budget(self, mode=None):
        from agent.graph.execution_policy import ExecutionBudget
        audit = self

        class ObservedBudget(ExecutionBudget):
            def observe_response(self, role, response):
                return audit.usage.observe(role, response)

            def reserve(self, role, timeout):
                result = super().reserve(role, timeout)
                row = audit.local.get()
                if row is not None:
                    with audit.lock:
                        row['budget_reservations'] += 1
                return result

        return graph_budget(ObservedBudget, mode=mode)

    @contextmanager
    def observe(self):
        from agent.node_agents.search import planner
        original_call = planner.AutoPlanner.__call__
        original_open = planner.urlopen
        audit = self

        def call(instance, domain, question, **kwargs):
            row = {'domain': domain, 'http_attempts': 0, 'budget_reservations': 0, 'shared_overlap': False}
            key = id(instance)
            with audit.lock:
                others = audit.active.setdefault(key, [])
                if others and any(hasattr(instance, field) for field in ('last_calls', 'last_error_codes', 'usage')):
                    row['shared_overlap'] = True
                    for other in others:
                        other['shared_overlap'] = True
                others.append(row)
                audit.records.append(row)
            token = audit.local.set(row)
            try:
                return original_call(instance, domain, question, **kwargs)
            finally:
                audit.local.reset(token)
                with audit.lock:
                    # Identity matters: two concurrent observations can have equal values.
                    audit.active[key] = [x for x in audit.active[key] if x is not row]
                    if not audit.active[key]:
                        audit.active.pop(key)

        def open_request(*args, **kwargs):
            row = audit.local.get()
            if row is not None:
                with audit.lock:
                    row['http_attempts'] += 1
            return original_open(*args, **kwargs)

        with patch.object(planner.AutoPlanner, '__call__', call), patch.object(planner, 'urlopen', open_request):
            yield


class BindingAudit:
    def __init__(self, fault):
        self.fault = fault or {}
        self.records = []
        self.lock = Lock()

    def wrap(self, name, invoke):
        def observed(payload, config):
            from agent.graph.control import failed_output
            row = {'agent': name, 'input': safe_json(payload), 'fault_injected': name == self.fault.get('agent'),
                   'started_ns': monotonic_ns()}
            with self.lock:
                self.records.append(row)
            try:
                result = failed_output(payload, 'E2E_INJECTED_FAILURE') if row['fault_injected'] else invoke(payload, config)
                row['output'] = safe_json(result)
                return result
            except Exception as exc:
                row['error_type'] = type(exc).__name__
                raise
            finally:
                row['finished_ns'] = monotonic_ns()
        return observed

    def compile_graph(self):
        """Reuse production assembly, not a copied graph or cached global instance."""
        from agent.graph import runtime
        original = runtime.build_workflow

        def build(**kwargs):
            kwargs['agents'] = {name: replace(binding, invoke=self.wrap(name, binding.invoke))
                                for name, binding in kwargs['agents'].items()}
            return original(**kwargs)

        # Only compilation is patched. Production node, planner and graph code
        # run unchanged; no optional Langfuse handler exports test user data.
        with patch.object(runtime, 'build_workflow', build), patch.object(runtime, 'get_langfuse_handler', return_value=None):
            return runtime.get_workflow.__wrapped__()


def _ports(owner, db, memory, state, session, wires):
    from agent.profile.context_classification_api import OpenAIContextClassifier
    from agent.profile.fallback_extraction_api import OpenAIFallbackExtractor
    from agent.profile.scoped_extraction import OpenAIScopedExtractor
    from agent.profile.profile_persistence_service import ProfilePersistenceService
    from agent.profile.unified_profile_agent import UnifiedProfileAgent
    from agent.supervisor.services.chat_context import bind_chat_context
    from agent.supervisor.services.ports import SupervisorPorts

    class ReadOnlyPersistence(ProfilePersistenceService):
        def __init__(self):
            # Do not initialize real ProfileDBService or approval service.
            self.user_id = owner
            self.profile_db = db

        def process(self, *args, **kwargs):
            if kwargs.get('allow_save') is not False:
                raise ValueError('E2E_PROFILE_WRITE_FORBIDDEN')
            return super().process(*args, **kwargs)

    def factory(*, authenticated_user_id):
        if authenticated_user_id != owner:
            raise ValueError('E2E_OWNER_MISMATCH')
        return UnifiedProfileAgent(authenticated_user_id=owner, persistence_service=ReadOnlyPersistence(),
                                   memory_service=memory, classification_model=OpenAIContextClassifier.from_env(),
                                   fallback_model=OpenAIFallbackExtractor.from_env(),
                                   scoped_model=OpenAIScopedExtractor.from_env(), embedding_service=None)

    base = SupervisorPorts(get_profile_fields=db.legacy_read, retrieve_memory=memory.legacy_read,
                           load_memory_context=memory.legacy_read, load_advice_snapshot=session.load_advice)
    ports = bind_chat_context(base, authenticated_user_id=owner, state=state, agent_factory=factory)
    prepare = ports.prepare_context

    def observed(request):
        row = {'request': safe_json(request)}
        wires.append(row)
        try:
            response = prepare(request)
            row['response'] = safe_json(response)
            return response
        except Exception as exc:
            row['error_type'] = type(exc).__name__
            raise

    return replace(ports, prepare_context=observed)


def _script_answers(step, previous):
    """Use only questions.json values and actual emitted question IDs."""
    if 'answers' not in step:
        return None
    values = step['answers']
    questions = pending(previous or {})
    if not questions:
        raise ValueError('E2E_NO_PENDING_QUESTIONS')
    answers = {}
    for q in questions:
        if not all(f in values for f in q['fields']):
            raise ValueError('E2E_SCRIPT_MISSING_REQUESTED_FIELD')
        answers[q['id']] = {f: deepcopy(values[f]) for f in q['fields']}
    return answers


@contextmanager
def _internal_trace(opts, name):
    """Turn on the existing development trace for one graph call and keep its files.

    Nodes, ports, search plan/retrieve/select and Supervisor steps are already
    instrumented in production code; without this they are simply not recorded.
    Yields a dict that receives the saved path relative to the report folder.
    """
    saved = {}
    if opts.trace_level == 'off' or opts.out is None:
        yield saved
        return
    from agent.dev_evaluation import local_trace
    with tempfile.TemporaryDirectory(prefix='graph_e2e_') as tmp:
        with patch.object(local_trace, 'ROOT', Path(tmp)), patch.object(local_trace, 'level', lambda: opts.trace_level):
            try:
                yield saved
            finally:
                folder = opts.out / 'internal'
                try:
                    for source in Path(tmp).rglob('trace.*'):
                        folder.mkdir(exist_ok=True)
                        target = folder / (re.sub(r'[^A-Za-z0-9_-]', '_', name) + source.suffix)
                        shutil.move(str(source), target)
                        if source.suffix == '.jsonl':
                            saved['path'] = f'internal/{target.name}'
                except OSError as exc:
                    print(f'    [trace warning] internal trace: {type(exc).__name__}', flush=True)


def _registration(step, result, db, budget):
    """Same read-only proposal step the chat API runs after the graph. Never approves."""
    from agent.profile.explicit_registration import CONTRACT_ACTION, prepare_registration
    report = result.get('workflow_report') or {}
    if report.get('profile_action') != CONTRACT_ACTION or pending(result) or result.get('execution_plan'):
        return None
    status, proposal = prepare_registration(step['message'], result.get('turn_id'), result.get('consultation_id'),
                                            db.get_profile_change_snapshot, budget=budget)
    return {'status': status, 'proposal': safe_json(proposal)}


def _state_view(result):
    keys = ('consultation_id', 'turn_id', 'phase', 'intent', 'execution_plan', 'scenario_state',
            'pending_input', 'agent_results', 'review_results', 'superseded_results', 'final_advice',
            'advice_draft', 'workflow_report', 'agent_outbox', 'basic_profile_changes', 'financial_profile_changes')
    return safe_json({key: result[key] for key in keys if key in result})


def run(case, opts, *, attempt=1):
    if opts.mode != 'live' or not opts.allow_e2e:
        raise NotSupported('Graph E2E requires --mode live --allow-e2e; no HTTP server or E2E_SEED_PASSWORD required')
    validate_case(case)
    mode = graph_budget_mode(opts.graph_budget_mode)
    from api.consultation_followup_final import commit_turn, prepare_turn
    from api.consultation_sessions import ConsultationSessions
    from agent.dev_evaluation.local_trace import run_graph
    from agent.supervisor.engine.runtime import as_jsonable

    inp = deepcopy(case['input'])  # No expected data is passed into any service or model.
    profile = inp.get('profile', {})
    owner = uuid4()
    db, memory = SyntheticProfileDB(owner, profile), EmptyMemory(owner)
    bindings, planner = BindingAudit(inp.get('fault')), PlannerAudit()
    graph = bindings.compile_graph()
    sessions = ConsultationSessions()
    history, checks = [], []
    execution_error = None
    sid, prior = None, None
    start = perf_counter()
    log = current_trace()
    with planner.observe():
        for i, step in enumerate(inp['turns']):
            first_binding, first_planner = len(bindings.records), len(planner.records)
            first_db, first_memory = len(db.reads), len(memory.reads)
            budget, wires, internal = planner.budget(mode), [], {}
            try:
                answers = _script_answers(step, prior)
            except ValueError as exc:
                checks.append(check(f'turn_{i+1}:script', 'contract', False, actual=str(exc), critical=True))
                break
            with sessions.checkout(str(owner), sid) as session:
                sid = session.consultation_id
                state = {}
                boundary_stage = 'session_prepare'
                try:
                    state, partial = prepare_turn(session, step['message'], answers=answers, budget=budget,
                                                  clarification_reply=answers is not None)
                    # Match the production intake boundary: unresolved structured
                    # forms must not start the graph or spend a model call.
                    if answers is not None and pending(state):
                        checks.append(check(f'turn_{i+1}:intake_complete', 'contract', False,
                                            actual=[q['fields'] for q in pending(state)], critical=True))
                        break
                    boundary_stage = 'profile_port_bind'
                    ports = _ports(owner, db, memory, state, session, wires)
                    log.emit('e2e.graph_request', 'input', data={'turn_id': state['turn_id'], 'question': step['message'], 'answer_fields': sorted(step.get('answers', {}))}, message=f'Graph turn {i+1}', console=True)
                    boundary_stage = 'graph_invoke'
                    config = {'configurable': {'supervisor_ports': ports, 'execution_budget': budget}}
                    with _internal_trace(opts, f"{case['case_id']}_run{attempt}_turn{i+1}") as internal:
                        result = run_graph(graph.invoke, state, config, source='graph_e2e')
                    report = result.get('workflow_report') or {}
                    response = report.get('response') or {}
                    if report.get('status') in SUCCESS | {'waiting_for_user'} and isinstance(response.get('answer'), str) and response['answer']:
                        boundary_stage = 'session_commit'
                        commit_turn(session, step['message'], as_jsonable(result), deepcopy(response), partial_answers=partial,
                                    clarification_reply=answers is not None)
                except Exception as exc:
                    execution_error = {'turn_index': i+1, 'error_type': type(exc).__name__, 'stage': boundary_stage,
                                       'turn_id': state.get('turn_id'), 'invocations': deepcopy(bindings.records[first_binding:]),
                                       'profile_wires': deepcopy(wires), 'budget': budget.report(), 'internal_trace': internal.get('path'),
                                       'planner_observations': deepcopy(planner.records[first_planner:])}
                    checks.append(check(f'turn_{i+1}:graph_execution', 'contract', False, actual=type(exc).__name__, critical=True))
                    log.emit('e2e.graph_exception', 'error', data={'turn_index': i+1, 'error_type': type(exc).__name__}, message='Graph/session execution failed')
                    break
                observed = {'state': _state_view(result), 'invocations': deepcopy(bindings.records[first_binding:]),
                            'profile_wires': deepcopy(wires), 'budget': budget.report(),
                            'planner_observations': deepcopy(planner.records[first_planner:]),
                            'profile_storage_reads': len(db.reads) - first_db, 'memory_storage_reads': len(memory.reads) - first_memory,
                            'session_continuation': bool(session.continuation), 'internal_trace': internal.get('path'),
                            'registration': _registration(step, result, db, budget)}
                history.append(observed)
                prior = result
                log.emit('e2e.graph_return', 'return', data={'turn_id': result.get('turn_id'), 'status': report.get('status'),
                         'stages': [s.get('stage') for s in report.get('stages', [])],
                         'tasks': report.get('tasks'), 'llm_calls': observed['budget'].get('llm_calls'),
                         'planner_observations': observed['planner_observations']}, message=f'Graph turn {i+1} returned', console=True)
    # Oracle is read only after execution and never used to drive the next turn.
    flow = []
    for i, observed in enumerate(history):
        graded = grade_turn(observed, case['expected']['turns'][i], history[i-1] if i else None)
        flow.append(describe_turn(observed, graded))
        problem = first_problem(flow[-1])
        log.emit('e2e.flow', 'evaluation', data={'turn': i+1, 'first_problem': problem and problem['stage'], 'stages': flow[-1]},
                 message=f"Turn {i+1} first problem: {problem['label'] if problem else 'none'}", source='evaluation', console=True)
        for row in graded:
            row['name'] = f'turn_{i+1}:' + row['name']
            checks.append(row)
    # A turn that never ran must cost its goals instead of leaving the average.
    for i in range(len(history), len(inp['turns'])):
        checks.extend(check(f'turn_{i+1}:{group}_not_run', group, False, critical=True) for group in GOAL_GROUPS)
    checks.append(check('scripted_turn_count', 'contract', len(history) == len(inp['turns']), expected=len(inp['turns']), actual=len(history), critical=True))
    calls = sum(t['budget']['llm_calls'] for t in history)
    unaccounted = sum(max(0, r['http_attempts'] - r['budget_reservations']) for t in history for r in t['planner_observations'])
    metrics = {'turn_coverage': len(history) / len(inp['turns']), 'recorded_llm_calls': calls,
               'unaccounted_search_planner_http_calls': unaccounted, 'binding_invocations': sum(len(t['invocations']) for t in history),
               'verified_delivery_rate': sum(t['state'].get('workflow_report', {}).get('status') in SUCCESS and (t['state'].get('final_advice') or {}).get('validation') == 'passed' for t in history) / max(1, len(history))}
    rec = record(case, {'turns': history, 'boundary': VERSION, 'fault_injection': inp.get('fault'), 'execution_error': execution_error}, checks, metrics=metrics,
                 observations={'source': 'production_graph_synthetic_readonly_storage', 'boundary': VERSION,
                               'profile_memory_integration_measured': any(t['profile_wires'] for t in history), 'permanent_db_write_measured': False,
                               'llm_calls': calls, 'model_calls_scope': 'graph_budget_only', **planner.usage.report(calls),
                               'judge_calls': 0, 'turn_count': len(history), 'fault_injection': bool(inp.get('fault'))})
    rec['elapsed_seconds'] = round(perf_counter() - start, 4)
    rec['observations']['readability_issues_by_turn'] = [readability_issues(t) for t in history]
    rec['observations']['budget_policy'] = mode
    rec['observations']['budget_denied_attempts'] = sum(sum(d['count'] for d in t['budget'].get('denied_reservations', [])) for t in history)
    rec['observations']['budget_errors'] = [t['budget']['budget_error'] for t in history if t['budget'].get('budget_error')]
    rec['observations']['connection_failures'] = [t['state']['workflow_report']['connection_failure'] for t in history if t['state'].get('workflow_report', {}).get('connection_failure')]
    rec['capability'], rec['flow'] = case.get('capability'), flow
    outage = next(filter(None, map(external_failure, history)), None)
    # A recovered or irrelevant outage does not void an attempt that met every check.
    if outage and any(c['status'] == 'fail' for c in checks):
        rec.update(status='execution_error', error_type=EXTERNAL.upper(), error_stage='model_api', evaluation_issue=EXTERNAL)
        rec['observations']['external_failure'] = outage
    if execution_error:
        rec.update(status='execution_error', error_type=execution_error['error_type'], error_stage=execution_error['stage'])
    return rec
