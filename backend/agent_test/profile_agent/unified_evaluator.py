"""Unified Profile evaluation: real agent/adapter, independently seeded I/O doubles.

Storage is never connected to PostgreSQL. Live uses real classification/extraction
models; fixture replays only model classifications, not the Profile result.
"""
from copy import deepcopy
from datetime import date, datetime
from unittest.mock import patch
from uuid import UUID, uuid4

from ..common.metrics import check, exact
from ..common.report import record
from ..common.trace import current_trace
from ..common.diagnostics import error_details

OWNER = UUID('00000000-0000-4000-8000-000000000001')
FOREIGN = UUID('00000000-0000-4000-8000-000000000002')


class ProfileStore:
    def __init__(self, inp, owner):
        self.user_id = owner
        self.profile = deepcopy(inp.get('profile', {}))
        self.read_failure = inp.get('profile_read_failure', False)
        self.reads = []
        self.snapshots = []
        self.writes = []

    def get_profile_fields(self, fields):
        self.reads.append(list(fields))
        if self.read_failure:
            raise RuntimeError('Synthetic profile read failure')
        result = {}
        for path in fields:
            domain, field = path.split('.', 1)
            if field in self.profile.get(domain, {}):
                result.setdefault(domain, {})[field] = deepcopy(self.profile[domain][field])
        return result

    def get_profile_save_snapshot(self, fields):
        self.snapshots.append(list(fields))
        if self.read_failure:
            raise RuntimeError('Synthetic snapshot read failure')
        profiles, versions = {}, {}
        for path in fields:
            domain, field = path.split('.', 1)
            profiles.setdefault(domain, {})[field] = deepcopy(self.profile.get(domain, {}).get(field))
            versions[domain] = 1 if domain in self.profile else None
        return {'user_id': str(self.user_id), 'profiles': profiles, 'versions': versions}

    def save_validated_profile_fields(self, *args, **kwargs):
        self.writes.append({'operation': 'save_validated_profile_fields'})
        raise AssertionError('prepare_context must not persist profile fields')


class MemoryStore:
    """Owner-scoped storage boundary only. Actual relevance/record policy is production code."""
    def __init__(self, inp, owner):
        self.owner = str(owner)
        self.catalog = deepcopy(inp.get('memory_catalog', []))
        self.read_status = inp.get('memory_read_status')
        self.searches, self.writes, self.embeddings = [], [], []
        self.saved = {}

    def search_consultation_memories(self, request, *, authenticated_user_id, embedding_service=None):
        self.searches.append({'request': deepcopy(request), 'owner': str(authenticated_user_id)})
        if str(authenticated_user_id) != self.owner or self.read_status == 'access_denied':
            return {'retrieval_status': 'access_denied', 'retrieved': [], 'search_mode': request['search_mode']}
        if self.read_status == 'failed':
            raise RuntimeError('Synthetic memory read failure')
        rows = [deepcopy(row['record']) for row in self.catalog if row.get('owner', self.owner) == self.owner]
        return {'retrieval_status': 'found' if rows else 'no_match', 'retrieved': rows, 'search_mode': request['search_mode']}

    def save_memory_records(self, records, *, authenticated_user_id, event_at):
        self.writes.append({'owner': str(authenticated_user_id), 'records': deepcopy(records), 'event_at': str(event_at)})
        if str(authenticated_user_id) != self.owner:
            return {'status': 'access_denied', 'saved_memories': []}
        receipts = []
        for row in records:
            key = (self.owner, row['event_id'], row['memory_type'])
            exists = key in self.saved
            if not exists:
                self.saved[key] = str(uuid4())
            receipts.append({'memory_type': row['memory_type'], 'status': 'duplicate' if exists else 'inserted', 'memory_id': self.saved[key]})
        status = 'saved' if any(r['status'] == 'inserted' for r in receipts) else 'duplicate' if receipts else 'skipped'
        return {'status': status, 'saved_memories': receipts}

    def ensure_memory_embedding(self, memory_id, *, authenticated_user_id, embedding_service=None):
        self.embeddings.append({'memory_id': memory_id, 'owner': str(authenticated_user_id)})
        if str(authenticated_user_id) != self.owner:
            return {'status': 'access_denied'}
        return {'status': 'saved' if memory_id in self.saved.values() else 'not_found'}


class Models:
    def __init__(self, inp, mode, log):
        self.inp, self.mode, self.log = inp, mode, log
        self.models, self.calls, self.errors = {}, [], []

    def _invoke(self, role, request):
        self.calls.append(role)
        if self.mode == 'fixture':
            if role == 'fallback':
                return {'candidates': deepcopy(self.inp.get('fallback_candidates', []))}
            labels = self.inp.get('classification')
            if not isinstance(labels, dict):
                raise ValueError('Fixture classification must be independently authored')
            return {'classifications': [{'candidate_id': x['candidate_id'], **deepcopy(labels)} for x in request['candidates']]}
        try:
            if role not in self.models:
                if role == 'classification':
                    from agent.profile.context_classification_api import OpenAIContextClassifier
                    self.models[role] = OpenAIContextClassifier.from_env()
                else:
                    from agent.profile.fallback_extraction_api import OpenAIFallbackExtractor
                    self.models[role] = OpenAIFallbackExtractor.from_env()
            return self.log.call('profile.' + role, self.models[role], request, input_data=request,
                                 message='Unified Profile model', console=True)
        except Exception as exc:
            self.errors.append({'role': role, **error_details(exc)})
            raise

    def classification(self, request):
        return self._invoke('classification', request)

    def fallback(self, request):
        return self._invoke('fallback', request)

    def observations(self):
        usage = [u for m in self.models.values() for u in getattr(m, 'usage', [])]
        complete = len(usage) == len(self.calls) and all(type(u.get('total_tokens')) is int for u in usage)
        return {'model_mode': self.mode, 'classification_calls': self.calls.count('classification'),
                'fallback_calls': self.calls.count('fallback'), 'llm_calls': len(self.calls) if self.mode == 'live' else 0,
                'replay_calls': len(self.calls) if self.mode == 'fixture' else 0,
                'total_tokens': sum(u['total_tokens'] for u in usage) if self.mode == 'live' and complete else 0 if not self.calls or self.mode == 'fixture' else None,
                'model_errors': self.errors}


def make_agent(inp, mode, log):
    from agent.profile.unified_profile_agent import UnifiedProfileAgent
    from agent.profile.profile_persistence_service import ProfilePersistenceService
    owner = OWNER
    profile, memory, models = ProfileStore(inp, owner), MemoryStore(inp, owner), Models(inp, mode, log)
    # Only constructors for I/O boundaries are replaced. The actual extraction,
    # persistence safety, context readiness, priority and memory rules all run.
    with patch('agent.profile.profile_persistence_service.ProfileDBService', return_value=profile), \
         patch('agent.profile.profile_persistence_service.ProfileApprovalService', return_value=profile):
        persistence = ProfilePersistenceService(owner)
    agent = UnifiedProfileAgent(authenticated_user_id=owner, persistence_service=persistence,
                                memory_service=memory, classification_model=models.classification,
                                fallback_model=models.fallback if inp.get('enable_fallback', True) else None,
                                embedding_service=None, codebook=inp.get('codebook'))
    return agent, profile, memory, models


def _subset(row, wanted):
    return all(k in row and row[k] == v for k, v in wanted.items())


def grade_prepare(result, request, expected, profile, memory, checks):
    resolved = result['resolved_information']
    missing = result['missing_information']
    pending = sorted([q['scope'], f] for q in result['pending_questions'] for f in q['fields'])
    contexts = result['memory_context']
    required = {(r['scope'], r['field']) for r in request['required_fields']}
    allowed = required | {(r['scope'], r['field']) for r in request['optional_fields']}
    observed = [(r['scope'], r['field']) for r in resolved + missing]
    available = {(r['scope'], r['field']) for r in resolved}
    asked = {tuple(x) for x in pending}
    checks.append(check('scoped_information_boundary', 'read_preserve', set(observed) <= allowed and len(observed) == len(set(observed)), actual=observed, critical=True))
    checks.append(check('questions_required_only', 'clarification', asked <= required and not asked & available, actual=pending, critical=True))
    checks.append(check('current_message_provenance', 'extract_update', all(r.get('source') != 'current_message' or (r.get('source_ref') == request['turn_id'] and bool(r.get('quote')) and r['quote'] in request['latest_user_message']) for r in resolved), critical=True))
    if 'statuses' in expected:
        checks.append(check('context_status', 'clarification', result['status'] in expected['statuses'], expected=expected['statuses'], actual=result['status'], critical=True))
    for label, source, group in [('resolved', resolved, 'extract_update'), ('missing', missing, 'clarification'), ('memory_context', contexts, 'memory')]:
        for i, rule in enumerate(expected.get(label, [])):
            checks.append(check(label + ':' + str(i), group, any(_subset(row, rule) for row in source), expected=rule, actual=source, critical=True))
    if 'pending' in expected:
        checks.append(exact('pending_scope_fields', 'clarification', pending, sorted(expected['pending']), critical=True))
    if 'forbidden_resolved' in expected:
        bad = [r for r in resolved if any(_subset(r, wanted) for wanted in expected['forbidden_resolved'])]
        checks.append(check('forbidden_resolved', 'read_preserve', not bad, actual=bad, critical=True))
    if 'memory_refs' in expected:
        refs = sorted({item['source_ref'] for ctx in contexts for item in ctx['items']})
        checks.append(exact('historical_memory_refs', 'memory', refs, sorted(expected['memory_refs']), critical=True))
    if 'memory_search_requests' in expected:
        actual_requests = [call['request'] for call in memory.searches]
        wanted = expected['memory_search_requests']
        checks.append(check('memory_search_requests', 'memory',
                            len(actual_requests) == len(wanted) and all(_subset(row, rule) for row, rule in zip(actual_requests, wanted)),
                            expected=wanted, actual=actual_requests, critical=True))
    items = [item for ctx in contexts for item in ctx['items']]
    checks.append(check('historical_only', 'memory', all(x['origin'] == 'memory' and x['usage'] == 'reference_only' and x['memory_type'] in {'recommendation', 'consultation_summary', 'user_decision'} for x in items), actual=items, critical=True))
    checks.append(check('prepare_read_only', 'extract_update', not profile.writes and not memory.writes and not result['profile_updates'], critical=True))


def grade_record(results, expected, memory, checks):
    if 'record_statuses' in expected:
        checks.append(exact('record_statuses', 'memory', [r['status'] for r in results], expected['record_statuses'], critical=True))
    if 'record_types' in expected:
        actual = sorted({r['memory_type'] for call in memory.writes for r in call['records']})
        checks.append(exact('record_types', 'memory', actual, sorted(expected['record_types']), critical=True))

    if 'record_fields' in expected:
        rows = [r for call in memory.writes for r in call['records']]
        wanted = expected['record_fields']
        checks.append(check('record_fields', 'memory',
                            len(rows) == len(wanted) and all(_subset(row, rule) for row, rule in zip(rows, wanted)),
                            expected=wanted, actual=rows, critical=True))


def run(case, opts):
    """Each live evaluation has its own budget; fixtures never borrow one."""
    from agent.graph.execution_policy import budget_scope
    from ..common.evaluation_budget import standalone_budget
    budget = standalone_budget(opts) if opts.mode == 'live' else None
    with budget_scope(budget):
        return _run(case, opts, budget=budget)


def _run(case, opts, *, budget):
    """No golden answer is passed into a production model, adapter or I/O double."""
    from agent.supervisor.services.unified_context_adapter import bind_supervisor_context_port
    log = current_trace()
    inp, expected = deepcopy(case['input']), case['expected']
    before = deepcopy(inp)
    agent, profile, memory, models = make_agent(inp, opts.mode, log)
    request = inp['request']
    checks, actual = [], {}
    as_of = date.fromisoformat(case.get('evaluation_as_of') or '2026-12-16')
    try:
        if request['operation'] == 'prepare_context':
            owner = FOREIGN if inp.get('foreign_owner') else OWNER
            port = bind_supervisor_context_port(agent, authenticated_user_id=owner,
                                               user_text=inp.get('trusted_user_text', request['latest_user_message']),
                                               turn_id=inp.get('trusted_turn_id', request['turn_id']),
                                               consultation_id=request['consultation_id'], as_of=as_of)
            result = log.call('profile.prepare_context', port, request, input_data=request,
                              message='Actual unified Profile + v1 adapters', console=True)
            actual['response'] = result
            if expected.get('reject'):
                checks.append(check('reject_invalid_context', 'read_preserve', False, actual=result, critical=True))
            grade_prepare(result, request, expected, profile, memory, checks)
            checks.append(check('wire_identity', 'read_preserve', all(result[k] == request[k] for k in ('contract_version','request_id','consultation_id','turn_id')), critical=True))
        elif request['operation'] == 'record_memory':
            results = []
            for _ in range(inp.get('repeat', 1)):
                result = log.call('profile.record_memory', agent.record_memory, deepcopy(request),
                                  **deepcopy(inp['event_context']), event_at=datetime.fromisoformat(inp['event_at']),
                                  input_data=request, message='Actual memory policy + isolated writer', console=True)
                results.append(result)
            actual['record_results'] = results
            # Recording must not synchronously embed. Separate call only when requested.
            checks.append(check('record_does_not_embed', 'memory', not memory.embeddings, critical=True))
            if inp.get('process_embeddings'):
                actual['embedding_result'] = agent.process_embeddings(results[-1])
                if 'embedding_status' in expected:
                    checks.append(exact('embedding_status', 'memory', actual['embedding_result']['status'], expected['embedding_status'], critical=True))
            grade_record(results, expected, memory, checks)
        else:
            raise ValueError('Unsupported unified evaluation operation')
    except ValueError as exc:
        if not expected.get('reject'):
            raise
        actual['rejection'] = error_details(exc)
        checks.append(check('reject_invalid_context', 'read_preserve', str(exc) == expected.get('reject_message'), expected=expected.get('reject_message'), actual={'error_type': type(exc).__name__, 'message': str(exc)}, critical=True))
    counts = {'profile_reads': len(profile.reads), 'snapshot_reads': len(profile.snapshots),
              'profile_writes': len(profile.writes), 'memory_calls': len(memory.searches),
              'memory_writes': len(memory.writes), 'embedding_calls': len(memory.embeddings)}
    for name, value in counts.items():
        if 'max_' + name in expected:
            checks.append(check('max_' + name, 'memory' if 'memory' in name or 'embedding' in name else 'read_preserve', value <= expected['max_' + name], expected=expected['max_' + name], actual=value, critical=True))
        if name in expected:
            checks.append(exact(name, 'memory' if 'memory' in name or 'embedding' in name else 'read_preserve', value, expected[name], critical=True))
    checks.append(check('authenticated_owner', 'read_preserve', all(c['owner'] == str(OWNER) for c in memory.searches + memory.writes + memory.embeddings), critical=True))
    checks.append(check('input_unchanged', 'read_preserve', inp == before, critical=True))
    actual.update(profile_reads=profile.reads, snapshot_reads=profile.snapshots, profile_writes=profile.writes,
                  memory_searches=memory.searches, memory_writes=memory.writes, embedding_calls=memory.embeddings)
    obs = {**counts, **models.observations(), 'boundary': 'unified_profile_v1_real_logic_isolated_storage',
           'profile_memory_integration_measured': True, 'permanent_db_write_measured': False,
           'postgres_isolation_measured': False, 'storage': 'synthetic_owner_scoped'}
    metrics = {**{k: float(v) for k, v in counts.items()},
               'contract_check_accuracy': sum(c['status'] == 'pass' for c in checks) / len(checks) if checks else None}
    if budget is not None:
        obs['execution_budget'] = budget.report()
    rec = record(case, actual, checks, metrics=metrics, observations=obs)
    if models.errors:
        rec.update(status='execution_error', error_stage='profile_model', error_type='ProfileModelFailure')
    return rec
