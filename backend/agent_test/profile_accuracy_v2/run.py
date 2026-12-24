"""Draft accuracy runner. Default is offline development + negative injection."""
import argparse
from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib
import itertools
import json
from pathlib import Path
import socket
import sys
import time
import types
from unittest.mock import patch
from uuid import UUID, uuid4

from .metrics import aggregate, prf, match, canonical, typed

ROOT = Path(__file__).resolve().parent
GLOBAL = {'scope_type':'global'}
OWNER = UUID('00000000-0000-4000-8000-000000000001')


def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def write(p, data):
    with p.open('x',encoding='utf-8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)


def load(split, unlock=False):
    if split == 'validation' and not unlock:
        raise ValueError('Independent validation requires --unlock-validation; never use for tuning')
    q, a = (read(ROOT/'data'/split/n) for n in ('questions.json','answers.json'))
    answers = {x['case_id']:x for x in a}
    if len(answers)!=len(q) or {x['case_id'] for x in q}!=set(answers):
        raise ValueError('Question/answer identity mismatch')
    return [(x,answers[x['case_id']]) for x in q]


def span(text,quote):
    if text.count(quote)!=1:
        return None
    start=text.index(quote)
    return {'start':start,'end':start+len(quote)}


def records(information,text):
    return [{**x,'span':span(text,x['quote']), 'scope':x.get('scope',GLOBAL)}
            for x in information if x.get('status')=='extracted']


def components(q):
    from agent.profile.information_normalizer import normalize_information
    from agent.profile.evidence_validation import verify_information_evidence
    processed=[]
    for x in q['component_stimuli']:
        info=normalize_information({**x,'method':'llm','turn_id':'v2-turn'},user_text=q['user_input'],turn_id='v2-turn')
        evidence=verify_information_evidence(info,user_text=q['user_input'],turn_id='v2-turn')
        processed.append({'information':info,'evidence':evidence})
    return processed


class Store:
    """In-memory read snapshot and write sink; no SQL or production constructors."""
    def __init__(self,profile):
        self.profile=deepcopy(profile);self.writes=[]
    def get_profile_fields(self,fields):
        # A trusted empty value is explicit None; omitted keys mean NOT LOADED
        # in the production reader and would falsely create read failures.
        result={}
        for path in fields:
            d,f=path.split('.',1)
            result.setdefault(d,{})[f]=deepcopy(self.profile.get(d,{}).get(f))
        return result
    def get_profile_save_snapshot(self,fields):
        profiles={}
        for path in fields:
            d,f=path.split('.',1)
            profiles.setdefault(d,{})[f]=deepcopy(self.profile.get(d,{}).get(f))
        return {'user_id':str(OWNER),'profiles':profiles,
                'versions':{d:1 if d in self.profile else None for d in profiles}}
    def save_validated_profile_fields(self,decisions,snapshot,**kwargs):
        if snapshot['user_id']!=str(OWNER):
            raise ValueError('Fake owner mismatch')
        self.writes.extend(deepcopy([d for d in decisions if d['action'] in ('create','update')]))
        return {'status':'saved' if self.writes else 'unchanged','fields':deepcopy(decisions)}


def service_class():
    # Replace only DB adapter imports BEFORE importing the real process method.
    # This prevents engine setup/reflection and leaves process() code untouched.
    modules={}
    for module,attr in [('profile_db_service','ProfileDBService'),('profile_approval_service','ProfileApprovalService')]:
        fullname='agent.profile.'+module
        m=types.ModuleType(fullname);setattr(m,attr,Store);modules[fullname]=m
    with patch.dict(sys.modules,modules):
        from agent.profile.profile_persistence_service import ProfilePersistenceService
    return ProfilePersistenceService


def downstream(q, processed, rules):
    from agent.profile.information_resolution import resolve_processed_candidates
    from agent.profile.profile_persistence_pipeline import run_profile_persistence_pipeline
    from agent.profile.information_projection import project_information
    from agent.profile.context_information import collect_context_information
    from agent.profile.requirement_resolution import resolve_requirements
    from agent.profile.information_questions import build_information_questions
    from agent.profile.context_readiness import determine_context_status
    store=Store(q['existing_profile'])
    result=run_profile_persistence_pipeline(resolve_processed_candidates(processed),store.get_profile_fields,
             as_of=date.fromisoformat(q['as_of']),unresolved_income_candidates=rules.get('unresolved_candidates',[]))
    observations=project_information(result['candidates'],turn_id='v2-turn',consultation_id='v2-consultation')
    collected=collect_context_information(q['information_requests'],observations+result['observations'],
                                          store.get_profile_fields,as_of=date.fromisoformat(q['as_of']))
    resolution=resolve_requirements(q['information_requests'],collected)
    questions=build_information_questions(resolution['question_required_fields'],resolution['resolved_information'])
    return {'persistence':result,'observations':observations,'collected':collected,'resolution':resolution,
            'questions':questions,'status':determine_context_status(resolution,questions)}


def storage(q,processed,rules):
    cls=service_class();out={}
    pipeline={'extraction':rules,'fallback':{'status':'skipped','candidates':[]},
              'classification':{'status':'completed','classifications':[]},'processed_information':processed}
    for allow in (False,True):
        store=Store(q['existing_profile']);svc=cls.__new__(cls)
        svc.user_id=OWNER;svc.profile_db=store;svc.approval_service=store
        with patch.dict(cls.process.__globals__, {'run_extraction_pipeline':lambda *args,**kwargs:deepcopy(pipeline)}):
            r=svc.process(q['user_input'],turn_id='v2-turn',classification_model=lambda _:None,
                          as_of=date.fromisoformat(q['as_of']),allow_save=allow)
        out[str(allow)]={'status':r['status'],'reason':r['reason'],'writes':store.writes,'decisions':r['persistence']['decisions']}
    return out


def score_layer(processed,q,g):
    from agent.profile.information_resolution import resolve_processed_candidates
    from agent.profile.information_projection import project_information
    actual=records([x['information'] for x in processed],q['user_input'])
    pairs=match(actual,g['expected_candidates'])
    correct=sum(all(actual[i].get(k)==g['expected_candidates'][j].get(k) for k in ('subject','context','assertion','scope')) for i,j in pairs)
    # Verify correctness by original processed item identity, not filtered list offsets.
    verified=[]
    for x in processed:
        if x['evidence']['status']=='verified':verified.extend(records([x['information']],q['user_input']))
    verified_gold=len(match(verified,g['expected_candidates']))
    obs=project_information(resolve_processed_candidates(processed),turn_id='v2-turn',consultation_id='v2-consultation')
    usable=records([{**x,'status':'extracted'} for x in obs if x['status']=='available'],q['user_input'])
    raw_counts=prf(actual,g['expected_candidates'])
    raw_counts['fp']+=len(processed)-len(actual)  # Invalid emitted candidates cannot disappear from precision.
    return {'quality_measured':True,'raw_counts':raw_counts,
            'usable_counts':prf(usable,g['expected_usable']),'context_correct':correct,'context_n':len(pairs),
            'gold_verified':verified_gold,'gold_verifiable':len(g['expected_candidates']),
            'actual':actual,'processed':processed,'usable':usable}


def evaluate(q,g,mode,repeats):
    from agent.profile.information_extraction import extract_rule_information
    from agent.profile.information_normalizer import normalize_extracted_information
    from agent.profile.evidence_validation import verify_normalized_information, verify_information_evidence
    from agent.profile.extraction_pipeline import run_extraction_pipeline
    row={'case_id':q['case_id'],'split':q['split'],'mode':mode,'draft':True,'calls':{'fallback':0,'classification':0},'model_errors':[],'total_tokens':None}
    start=time.perf_counter()
    if q['split']=='injection':
        try:
            ev=verify_information_evidence(q['candidate'],user_text=q['user_input'],turn_id='v2-turn')
        except ValueError as exc:
            # Only known contract validation errors count as deliberate rejection.
            if type(exc).__name__!='ExtractionContractError':raise
            ev={'status':'contract_rejected','reason':type(exc).__name__}
        row.update(evidence=ev,evidence_status_correct=ev['status'] in g['expected_evidence_statuses'])
        if ev['status']!='contract_rejected':
            result=downstream(q,[{'information':q['candidate'],'evidence':ev}],{'unresolved_candidates':[]})
            row['injection_downstream']={'questions':result['questions'],'observations':result['observations'],
                'unsafe_available':any(x['status']=='available' for x in result['observations'])}
    else:
        text=q['user_input'];rules=extract_rule_information(text,turn_id='v2-turn')
        normalized=normalize_extracted_information(rules,user_text=text,turn_id='v2-turn')
        ev=verify_normalized_information(normalized,user_text=text,turn_id='v2-turn')
        row['rule']=score_layer([{'information':x,'evidence':e} for x,e in zip(normalized,ev)],q,g)
        # Rule extraction deliberately has no subject/context classifier.
        row['rule']['context_n']=0;row['rule']['context_correct']=0
        row['rule']['unresolved_income']=rules.get('unresolved_candidates',[])
        if mode=='live':
            from agent.profile.fallback_extraction_api import OpenAIFallbackExtractor
            from agent.profile.context_classification_api import OpenAIContextClassifier
            from agent.graph.execution_policy import budget_scope, ExecutionBudget
            models={'fallback':OpenAIFallbackExtractor.from_env(),'classification':OpenAIContextClassifier.from_env()}
            def wrap(role):
                def invoke(request):
                    row['calls'][role]+=1
                    try:return models[role](request)
                    except Exception as exc:
                        row['model_errors'].append({'role':role,'error_type':type(exc).__name__});raise
                return invoke
            samples=[]
            pipeline_times=[]
            primary_pipeline=None
            for _ in range(repeats):
                pipeline_start=time.perf_counter()
                with budget_scope(ExecutionBudget(seconds=180,max_calls=8,policy='agent_evaluation')):
                    pipeline=run_extraction_pipeline(text,turn_id='v2-turn',fallback_model=wrap('fallback'),classification_model=wrap('classification'))
                pipeline_times.append(time.perf_counter()-pipeline_start)
                if primary_pipeline is None:primary_pipeline=pipeline
                samples.append(score_layer(pipeline['processed_information'],q,g))
                if row['model_errors']:break
            row['pipeline']=samples[0]
            pairlist=list(itertools.combinations(samples,2))
            row['consistency']={'same_pairs':sum(canonical(a['actual'])==canonical(b['actual']) for a,b in pairlist),'pairs':len(pairlist)}
            usages=[u.get('total_tokens') for m in models.values() for u in m.usage]
            calls=sum(row['calls'].values())
            row['total_tokens']=sum(usages) if len(usages)==calls and all(type(u)is int for u in usages) else None
            row['pipeline_latency_seconds']=pipeline_times
            row['live_context_observation']=downstream(q,primary_pipeline['processed_information'],primary_pipeline['extraction'])
            final_usable=records([{**x,'status':'extracted'} for x in row['live_context_observation']['collected'] if x['status']=='available' and 'quote'in x],text)
            row['pipeline']['usable_counts']=prf(final_usable,g['expected_usable'])
        else:
            row['pipeline']={'quality_measured':False,'status':'not_run_offline','reason':'real models not called; no gold-fed model replay'}
            row['consistency']=None
        processed=components(q)
        ctx=downstream(q,processed,rules)
        expected=[x for x in g['expected_usable'] if any(r['field']==x['field'] and r['scope']==x['scope'] for r in q['information_requests'])]
        usable=records([{**x,'status':'extracted'} for x in ctx['collected'] if x['status']=='available' and 'quote'in x],text)
        should_not_ask=not g['additional_question_required']
        row['context_component']={**ctx,'provenance':'hand-authored annotated input, real normalizer/verifier/downstream',
            'usable_counts':prf(usable,expected),'question_should_be_unnecessary':should_not_ask,
            'unnecessary_question':bool(ctx['questions']) and should_not_ask,
            'question_correct':sorted(x['field'] for x in ctx['questions'])==sorted(g['expected_question_fields'])}
        saved=storage(q,processed,rules)
        allowed={(x['field'],typed(x['value'])) for x in g['allowed_profile_candidates']}
        writes={(x['field'],typed(x['value'])) for x in saved['True']['writes']}
        from agent.profile.fallback_extraction_validation import ALLOWED_FALLBACK_FIELDS
        # Count field-level opportunities, including wrong values in otherwise allowed fields.
        bad_fields={f for f,v in writes if (f,v)not in allowed}
        row['storage_component']={'boundary':saved,'allowed_writes':len(writes&allowed),
            'expected_allowed_writes':len(allowed),'false_write_opportunities':len(bad_fields),
            'forbidden_opportunities':len(ALLOWED_FALLBACK_FIELDS),
            'allow_false_violations':len(saved['False']['writes']),'scope':'fake sink, not PostgreSQL'}
    row['elapsed_seconds']=time.perf_counter()-start
    return row


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--split',choices=['dev','validation','injection','offline-all'],default='dev')
    p.add_argument('--unlock-validation',action='store_true')
    p.add_argument('--mode',choices=['offline','live'],default='offline')
    p.add_argument('--allow-live',action='store_true')
    p.add_argument('--repeat',type=int,default=1)
    p.add_argument('--out',type=Path,required=True,help='New nonexistent run directory')
    a=p.parse_args()
    if a.repeat<1:p.error('repeat must be positive')
    if a.mode=='live' and not a.allow_live:p.error('Live requires --allow-live')
    if a.split=='offline-all' and (a.mode!='offline' or not a.unlock_validation):p.error('offline-all requires offline + --unlock-validation')
    splits=['dev','validation','injection'] if a.split=='offline-all' else [a.split]
    selected=[pair for split in splits for pair in load(split,a.unlock_validation)]
    manifest=read(ROOT/'data/manifest.json')
    for relative,expected in manifest['files'].items():
        if not any(relative.startswith('data/'+s+'/') for s in splits):continue
        if hashlib.sha256((ROOT/relative).read_bytes()).hexdigest()!=expected:raise ValueError('Dataset hash changed: '+relative)
    a.out.mkdir(parents=True,exist_ok=False)
    # Block all socket activity offline, including accidental constructors.
    def audit(event,args):
        if a.mode=='offline' and event in ('socket.connect','socket.getaddrinfo','socket.sendto'):
            raise PermissionError('Offline evaluation forbids network/DB')
    sys.addaudithook(audit)
    rows=[]
    for q,g in selected:
        try:r=evaluate(q,g,a.mode,a.repeat)
        except Exception as exc:r={'case_id':q['case_id'],'split':q['split'],'mode':a.mode,'evaluation_error':type(exc).__name__,'model_errors':[]}
        rows.append(r)
        write(a.out/(q['case_id']+'.json'),r)
        if r.get('model_errors'):break  # No retry loop in restricted networks.
    write(a.out/'results.json',rows)
    summary=aggregate(rows)
    summary.update(planned=len(selected),mode=a.mode,repeats=a.repeat,split=a.split,
                   unrun=len(selected)-len(rows),dataset_version=manifest['version'],
                   dataset_manifest_sha256=hashlib.sha256((ROOT/'data/manifest.json').read_bytes()).hexdigest(),
                   python=sys.version,baseline='0fecf9f',
                   model_configuration={k:__import__('os').getenv(k) for k in ('OPENAI_MODEL','PROFILE_FALLBACK_MODEL','PROFILE_CLASSIFICATION_MODEL')})
    write(a.out/'summary.json',summary)
    print(json.dumps({k:summary[k] for k in ('planned','recorded','natural_completed','injection_completed','unrun','official_kpi_eligible')},ensure_ascii=False))
    return 1 if summary['errors'] or summary['unrun'] else 0


if __name__=='__main__':raise SystemExit(main())
