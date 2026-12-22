"""Compact reproducible Markdown + CSV reports. No LLM, network, or GPU usage."""
from pathlib import Path
from .run_recovery import failure_hint
import csv
import json
import zipfile
from .primary_data import read_json, write_json, coverage, hash_value, LEARNED_PROMPT, ROUTES, ids, adapter_digest

STAGES=['00_environment','01_model_benchmark','02_training_experiment','03_final_training','04_final_test','05_result_analysis','06_hf_upload']
PURPOSES=[
 'Environment, dataset integrity and coverage. No held-out questions or predictions are used for selection.',
 'Catalog-aware comparison on identical dev rows and confirmation of local shortlist; OpenAI is a reference.',
 'Learn ID mapping without template descriptions. Common LoRA16 pilot, then rank/precision ablation.',
 'Train the frozen choice from the original base on all train rows. Completion-only SFT, no catalog at inference.',
 'Held-out synthetic test and separate official oracle projection. No model selection after viewing these results.',
 'Summarize measured outcomes, matched-precision learning effect and deployment comparison; export adapter only.',
 'Preview or upload the evaluated LoRA to a new private Hugging Face model repository.'
]


def _cell(x):
    if x is None:return 'N/A'
    if isinstance(x,float):return f'{x:.4f}'
    return str(x).replace('|','\\|').replace('\n',' ')


def _table(rows,keys):
    if not rows:return ['No results yet.']
    return ['| '+' | '.join(keys)+' |','| '+' | '.join('---' for _ in keys)+' |']+['| '+' | '.join(_cell(r.get(k)) for k in keys)+' |' for r in rows]


def _csv(path,rows):
    if not rows:return
    with Path(path).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)


def _maybe(path):return read_json(path) if path.is_file() else None


def _saved(w,fn):
    try:return fn(),None
    except (OSError,ValueError,RuntimeError,ImportError) as exc:return None,type(exc).__name__+': '+failure_hint(exc)


def detailed(w,split):
    """Full all-ID, route, cardinality and context coverage, with matched precision baseline."""
    table=w.final_table(split)
    base=w.matched_base(split);tuned=read_json(w.out/'final'/f'{split}_result.json')
    choice=w._final_ready();catalog_base=w._read_base(choice['model_key'],split)
    mode=w.cfg['openai_strict_additional'];api,_=w.api_metrics(split,strict=mode)
    sources={'base_matched':base['metrics'],'tuned':tuned['metrics'],'base_catalog':catalog_base['metrics'],'openai':api}
    per=[]
    for t in w.cat['templates']:
        key=t['id'];row={'template_id':key,'strategy':key in w.cat['strategy_ids']}
        for name,m in sources.items():
            values=m['per_template'][key]
            for metric in ('support','precision','recall','f1','tp','fp','fn'):row[name+'_'+metric]=values[metric]
        row['delta_f1_pp']=(row['tuned_f1']-row['base_matched_f1'])*100 if row['tuned_support'] else None
        per.append(row)
    slices=[]
    for group in ('per_route','per_slice','per_kind'):
        keys=sorted({k for m in sources.values() for k in m.get(group,{})})
        for key in keys:
            r={'group':group,'key':key}
            for name,m in sources.items():
                v=m.get(group,{}).get(key,{})
                r[name+'_n']=v.get('n',0);r[name+'_score']=v.get('exact',v.get('accuracy'))
            slices.append(r)
    folder=w.out/'reports';folder.mkdir(parents=True,exist_ok=True)
    _csv(folder/f'{split}_all_templates.csv',per);_csv(folder/f'{split}_slices.csv',slices)
    _csv(folder/f'{split}_errors.csv',w.error_rows(split))
    write_json(folder/f'{split}_details.json',{'table':table,'templates':per,'slices':slices})
    return table,per,slices


def stage_report(w,stage):
    if stage not in STAGES:raise ValueError('Unknown report stage')
    w.check_compatible()
    i=STAGES.index(stage);folder=w.out/'reports';folder.mkdir(parents=True,exist_ok=True)
    lines=[f'# {stage} | {w.cfg["run_name"]}', '',PURPOSES[i], '',
           f'- Profile: {"smoke (not eligible for final test)" if w.cfg["smoke"] else "full"}',
           f'- Catalog: {len(w.cat["templates"])} IDs, {len(w.cat["strategy_ids"])} strategy IDs, {len(ROUTES)} routes; max 4 IDs / max 1 strategy.',
           '- Learned input: question, recent, optional active consultation; no template definitions or label list. Baseline + catalog is labeled separately.',
           '- Data: synthetic core + partition-local composition extensions; official source oracles are review_required, not verified real-user traffic.',
           f'- Frozen experiment: {"yes" if (w.out/"experiment.json").exists() else "preview"}', '']
    notes=[];data={'stage':stage,'protocol':'learned_no_catalog_v2','run_name':w.cfg['run_name']}
    data['readiness']=w.readiness()
    if data['readiness']:lines+=['## Configuration warnings']+['- '+x for x in data['readiness']]+['']
    if i==0:
        rows=[]
        for name,c in {**w.coverage,'selected_dev':coverage(w.dev,w.cat),'pilot_train':coverage(w.pilot,w.cat)}.items():
            rows.append({'split':name,'n':c['n'],'IDs':sum(v>0 for v in c['labels'].values()),'routes':sum(v>0 for v in c['routes'].values()),**{f'{j}_IDs':c['cardinality'].get(str(j),0) for j in range(5)},'recent':c['contexts']['recent'],'active':c['contexts']['active_consultation']})
        lines+=['## Coverage']+_table(rows,list(rows[0]))
        data['coverage']={**w.coverage,'selected_dev':coverage(w.dev,w.cat),'pilot_train':coverage(w.pilot,w.cat)}
        _csv(folder/'dataset_coverage.csv',[{'id':t['id'],**{s:w.coverage[s]['labels'][t['id']] for s in w.splits}} for t in w.cat['templates']])
        lines+=['','The current production path does not pass reference_context to the first selector. Recent/active context is tested; downstream memory resolution is outside this experiment.']
    if i in (0,1):
        pf=_maybe(w.out/'preflight.json');data['preflight']=pf
        lines+=['','## Environment preflight',('Not run (GPU and model-tokenizer checks still required).' if pf is None else '```json\n'+json.dumps(pf,ensure_ascii=False,indent=2)+'\n```')]
    if i in (1,5):
        rows,err=_saved(w,w.benchmark_table);data['benchmark']=rows
        lines+=['','## Catalog-aware baseline (dev)']+_table(rows or [],['name','n','exact_match','template_macro_f1_supported','valid_rate','latency_mean_ms','mean_input_tokens','infer_peak_reserved_gib'])
        if err:notes.append(err)
    if i in (1,2,3,5):
        short=_maybe(w.out/'shortlist.json');data['shortlist']=short
        lines+=['','## Confirmed shortlist',_cell(short or 'Not confirmed')]
    if i in (2,5):
        rows,err=_saved(w,w.pilot_table);data['pilots']=rows
        lines+=['','## No-catalog pilots (dev)']+_table(rows or [],['name','n','exact_match','template_macro_f1_supported','valid_rate','train_seconds','train_peak_reserved_gib'])
        if err:notes.append(err)
    if i in (2,3,4,5):
        choice=_maybe(w.out/'final_choice.json');data['choice']=choice
        lines+=['','## Final choice',_cell(choice or 'Not confirmed')]
    if i==2:
        from .primary_data import hash_file
        for path in sorted((w.out/'diagnostics').glob('*/summary.json')):
            name=path.parent.name
            manifest=_maybe(path.parent/'diagnostic_manifest.json')
            if not manifest or manifest.get('diagnostic_only') is not True:
                continue
            if (manifest.get('parent_experiment_sha256')!=hash_file(w.out/'experiment.json')
                    or manifest.get('choice')!=choice):
                notes.append(f'{name} 진단의 원본 실험 또는 모델 선택이 달라 제외했습니다.')
                continue
            result=read_json(path)
            data.setdefault('overfit_diagnostics',{})[name]=result
            loss=result['loss']
            cfg=result['config']
            lines+=['',f'## Overfit Test · {name}', '',
                    f"**{result['diagnosis']['status']}** · {result['model']} / {result['method']} · Train {result['n']}건 · {loss['logged_steps']}/{cfg['pilot_max_steps']} steps",
                    '', '동일한 학습 샘플로 원본 모델과 진단용 어댑터를 비교했습니다. 새 질문에 대한 일반화 성능은 Dev에서 별도로 확인해야 합니다. 모델 선정에는 반영하지 않습니다.',
                    '', f"Train loss 첫 기록 {_cell(loss['first_logged_train_loss'])} → 마지막 기록 {_cell(loss['last_logged_train_loss'])}",
                    '', '### 학습 전후 비교', '',
                    '비율은 0~1로 표시하며 missed_ids와 extra_ids는 개수입니다.', '']
            lines+=_table(result['comparison'],['metric','before','after','change'])
            lines+=['',f'[진단 상세 JSON](../diagnostics/{name}/summary.json) · [비교 CSV](../diagnostics/{name}/comparison.csv)']
    if i in (3,5):
        t=_maybe(w.out/'final/training_result.json');data['training']=t
        lines+=['','## Full training']+_table([t] if t else [],['train_n','dev_n','train_seconds','peak_reserved_gib','best_eval_loss','trainable_parameters','mean_train_tokens','max_train_tokens'])
        rows,err=_saved(w,lambda:w.final_table('dev'));data['final_dev']=rows
        lines+=['','## Final dev']+_table(rows or [],['name','n','exact_match','template_macro_f1_supported','valid_rate','mean_input_tokens'])
        if err:notes.append(err)
    if i in (4,5):
        for split in ('test','official'):
            result,err=_saved(w,lambda:detailed(w,split))
            lines+=['',f'## {split.upper()} (held out)']
            if result is None:lines+=['Not completed.'];notes.append(split+': '+str(err));continue
            table,per,slices=result;data[split]=table
            lines+=_table(table,['name','n','exact_match','route_accuracy','template_macro_f1_supported','valid_rate','mean_input_tokens','latency_mean_ms','missed_ids','extra_ids'])
            matched=next(r for r in table if r['name']=='Base matched (no catalog)');tuned=next(r for r in table if r['name']=='Tuned (no catalog)')
            lines+=['',f'**Matched precision / prompt exact-match delta: {(tuned["exact_match"]-matched["exact_match"])*100:+.2f} percentage points.**',
                    'Catalog-aware OpenAI and catalog-aware base are deployment references, not controlled learning-effect baselines.',
                    '', '### Accuracy by number of selected IDs and context']
            lines+=_table([r for r in slices if r['group']=='per_slice'],['key','tuned_n','base_matched_score','tuned_score','openai_score'])
            lines+=['','### Weak supported templates (up to 8)']+_table(sorted([r for r in per if r['tuned_support']],key=lambda r:r['tuned_f1'])[:8],['template_id','tuned_support','tuned_precision','tuned_recall','tuned_f1','delta_f1_pp'])
            lines+=['',f'All 53 IDs: `{split}_all_templates.csv`. All routes/context slices: `{split}_slices.csv`. Zero-support rows are not evidence of quality.']
        meta=_maybe(w.out/'official_projection.json')
        if meta:lines+=['','### Official oracle projection limitations','```json\n'+json.dumps(meta,ensure_ascii=False,indent=2)+'\n```'];data['official_projection']=meta
    if i in (1,4,5):
        usage=[]
        for f in sorted((w.out/'api').glob('*_metadata.json')):
            m=read_json(f);u=m.get('usage',{})
            usage.append({'stage':f.stem.replace('_metadata',''),'status':'completed','resolved_model':m.get('resolved_model'),'n':m.get('n'),
                          'input_tokens':u.get('input_tokens'),'output_tokens':u.get('output_tokens'),'cached_input_tokens':u.get('cached_input_tokens'),'reasoning_tokens':u.get('reasoning_tokens')})
        for f in sorted((w.out/'api').glob('*_journal.json')):
            tag=f.stem.removesuffix('_journal')
            if (f.parent/f'{tag}_metadata.json').is_file():continue
            records=read_json(f).get('records',[])
            if not records:continue
            token_names=('input_tokens','output_tokens','cached_input_tokens','reasoning_tokens')
            usage.append({'stage':tag,'status':'partial journal','resolved_model':records[0].get('resolved_model'),'n':len(records),**{k:sum(r['usage'][k] for r in records) if all(r.get('usage',{}).get(k) is not None for r in records) else None for k in token_names}})
        for f in sorted((w.out/'api').glob('*_revision_conflict.json')):
            v=read_json(f);u=v.get('usage',{})
            usage.append({'stage':f.stem.removesuffix('_revision_conflict'),'status':'rejected revision','resolved_model':v.get('actual_model'),'n':1,**{k:u.get(k) for k in ('input_tokens','output_tokens','cached_input_tokens','reasoning_tokens')}})
        data['api_usage']=usage;lines+=['','## Recorded API usage']+_table(usage,['stage','status','resolved_model','n','input_tokens','output_tokens','cached_input_tokens','reasoning_tokens'])
        lines+=['Interrupted transport requests may have been billed without a recorded response; token totals are recorded usage, not a billing statement.']
    failures=_maybe(w.out/'failures.json');exclusions=_maybe(w.out/'exclusions.json')
    events=_maybe(w.out/'stage_events.json') or []
    data.update(failures=failures,exclusions=exclusions,notes=notes,stage_events=events)
    lines+=['','## Failures and explicit exclusions',_cell(failures or 'None recorded'),_cell(exclusions or 'None approved')]
    if events:lines+=['','## Recent stage errors']+_table(events[-10:],['time','stage','error_type','hint'])
    if notes:lines+=['','## Pending / unavailable']+['- '+n for n in notes]
    lines+=['','No unmeasured score is imputed. This is an isolated first-stage decision evaluation; no downstream extraction, execution or financial-answer validation.']
    path=folder/(stage+'.md');path.write_text('\n'.join(lines)+'\n',encoding='utf-8');write_json(folder/(stage+'.json'),data)
    return path


def export_adapter(w):
    """Export frozen adapter and the exact inference contract, not secrets or model caches."""
    choice=w._final_ready();w.final_table('test');w.final_table('official')
    if adapter_digest(w.out/'final/adapter')!=w._verified_adapter_hash:raise ValueError('Adapter changed after evaluation')
    stage_report(w,'05_result_analysis')
    contract={'protocol':'learned_no_catalog_v2','model':w.model_map[choice['model_key']]['id'],'revision':choice['model_revision'],
              'model_spec':w.model_map[choice['model_key']],'quantization':w.method_map[choice['method_key']]['quantization'],'system_prompt':LEARNED_PROMPT,
              'input_fields':['question','recent','active_consultation','reference_context'],'include_catalog':False,
              'max_length':w.cfg['max_length'],'max_new_tokens':w.cfg['max_new_tokens'],'decoding':'greedy',
              'output':'route + selections[].template_id; raw validation, max four IDs and one strategy',
              'adapter_hash':w._verified_adapter_hash,'server_registry_hash':hash_value(w.cat),'production_integration_validated':False}
    write_json(w.out/'inference_contract.json',contract)
    path=w.out/'adapter_export.zip'
    tmp=path.with_suffix('.zip.tmp')
    with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for f in (w.out/'final/adapter').rglob('*'):
            if f.is_file():z.write(f,f.relative_to(w.out))
        for f in [w.out/'inference_contract.json',w.out/'experiment.json',w.out/'model_revisions.json',w.out/'final_choice.json',w.out/'final/training_result.json',w.out/'final/loss_history.json',w.out/'official_projection.json']:
            if f.is_file():z.write(f,f.relative_to(w.out))
        for f in (w.out/'reports').glob('*'):
            if f.is_file():z.write(f,f.relative_to(w.out))
        for name in ['catalog.json','routing_schema.json','dataset_manifest.json','composition_manifest.json']:
            z.write(w.data/name,'server_validation/'+name)
        for name in ('__init__.py','local_model.py','primary_data.py','run_recovery.py'):
            z.write(Path(__file__).resolve().parent/name,'inference/engine/'+name)
        z.writestr('inference_prompt.txt',LEARNED_PROMPT+'\n')
        z.writestr('integration.txt','Primary only. Use inference_contract.json; never append catalog descriptions. Catalog is for server validation only. Extraction/runtime unchanged. Add the extracted inference/ directory to sys.path and import engine.local_model.predict_learned. Production integration not validated.\n')
    with zipfile.ZipFile(tmp) as z:
        if z.testzip() is not None:raise ValueError('Adapter export CRC error')
    tmp.replace(path)
    return path
