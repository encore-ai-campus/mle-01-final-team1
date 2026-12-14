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
