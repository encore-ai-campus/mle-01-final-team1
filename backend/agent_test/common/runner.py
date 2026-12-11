from __future__ import annotations
import os, sys, importlib, subprocess, time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4
from copy import deepcopy
from .schema import ROOT, REPO, BACKEND, AGENTS, read, write, digest, load_cases, load_metrics, safe_json
from .metrics import check
from .report import classify, report, record
from .options import NeedsLive, NotSupported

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
    for p in sorted((ROOT/agent/'results').glob('*/metadata.json'),reverse=True):
        try:
            m=read(p)
            if m.get('mode')==mode and (p.parent/'results.json').exists():yield p.parent,m
        except (OSError,ValueError):continue


def select_cases(agent,mode,*,ids=None,quick=False,failed_only=False,include_multi=False):
    cases=[c for c in load_cases(agent) if mode in c['modes'] and c['gold_status']!='deprecated' and (include_multi or c.get('category')!='multi_scenario')]
    if ids:
        known={c['case_id']:c for c in cases};unknown=set(ids)-set(known)
        if unknown:raise ValueError(f'Unknown/inapplicable case IDs: {sorted(unknown)}')
        cases=[known[i] for i in dict.fromkeys(ids)]
    if failed_only:
        prior=next(previous(agent,mode),None)
        if not prior:raise ValueError('No previous run for this mode')
        rows=read(prior[0]/'results.json')
        failed={r['case_id'] for r in rows if r['status']=='failed' or r.get('failed_checks')}
        cases=[c for c in cases if c['case_id'] in failed]
    if quick:cases=cases[:3]
    return cases


def failure(case,status,reason):
    return {**record(case,None,[]),'status':status,'error_type':reason}


def execute(agents,opts,*,ids=None,quick=False,failed_only=False,include_multi=False):
    global _OFFLINE
    run_id=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')+'_'+uuid4().hex[:6]
    report_dir=ROOT/'reports'/run_id;report_dir.mkdir(parents=True,exist_ok=False)
    summaries={}; stopped=False; sha=commit()
    for agent in agents:
        out=ROOT/agent/'results'/run_id;out.mkdir(parents=True,exist_ok=False)
        config=load_metrics(agent)
        try:cases=select_cases(agent,opts.mode,ids=ids,quick=quick,failed_only=failed_only,include_multi=include_multi)
        except Exception as exc:
            meta={'agent':agent,'mode':opts.mode,'run_id':run_id,'planned_cases':0,'planned_official':0,'status':'selection_error','error_type':type(exc).__name__,'started_at':now(),'finished_at':now(),'commit':sha}
            summaries[agent]=report(out,[],meta,config);summaries[agent]['run_status']='selection_error';print(f'[{agent}] case selection error: {exc}');continue
        meta={'agent':agent,'mode':opts.mode,'run_id':run_id,'planned_cases':len(cases),'planned_official':sum(c['gold_status'] in {'approved','frozen'} for c in cases),'case_ids':[c['case_id'] for c in cases],'gold_hash':digest(cases),'metrics_hash':digest(config),'commit':sha,'baseline_tree':'8d09c55da7bcca5ba75b80d50d11a9fbd2ec33f3','data_version_attestation':opts.data_version,'judge_enabled':opts.judge,'judge_model':opts.judge_model,'model_config':{k:os.getenv(k) for k in ('OPENAI_MODEL','SUPERVISOR_PLANNING_MODEL','FUND_MODEL','FINAL_ADVICE_MODEL') if os.getenv(k)},'started_at':now(),'status':'running'}
        rows=[]; report(out,rows,meta,config)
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
                    try:batch,meta['native_runner_exit_code']=module.run_batch(api,opts,out)
                    except NotSupported as exc:batch_error=('not_supported',str(exc))
                    except Exception as exc:batch_error=('execution_error',type(exc).__name__)
            for case in cases:
                start=time.perf_counter()
                try:
                    if agent=='e2e':
                        if case['kind']!='api':r=failure(case,'not_supported','Cross-session memory/DB trace adapter not implemented in current main')
                        elif batch_error:r=failure(case,*batch_error)
                        else:r=module.grade(case,batch.get(case['case_id']),opts)
                    else:r=module.run(case,opts)
                    r=classify(r,config)
                    safe_json(r) # prevent unserializable output from breaking the whole run
                except NeedsLive as exc:r=failure(case,'not_run',str(exc))
                except NotSupported as exc:r=failure(case,'not_supported',str(exc))
                except ModuleNotFoundError as exc:r=failure(case,'execution_error','MissingModule:'+str(exc.name))
                except Exception as exc:r=failure(case,'execution_error',type(exc).__name__)
                if 'elapsed_seconds' not in r:r['elapsed_seconds']=round(time.perf_counter()-start,4)
                r.update(agent=agent,run_id=run_id,mode=opts.mode)
                rows.append(r); report(out,rows,meta,config)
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
            meta['finished_at']=now();summaries[agent]=report(out,rows,meta,config);summaries[agent]['run_status']=meta['status']
            write(report_dir/'summary.json',{'run_id':run_id,'mode':opts.mode,'commit':sha,'agents':summaries,'note':'Do not average heterogeneous agent KPIs; E2E is evaluated independently.'})
            print('  JSON:',out,flush=True)
        if stopped:break
    write(report_dir/'summary.json',{'run_id':run_id,'mode':opts.mode,'commit':sha,'agents':summaries,'requested_agents':list(agents),'interrupted':stopped,'note':'Do not average heterogeneous agent KPIs; E2E is evaluated independently.'})
    print('\n종합 JSON:',report_dir/'summary.json',flush=True)
    return summaries


def compare(agent,mode):
    runs=list(previous(agent,mode))[:2]
    if len(runs)<2:return {'agent':agent,'status':'not_enough_runs'}
    (new,nm),(old,om)=runs; a=read(new/'metrics.json');b=read(old/'metrics.json')
    same=all(nm.get(k)==om.get(k) for k in ('gold_hash','metrics_hash','data_version_attestation','judge_enabled','judge_model','mode'))
    common=set(a.get('metrics',{}))&set(b.get('metrics',{}));deltas={k:{'old':b['metrics'][k],'new':a['metrics'][k],'delta':a['metrics'][k]['mean']-b['metrics'][k]['mean']} for k in sorted(common) if a['metrics'][k]['n']==b['metrics'][k]['n']} if same else {}
    return {'agent':agent,'old':om['run_id'],'new':nm['run_id'],'comparable':same,'metric_deltas':deltas,'note':'Only equal golden, metric policy, mode, snapshot and judge settings can be compared. Equal per-metric n is required.'}
