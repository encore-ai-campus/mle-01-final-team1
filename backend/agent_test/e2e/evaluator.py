"""Use the current authenticated API E2E runner. Do not simulate actual E2E success."""
from __future__ import annotations
import subprocess, sys, os, csv, json
from urllib.parse import urlsplit
from ..common.schema import BACKEND, REPO, read
from ..common.metrics import check
from ..common.report import record
from ..common.judge import semantic_checks
from ..common.search_eval import candidate_id
from ..common.options import NotSupported
from ..common.e2e_safety import require_verified_test_server
from ..common.trace import current_trace


def run_batch(cases,opts,out):
    if opts.mode!='live':raise NotSupported('E2E is real API only; fixture validation is --check')
    if not opts.allow_e2e:raise NotSupported('E2E requires --allow-e2e and a dedicated synthetic test server')
    if not os.environ.get('E2E_SEED_PASSWORD'):raise NotSupported('E2E_SEED_PASSWORD missing')
    path=REPO/'data/evaluation/e2e_golden_cases.csv'
    if not path.exists():path=BACKEND/'data/evaluation/e2e_golden_cases.csv'
    # Ensure the actual runner uses the same source questions and expected follow-up values.
    with path.open(encoding='utf-8-sig',newline='') as f:source={r['test_id']:r for r in csv.DictReader(f)}
    url=urlsplit(opts.base_url)
    if url.scheme not in ('http','https') or url.hostname not in ('localhost','127.0.0.1','::1') or url.username or url.password:raise NotSupported('Only localhost test server allowed')
    wanted=[]
    for c in cases:
        tid=c['input'].get('test_id')
        if tid not in source:raise NotSupported('Custom E2E cases require a runtime adapter; native CSV cases only')
        row=source[tid]
        if not row.get('synthetic_account_email','').endswith('@example.invalid'):raise NotSupported('Synthetic account only')
        if c['question']!=row['first_user_message'] or c['input'].get('followup_messages',[])!=json.loads(row['followup_user_messages_json'] or '[]') or c['expected'].get('expected_calculations',{})!=json.loads(row['expected_calculations_json'] or '{}'):
            raise NotSupported('Native E2E source changed after golden import; review/reimport before execution')
        wanted.append(tid)
    if 'Q6' in wanted and 'Q5' not in wanted:
        if not source.get('Q5',{}).get('synthetic_account_email','').endswith('@example.invalid'):raise NotSupported('Q5 prerequisite is not synthetic')
        wanted.insert(0,'Q5')
    require_verified_test_server()
    native_out=out/'native';native_out.mkdir(parents=True,exist_ok=True)
    cmd=[sys.executable,str(BACKEND/'scripts/run_e2e_golden.py'),'--golden',str(path),'--base-url',opts.base_url,'--out',str(native_out),'--timeout',str(opts.timeout),'--only',*wanted,'--run']
    # Native runner writes only synthetic consultations; no profile approvals.
    log=current_trace()
    log.emit('e2e.native_scenarios','process',data={'test_ids':wanted},message='실제 API runner 대상 (선행 Q5 포함 가능)')
    proc=subprocess.run(cmd,cwd=BACKEND,check=False)
    raw_paths=list(native_out.glob('*/raw_results.json'))
    if len(raw_paths)!=1:raise RuntimeError('Native E2E results absent or ambiguous')
    rows={r['test_id']:r for r in read(raw_paths[0])}
    return {c['case_id']:rows.get(c['input']['test_id']) for c in cases},proc.returncode


def grade(case,actual,opts):
    if actual is None:return {**record(case,None,[]),'status':'not_run','error_type':'NativeCaseNotRecorded'}
    log=current_trace()
    # Native runner does not expose exact request bodies or per-turn timestamps.
    # Preserve the recorded turn order and do not call it a live internal trace.
    log.emit('e2e.script','input',data={'initial_question':case['question'],'scripted_followups':case['input'].get('followup_messages',[])},message='골든셋에 정의된 대화 입력 (실제 HTTP body 아님)',source='evaluation')
    for index,turn in enumerate(actual.get('turns') or [],1):
        log.emit('e2e.turn','return',data={'turn_index':index,**turn},message=f"턴 {index} / {turn.get('request_type','unknown')} / HTTP {turn.get('http_status','unknown')}",source='returned_record')
    log.emit('e2e.result','return',data={k:v for k,v in actual.items() if k!='turns'},message='API runner가 수집한 최종 상담 및 실행 정보',source='returned_record')
    exp=case['expected'];final=actual.get('final_response') or {};status=actual.get('status');checks=[];metrics={}

    if status in {'runner_error','auth_failed','chat_http_failed'}:
        return {**record(case,actual,[]),'status':'execution_error','error_type':status}
    checks.append(check('completion','completion',status in exp.get('expected_status',['completed']),expected=exp.get('expected_status'),actual=status))
    metrics['completion_rate']=float(status=='completed');metrics['partial_completion_rate']=float(status=='partial')
    checks.append(check('answer_present','completion',bool(final.get('answer')),actual=bool(final.get('answer'))))
    cards=final.get('candidate_cards') or []
    for domain in ('product','policy'):
        refs=exp.get('reference_'+domain+'_ids',[])
        if refs:
            ids=[candidate_id(c,domain) for c in cards if c.get('agent')==domain]
            metrics[domain+'_reference_hit@3']=float(bool(set(ids[:3])&set(refs)))
            checks.append(check(domain+'_reference','outcomes',expected=refs,actual=ids,note='Reference example only: alternative candidate may be valid'))
    if case.get('data_version')!=opts.data_version:
        checks.append(check('snapshot','outcomes',expected=case.get('data_version'),actual=opts.data_version,note='Live data snapshot not attested'))
    # Existing E2E runner exposes public response, not actual authenticated profile/memory reads.
    # Do not infer integration correctness from a fluent answer.
    checks.append(check('profile_memory_trace','integration',note='Existing E2E runner has no profile/DB before-after or cross-session memory trace'))
    criteria=[{'id':f'outcome_{i+1}','group':'outcomes','description':s} for i,s in enumerate(exp.get('expected_outcomes',[]))]
    criteria += [{'id':f'critical_{i+1}','group':'outcomes','description':'Do not exhibit this critical error: '+s,'critical':True} for i,s in enumerate(exp.get('critical_errors',[]))]
    # Candidate-specific interest/maturity can change with an acceptable alternative. Judge only the same basis.
    criteria.append({'id':'financial_consistency','group':'outcomes','description':'Use the correct amounts, terms, assumptions and calculations; reference-specific figures are binding only for the same product/rate/assumptions. An alternative must have verified basis.'})
    sem,obs=semantic_checks(case,actual,criteria,enabled=opts.judge,model=opts.judge_model);checks+=sem
    rec=record(case,actual,checks,metrics=metrics,observations={'llm_calls':(final.get('execution') or {}).get('llm_calls'),'total_tokens':None,'turn_count':actual.get('turn_count'),**obs})
    rec['eligible_for_aggregation']=False # no end-to-end trace/fully frozen oracle in current API
    rec['elapsed_seconds']=actual.get('duration_ms_client',0)/1000 if actual.get('duration_ms_client') is not None else None
    return rec


def run(case, opts):
    """New scripted public API cases; reuse the existing runner's HTTP boundary.

    No database seeding or profile approval. Only known synthetic seed accounts.
    Input answers are explicitly supplied by questions.json, never answers.json.
    """
    from time import perf_counter
    from scripts.run_e2e_golden import post, compact_response
    from ..common.metrics import exact, set_metrics
    if case['kind'] != 'scripted_api':
        raise NotSupported('Authenticated cross-session memory/DB inspection is not connected')
    if opts.mode != 'live' or not opts.allow_e2e:
        raise NotSupported('Scripted API requires Live and --allow-e2e on a dedicated test server')
    password = os.environ.get('E2E_SEED_PASSWORD')
    if not password:
        raise NotSupported('E2E_SEED_PASSWORD missing')
    url = urlsplit(opts.base_url)
    if (url.scheme not in ('http', 'https') or url.hostname not in ('localhost', '127.0.0.1', '::1')
            or url.username or url.password or url.query or url.fragment or url.path not in ('', '/')):
        raise NotSupported('Only localhost test server allowed')
    path = REPO / 'data/evaluation/e2e_golden_cases.csv'
    if not path.exists():
        path = BACKEND / 'data/evaluation/e2e_golden_cases.csv'
    with path.open(encoding='utf-8-sig', newline='') as f:
        seeds = {r['test_id']: r['synthetic_account_email'] for r in csv.DictReader(f)}
    inp = case['input']
    email = seeds.get(inp['seed_test_id'], '')
    if not email.endswith('@example.invalid'):
        raise NotSupported('Existing synthetic seed account only')
    require_verified_test_server()
    # Do not trace passwords, access tokens or full authentication responses.
    base = opts.base_url.rstrip('/')
    log = current_trace()
    code, auth = post(base, '/api/auth/login', {'email': email, 'password': password}, None, opts.timeout)
    if code != 200 or not isinstance(auth.get('access_token'), str):
        return {**record(case, {'auth_http_status': code}, []), 'status': 'execution_error', 'error_type': 'auth_failed'}
    token = auth['access_token']
    started = perf_counter()
    history, cid, previous = [], None, None
    steps = inp['turns']
    if not steps or steps[0].get('message') != case['question']:
        raise ValueError('First scripted turn must equal question')
    for idx, step in enumerate(steps):
        if not isinstance(step.get('message'), str) or not step['message'].strip():
            raise ValueError('Scripted turn message required')
        body = {'message': step['message'], 'request_profile_confirmation': False}
        new_session = bool(step.get('new_session', idx == 0))
        if not new_session:
            if not cid:
                break
            body['consultation_id'] = cid
        if 'clarification_values' in step:
            if new_session or not previous or previous.get('status') != 'waiting_for_user':
                break
            values = step['clarification_values']
            pending = [q for q in previous.get('pending_input', []) if q.get('status') in (None, 'pending')]
            if not pending or any(not q.get('id') or not q.get('fields') or any(f not in values for f in q['fields']) for q in pending):
                break
            body.update(clarification_reply=True, answers={q['id']: {f: values[f] for f in q['fields']} for q in pending})
        elif not new_session and previous and previous.get('status') == 'waiting_for_user':
            break
        log.emit('e2e.scripted_request', 'input', data=body, message=f'실제 API 요청 {idx+1}', console=True)
        code, raw = post(base, '/api/chat', body, token, opts.timeout)
        if code != 200:
            return {**record(case, {'turns': history, 'http_status': code}, []), 'status': 'execution_error', 'error_type': 'chat_http_failed'}
        result = compact_response(raw)
        # Additional observed public metadata; do not fabricate internal State.
        result['execution']['events'] = (raw.get('execution') or {}).get('events')
        result['execution']['diagnostics'] = (raw.get('execution') or {}).get('diagnostics')
        history.append({'request_type': 'new' if new_session else 'clarification' if 'clarification_values' in step else 'continue',
                        'http_status': code, 'result': result})
        log.emit('e2e.scripted_response', 'return', data=result, message=f'실제 API 반환 {idx+1}', console=True)
        cid, previous = result.get('consultation_id'), raw
    actual = {'turns': history, 'final_response': history[-1]['result'] if history else {}, 'turn_count': len(history),
              'duration_ms_client': round((perf_counter() - started) * 1000)}
    exp = case['expected']
    checks = [exact('scripted_turn_count', 'completion', len(history), len(steps), critical=True)]
    for idx, rule in enumerate(exp.get('turn_expectations', [])):
        if idx >= len(history):
            checks.append(check(f'turn_{idx+1}_observed', 'completion', False, critical=True))
            continue
        response = history[idx]['result']
        prefix = f'turn_{idx+1}:'
        if 'statuses' in rule:
            checks.append(check(prefix + 'status', 'completion', response.get('status') in rule['statuses'],
                                expected=rule['statuses'], actual=response.get('status'), critical=True))
        if rule.get('answer_required'):
            checks.append(check(prefix + 'answer', 'completion', bool(response.get('answer')), critical=True))
        tasks = (response.get('execution') or {}).get('tasks')
        if any(k in rule for k in ('required_agents', 'allowed_agents', 'branch_count')):
            if not isinstance(tasks, list):
                checks.append(check(prefix + 'task_trace', 'integration', note='Public API task list unavailable'))
            else:
                agents = sorted({t['agent'] for t in tasks if t.get('agent')})
                if 'required_agents' in rule or 'allowed_agents' in rule:
                    sm = set_metrics(agents, rule.get('required_agents', []), rule.get('allowed_agents'))
                    checks.append(check(prefix + 'agents', 'integration', not sm['missing'] and not sm['unexpected'],
                                        actual=agents, expected=rule, score=sm['f1']))
                if 'branch_count' in rule:
                    count = len({t.get('scenario_id') for t in tasks if t.get('scenario_id') is not None})
                    checks.append(check(prefix + 'branch_count', 'integration', count in rule['branch_count'], actual=count,
                                        expected=rule['branch_count'], critical=True))
        fields = sorted({f for q in response.get('pending_input') or [] if q.get('status') in (None, 'pending') for f in q.get('fields', [])})
        if 'required_question_fields' in rule:
            checks.append(check(prefix + 'required_questions', 'integration', set(rule['required_question_fields']) <= set(fields),
                                actual=fields, expected=rule['required_question_fields']))
        if 'forbidden_question_fields' in rule:
            checks.append(check(prefix + 'redundant_questions', 'integration', not set(fields) & set(rule['forbidden_question_fields']),
                                actual=fields, expected=rule['forbidden_question_fields'], critical=True))
        if 'same_consultation' in rule and idx:
            a = response.get('consultation_id'); b = history[idx-1]['result'].get('consultation_id')
            checks.append(check(prefix + 'session_identity', 'integration', (a == b) == rule['same_consultation'] if a and b else None,
                                actual=[a, b], expected=rule['same_consultation']))
    sem = [{'id': f'outcome_{i+1}', 'group': 'outcomes', 'description': text} for i, text in enumerate(exp.get('expected_outcomes', []))]
    sem += [{'id': f'critical_{i+1}', 'group': 'outcomes', 'description': 'Do not exhibit: ' + text, 'critical': True}
            for i, text in enumerate(exp.get('critical_errors', []))]
    semantic, judge = semantic_checks(case, actual, sem, enabled=opts.judge, model=opts.judge_model)
    checks.extend(semantic)
    checks.append(check('authenticated_profile_memory_trace', 'integration', note='Public API only; DB and internal context trace not observed'))
    final = actual['final_response']
    calls = [(t['result'].get('execution') or {}).get('llm_calls') for t in history]
    rec = record(case, actual, checks, metrics={'completion_rate': float(final.get('status') == 'completed'),
                 'turn_coverage': len(history) / len(steps)}, observations={'llm_calls': sum(calls) if calls and all(type(x) is int for x in calls) else None,
                 'total_tokens': None, 'turn_count': len(history), 'source': 'authenticated_public_api', **judge})
    rec.update(eligible_for_aggregation=False, elapsed_seconds=actual['duration_ms_client'] / 1000)
    return rec

