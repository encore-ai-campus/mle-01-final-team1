from __future__ import annotations
import os, sys, importlib, subprocess, time
from datetime import datetime, timezone, timedelta
from uuid import uuid4
from .schema import AGENTS, REFLECTION_AGENT, ROOT, REPO, read, write, digest, load_cases, load_metrics, safe_json
from .report import classify, report, record
from .options import NeedsLive, NotSupported
from .trace import TraceWriter, write_index
from dataclasses import replace
from .mode_policy import resolve_mode, independent_agents
from .diagnostics import error_details
from .source_identity import source_identity

_OFFLINE=False

def _audit(event,args):
    if _OFFLINE and event in {'socket.connect','socket.getaddrinfo','socket.gethostbyname','socket.gethostbyaddr','socket.sendto'}:
        raise PermissionError('Network forbidden in fixture evaluation')

sys.addaudithook(_audit)


def now():return datetime.now(timezone(timedelta(hours=9))).isoformat()

def commit():
    try:return subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPO,text=True,stderr=subprocess.DEVNULL,timeout=5).strip()
    except (OSError,subprocess.SubprocessError):return None


def previous(agent,mode):
    # Use the metadata run ID rather than the directory name, so both the
    # centralized and historical layouts sort chronologically. Prefer the
    # centralized copy if an old run has already been relocated or copied.
    if agent not in AGENTS:
        raise ValueError('unknown agent')
    found = {}
    paths = list((ROOT/'reports').glob(f'*/{agent}/metadata.json'))
    paths += list((ROOT/agent/'results').glob('*/metadata.json'))
    for p in paths:
        try:
            m=read(p)
            if (isinstance(m,dict) and m.get('agent')==agent and m.get('mode')==mode
                    and isinstance(m.get('run_id'),str) and m['run_id']
                    and (p.parent/'results.json').is_file()):
                key=m['run_id']
                if agent==REFLECTION_AGENT:
                    from ..reflection_agent.suite import history_key
                    if m.get('status') in {'selection_error','no_cases'}:continue
                    key=history_key(key)
                found.setdefault(key, (p.parent,m))
        except (OSError,ValueError):continue
    for run_id in sorted(found,reverse=True):
        yield found[run_id]


def select_cases(agent,mode,*,ids=None,quick=False,failed_only=False,include_multi=False,golden_set=None):
    cases=[c for c in load_cases(agent,golden_set) if mode in c['modes'] and c['gold_status']!='deprecated' and (include_multi or ids or c.get('category')!='multi_scenario')]
    if ids:
        known={c['case_id']:c for c in cases};unknown=set(ids)-set(known)
        if unknown:raise ValueError(f'Unknown/inapplicable case IDs: {sorted(unknown)}')
        cases=[known[i] for i in dict.fromkeys(ids)]
    if failed_only:
        prior=next((run for run in previous(agent,mode) if run[1].get('golden_set')==golden_set),None)
        if not prior:raise ValueError('No previous run for this mode')
        rows=read(prior[0]/'results.json')
        if agent==REFLECTION_AGENT:
            failed={r['case_id'] for r in rows if r['status']!='passed'}
        else:
            failed={r['case_id'] for r in rows if r['status'] in {'failed','execution_error'} or r.get('evaluation_issue') == 'fixture_blocked' or r.get('diagnostic_status')=='failed' or r.get('failed_checks') or (r.get('observations') or {}).get('judge_status') in {'review','error','unavailable'}}
        cases=[c for c in cases if c['case_id'] in failed]
    if quick:cases=cases[:3]
    return cases


def failure(case,status,reason):
    return {**record(case,None,[]),'status':status,'diagnostic_status':status,'error_type':reason}


def execute(agents,opts,*,ids=None,quick=False,failed_only=False,include_multi=False):
    global _OFFLINE
    agents=tuple(agents)
    if not agents or any(a not in AGENTS for a in agents) or len(set(agents))!=len(agents):
        raise ValueError('invalid evaluation agents')
    if opts.mode not in ('auto','fixture','live'):
        raise ValueError('invalid evaluation mode')
    run_id=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')+'_'+uuid4().hex[:6]
    label=agents[0] if len(agents)==1 else 'all' if set(agents)==set(independent_agents()) or set(agents)==set(AGENTS) else 'multi'
    requested_opts=opts
    actual_modes={a:resolve_mode(a,opts.mode) for a in agents}
    run_mode=next(iter(actual_modes.values())) if len(set(actual_modes.values()))==1 else 'mixed'
    report_dir=ROOT/'reports'/f'{label}_{run_mode}_{run_id}'
    report_dir.mkdir(parents=True,exist_ok=False)
    summaries={}; stopped=False; sha=commit()
    for agent in agents:
        mode=actual_modes[agent]
        opts=replace(requested_opts,mode=mode,judge=requested_opts.judge and mode=='live' and agent not in ('supervisor',REFLECTION_AGENT))
        if agent==REFLECTION_AGENT:
            from ..reflection_agent.suite import run_registered
            out=report_dir/agent
            _OFFLINE=opts.mode=='fixture'
            try:
                try:
                    cases=select_cases(agent,opts.mode,ids=ids,quick=quick,failed_only=failed_only,include_multi=include_multi)
                except Exception as exc:
                    print(f'[{agent}] case selection error: {exc}',flush=True)
                    summaries[agent]=run_registered(out,[],opts,run_id=run_id,selection_error=type(exc).__name__)
                else:
                    print(f'\n[{agent}] {opts.mode} / {len(cases)} cases (native scoring)',flush=True)
                    summaries[agent]=run_registered(out,cases,opts,run_id=run_id)
            except KeyboardInterrupt:
                stopped=True
            finally:
                _OFFLINE=False
            stopped=stopped or summaries.get(agent,{}).get('run_status')=='interrupted'
            write(report_dir/'summary.json',{'run_id':run_id,'mode':run_mode,'agent_modes':actual_modes,'commit':sha,'agents':summaries,'requested_agents':list(agents),'interrupted':stopped,'note':'Do not average heterogeneous agent KPIs; E2E is evaluated independently.'})
            write_index(report_dir,run_id,summaries)
            print('  JSON:',out,flush=True)
            if stopped:break
            continue
        snapshot_error=None
        snapshot_domain={'policy_agent':'policy','financial_product_agent':'product'}.get(agent)
        if snapshot_domain and mode=='live':
            try:
                from .catalog import live_catalog_digest
                opts=replace(opts,catalog_fingerprint=live_catalog_digest(snapshot_domain))
            except Exception as exc:
                snapshot_error=type(exc).__name__
        out=report_dir/agent;out.mkdir(parents=True,exist_ok=False)
        config=load_metrics(agent)
        trace=TraceWriter(out,agent=agent,run_id=run_id,mode=opts.mode,level=opts.trace_level)
        with trace.bind() as log:
            log.emit('suite.start','start',message=f'{agent} / {opts.mode}')
        try:cases=select_cases(agent,opts.mode,ids=ids,quick=quick,failed_only=failed_only,include_multi=include_multi,golden_set=opts.golden_set)
        except Exception as exc:
            meta={'agent':agent,'mode':opts.mode,'run_id':run_id,'planned_cases':0,'planned_official':0,'status':'selection_error','error_type':type(exc).__name__,'started_at':now(),'finished_at':now(),'commit':sha}
            with trace.bind() as log:log.emit('suite.selection','error',data={'error_type':type(exc).__name__},message='평가 케이스 선택 실패')
            trace.finish();meta['trace']=trace.info()
            summaries[agent]=report(out,[],meta,config);summaries[agent]['run_status']='selection_error';print(f'[{agent}] case selection error: {exc}')
            write(report_dir/'summary.json',{'run_id':run_id,'mode':run_mode,'agent_modes':actual_modes,'commit':sha,'agents':summaries,'requested_agents':list(agents),'interrupted':stopped,'note':'Do not average heterogeneous agent KPIs; E2E is evaluated independently.'})
            write_index(report_dir,run_id,summaries);continue
        graph_suite = agent == 'e2e' and bool(cases) and all(c['kind'] == 'graph_e2e' for c in cases)
        if graph_suite:
            from .evaluation_budget import graph_budget_mode
            opts = replace(opts, judge=False, graph_budget_mode=graph_budget_mode(opts.graph_budget_mode), out=out)
            # Two runs are comparable only on the same product and policy data.
            try:
                from .catalog import live_catalog_digest
                opts=replace(opts,catalog_fingerprint=digest({d:live_catalog_digest(d) for d in ('product','policy')}))
            except Exception as exc:
                snapshot_error=type(exc).__name__
                print(f'  [catalog warning] {snapshot_error}: 상품·정책 데이터 지문을 읽지 못해 이전 실행과 비교할 수 없습니다.',flush=True)
        meta={'agent':agent,'mode':opts.mode,'run_id':run_id,'planned_cases':len(cases),'planned_official':sum(c['gold_status'] in {'approved','frozen'} for c in cases),'planned_judged_subset':sum(c['gold_status'] in {'approved','frozen'} and c.get('evaluation',{}).get('judgment_scope')=='judged_subset' for c in cases),'case_ids':[c['case_id'] for c in cases],**({'golden_set':opts.golden_set} if opts.golden_set else {}),'gold_hash':digest(cases),'metrics_hash':digest(config),'commit':sha,'baseline_tree':'633b832ba9882dabe07aca72f3a8bd09789a53fa','compatibility_base_commit':'67895d796e9b10297e1d3218addc0d2923528e94','evaluation_contract':{'supervisor':'agent_eval.v7_3_semantic_reuse','final_advice_agent':'agent_eval.v7_2_advice'}.get(agent,'agent_eval.v3'),'trace_level':opts.trace_level,'data_version_attestation':opts.data_version,'catalog_fingerprint':opts.catalog_fingerprint,'catalog_fingerprint_error':snapshot_error,'judge_enabled':opts.judge,'judge_model':opts.judge_model,'model_config':{k:os.getenv(k) for k in ('OPENAI_MODEL','SUPERVISOR_DECISION_MODEL','SUPERVISOR_PLANNING_MODEL','FUND_MODEL','FINAL_ADVICE_MODEL','FINAL_ADVICE_OPENAI_MODEL') if os.getenv(k)},'started_at':now(),'status':'running'}
        if agent == 'final_advice_agent':
            meta['evaluation_contract'] = config['evaluation_contract']
            meta['source_identity'] = source_identity(REPO)
            meta['judge_model'] = (opts.judge_model or os.getenv('EVAL_JUDGE_MODEL') or os.getenv('OPENAI_MODEL')) if opts.judge else None
            meta['model_config'].update({k: os.getenv(k) for k in ('EVAL_JUDGE_MODEL',) if os.getenv(k)})
        if graph_suite:
            from ..e2e.graph_checks import VERSION
            from .evaluation_budget import graph_budget_settings
            meta['evaluation_contract'] = VERSION
            meta['graph_budget'] = graph_budget_settings(opts.graph_budget_mode)
            for key in ('SEARCH_AGENT_REASONING_EFFORT',
                        'FINAL_ADVICE_REASONING_EFFORT'):
                effort = os.getenv(key, '').strip().lower()
                if effort in {'none', 'minimal', 'low', 'medium', 'high', 'xhigh'}:
                    meta['model_config'][key] = effort
            meta['repeat'] = opts.repeat
            meta['source_identity'] = source_identity(REPO)
        if agent == 'supervisor':
            from agent.supervisor.services.llm.model_settings import decision_mode
            from ..supervisor.split_evaluation import VERSION as SPLIT_VERSION
            from ..supervisor.structured_evaluation import VERSION as STRUCTURED_VERSION
            selected_mode = decision_mode() if opts.mode == 'live' else 'integrated'
            meta['decision_mode'] = selected_mode
            if selected_mode == 'structured':
                meta['evaluation_contract'] = STRUCTURED_VERSION
            elif selected_mode == 'split':
                meta['evaluation_contract'] = SPLIT_VERSION
            meta['source_identity'] = source_identity(REPO)
        rows=[];meta['trace']=trace.info();report(out,rows,meta,config)
        print(f'\n[{agent}] {opts.mode} / {len(cases)} cases',flush=True)
        _OFFLINE=opts.mode=='fixture'
        try:
            if not cases:
                meta['status']='no_cases'; print('  No cases for selected mode.');continue
            module=importlib.import_module(f'agent_test.{agent}.evaluator')
            batch={};batch_error=None
            if agent=='e2e':
                api=[c for c in cases if c['kind']=='api']
                if api:
                    with trace.bind() as log:
                        try:batch,meta['native_runner_exit_code']=log.call('e2e.native_batch',module.run_batch,api,opts,out,input_data={'case_ids':[c['case_id'] for c in api]},message='기존 E2E 실행기 일괄 호출',console=True,result_view=lambda result:{'recorded_case_ids':list(result[0]),'native_exit_code':result[1]})
                        except NotSupported as exc:batch_error=('not_supported',str(exc))
                        except Exception as exc:batch_error=('execution_error',type(exc).__name__)
            for case in cases:
                start=time.perf_counter()
                with trace.bind(case['case_id']) as log:
                    log.emit('case.start','start',data={'question':case['question'],'kind':case['kind'],'gold_status':case['gold_status']},message='케이스 평가 시작'+(' (API 기록 채점 단계)' if agent=='e2e' else ''),console=True,source='evaluation')
                    try:
                        if agent=='e2e':
                            if case['kind']=='graph_e2e':
                                from ..e2e.graph_evaluator import run as run_graph_case
                                from ..e2e.stability import run_repeated
                                r=run_repeated(case,opts,config,run_graph_case)
                            elif case['kind']=='scripted_api':r=module.run(case,opts)
                            elif case['kind']!='api':r=failure(case,'not_supported','Cross-session memory/DB trace adapter not implemented in current main')
                            elif batch_error:r=failure(case,*batch_error)
                            else:r=module.grade(case,batch.get(case['case_id']),opts)
                        else:r=module.run(case,opts)
                        r=classify(r,config)
                        safe_json(r) # prevent unserializable output from breaking the whole run
                    except NeedsLive as exc:r=failure(case,'not_run',str(exc))
                    except NotSupported as exc:r=failure(case,'not_supported',str(exc))
                    except ModuleNotFoundError as exc:r=failure(case,'execution_error','MissingModule:'+str(exc.name))
                    except Exception as exc:
                        r=failure(case,'execution_error',type(exc).__name__)
                        r.update(error_details(exc))
                    if 'elapsed_seconds' not in r:r['elapsed_seconds']=round(time.perf_counter()-start,4)
                    r['stage_timings_seconds'] = dict(log.span_seconds)
                    judge_time=log.span_seconds.get('evaluation.semantic_judge',0.0)
                    r['judge_seconds']=round(judge_time,4)
                    r['evaluation_without_judge_seconds']=round(max(0.0,r['elapsed_seconds']-judge_time),4)
                    spans={'supervisor':'supervisor.run','financial_product_agent':'search.agent','policy_agent':'search.agent','final_advice_agent':'advice.compose'}
                    if spans.get(agent) in log.span_seconds:
                        r['agent_execution_seconds']=round(log.span_seconds[spans[agent]],4)
                    # Fund's native evaluator includes scoring; do not label it as pure runtime.
                    if agent=='fund_agent' and 'fund.native_evaluator' in log.span_seconds:
                        r['native_evaluator_seconds']=round(log.span_seconds['fund.native_evaluator'],4)
                    r.update(agent=agent,run_id=run_id,mode=opts.mode)
                    # Distinguish actual return status from the evaluation status. No inferred root cause.
                    checks=r.get('checks',[])
                    for c in checks:
                        if c.get('status') in {'fail','review'}:
                            log.emit('evaluation.check','evaluation',data=c,message=f"{c.get('name')}: {c.get('status')}",source='evaluation')
                    log.emit('case.end','evaluation',data={'status':r['status'],'score':r.get('score'),'metrics':r.get('case_metrics',{}),'error_type':r.get('error_type'),'critical_error':r.get('critical_error'),'checks':[{k:c.get(k) for k in ('name','group','status','score')} for c in checks], 'observation_scope':{k:v for k,v in r.get('observations',{}).items() if k in {'source','boundary','profile_memory_integration_measured','permanent_db_write_measured','llm_calls','total_tokens','judge_calls','model_calls_scope','judge_status','decision_calls','planner_calls','profile_calls','memory_calls','advice_calls','decision_tokens','planner_tokens','advice_tokens','replay_calls'}},'results_ref':'results.json'},message=f"{r['status']}"+(f" / {r['score']:.1f}점" if r.get('score') is not None else ''),source='evaluation')
                rows.append(r);meta['trace']=trace.info();report(out,rows,meta,config)
                print(f"  {case['case_id']}: {r['status']}"+(f" | {r['score']:.1f}" if r.get('score') is not None else '')+(f" | {r['error_type']}" if r.get('error_type') else ''),flush=True)
            meta['status']='finished'
        except KeyboardInterrupt:
            meta['status']='interrupted';stopped=True
        except Exception as exc:
            meta['status']='runner_error';meta['error_type']=type(exc).__name__;print('  Runner error: '+type(exc).__name__)
        finally:
            _OFFLINE=False
            recorded={r['case_id'] for r in rows}
            for c in cases:
                if c['case_id'] not in recorded:
                    rows.append({**failure(c,'not_run',meta['status']),'agent':agent,'run_id':run_id,'mode':opts.mode})
                    with trace.bind(c['case_id']) as log:log.emit('case.unfinished','evaluation',data={'status':'not_run','reason':meta['status']},message='평가 결과 미확정',source='evaluation')
            with trace.bind() as log:log.emit('suite.end','end',data={'status':meta['status'],'recorded_cases':len(rows)},message=meta['status'],source='evaluation')
            trace.finish();meta['trace']=trace.info()
            if agent in {'supervisor', 'final_advice_agent'} or graph_suite:
                end_identity = source_identity(REPO)
                meta['source_identity_end'] = end_identity
                start_digest = (meta.get('source_identity') or {}).get('source_sha256')
                meta['source_changed_during_run'] = (start_digest != end_identity['source_sha256']
                    if start_digest and end_identity.get('source_sha256') else None)
            meta['finished_at']=now();summaries[agent]=report(out,rows,meta,config);summaries[agent]['run_status']=meta['status']
            write_index(report_dir,run_id,summaries)
            write(report_dir/'summary.json',{'run_id':run_id,'mode':run_mode,'agent_modes':actual_modes,'commit':sha,'agents':summaries,'note':'Do not average heterogeneous agent KPIs; E2E is evaluated independently.'})
            print('  JSON:',out,flush=True)
            if meta['trace']['status']=='complete':print('  TRACE:',out/'trace.md',flush=True)
        if stopped:break
    write(report_dir/'summary.json',{'run_id':run_id,'mode':run_mode,'agent_modes':actual_modes,'commit':sha,'agents':summaries,'requested_agents':list(agents),'interrupted':stopped,'note':'Do not average heterogeneous agent KPIs; E2E is evaluated independently.'})
    write_index(report_dir,run_id,summaries)
    print('\n리포트 폴더:',report_dir,flush=True)
    print('종합 JSON:',report_dir/'summary.json',flush=True)
    if (report_dir/'summary.md').exists():print('읽기용 요약:',report_dir/'summary.md',flush=True)
    if REFLECTION_AGENT in summaries:
        from ..reflection_agent.run import archive_report
        print('ZIP:',archive_report(report_dir),flush=True)
    return summaries


def compare(agent,mode):
    runs=list(previous(agent,mode))[:2]
    if len(runs)<2:return {'agent':agent,'status':'not_enough_runs'}
    (new,nm),(old,om)=runs; a=read(new/'metrics.json');b=read(old/'metrics.json')
    if agent==REFLECTION_AGENT:
        from ..reflection_agent.suite import compare_native
        return compare_native(a,nm,b,om)
    same=all(nm.get(k)==om.get(k) for k in ('gold_hash','metrics_hash','data_version_attestation','judge_enabled','judge_model','mode','evaluation_contract','trace_level'))
    if agent == 'e2e':
        same = same and all(nm.get(k) == om.get(k) for k in ('graph_budget', 'catalog_fingerprint', 'model_config', 'repeat')) and nm.get('catalog_fingerprint') is not None
    if agent == 'final_advice_agent':
        same = same and nm.get('model_config') == om.get('model_config') and not (
            nm.get('source_changed_during_run') or om.get('source_changed_during_run'))
    common=set(a.get('metrics',{}))&set(b.get('metrics',{}));deltas={k:{'old':b['metrics'][k],'new':a['metrics'][k],'delta':a['metrics'][k]['mean']-b['metrics'][k]['mean']} for k in sorted(common) if a['metrics'][k]['n']==b['metrics'][k]['n']} if same else {}
    result = {'agent':agent,'old':om['run_id'],'new':nm['run_id'],'comparable':same,'metric_deltas':deltas,'note':'Only equal golden, metric policy, mode, snapshot and judge settings can be compared. Equal per-metric n is required.'}
    if agent == 'final_advice_agent':
        from ..final_advice_agent.composition_evaluation import diagnostic_metric_deltas
        result['diagnostic_metric_deltas'] = diagnostic_metric_deltas(read(old/'results.json'), read(new/'results.json')) if same else {}
        result['diagnostic_note'] = 'Diagnostic only; each metric requires identical measured case IDs, not merely equal n.'
    return result
