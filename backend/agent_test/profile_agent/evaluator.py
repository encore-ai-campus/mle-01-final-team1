"""Evaluate real current Profile contracts and legacy memory independently.
No fake profile writes; no production DB is touched by these cases.
"""
from copy import deepcopy
from ..common.metrics import check, exact, set_metrics, MISSING
from ..common.report import record
from ..common.options import NotSupported
from ..common.trace import current_trace


def _flat(values):
    return {f'{d}.{k}':v for d,fields in values.items() if isinstance(fields,dict) for k,v in fields.items()}


def run(case,opts):
    log=current_trace()
    inp=deepcopy(case['input']);exp=case['expected'];kind=case['kind'];checks=[];metrics={};obs={'llm_calls':0,'total_tokens':0,'storage':'isolated_in_memory_or_read_only'}
    if kind=='profile_memory':
        # Deliberately measure the actual memory service, not a made-up integrated Profile API.
        from agent.memory.memory_service import MemoryService
        from agent.supervisor.tools.ports import normalize_memory_result
        service=MemoryService(); id_to_label={};writes=[]
        for item in inp['memories']:
            result=log.call('memory.save',service.save_memory,deepcopy(item['request']),authenticated_user_id=item['user_id'],input_data={'request':item['request'],'user_id':item['user_id']},message='격리 메모리 적재');writes.append(result)
            if result.get('memory_id'):id_to_label[result['memory_id']]=item['label']
        for operation in inp.get('extra_writes',[]):writes.append(log.call('memory.save',service.save_memory,deepcopy(operation['request']),authenticated_user_id=operation['user_id'],input_data={'request':operation['request'],'user_id':operation['user_id']},message='격리 메모리 추가 적재'))
        raw=log.call('memory.search',service.search_memory,inp['request'],authenticated_user_id=inp['user_id'],input_data={'request':inp['request'],'user_id':inp['user_id']},message='현재 별도 MemoryService 조회',console=True);normalized=log.call('memory.normalize',normalize_memory_result,raw,input_data=raw,message='기억 반환 계약 정규화')
        returned=[id_to_label.get(x['memory_id'],x['memory_id']) for x in normalized['retrieved']]
        required=exp.get('required_memory_ids',[]); useful=exp.get('expected_useful_memory_ids',[]);optional=exp.get('allowed_optional_memory_ids',[])
        sm=set_metrics(returned,required,[*useful,*optional]);um=set_metrics(returned,useful,[*required,*optional])
        metrics.update(memory_recall=sm['recall'],memory_precision=sm['precision'],useful_context_recall=um['recall'] if useful else None,irrelevant_context_rate=1-sm['precision'] if returned else 0.0)
        checks.extend([check('memory_required','memory',not sm['missing'],expected=required,actual=returned,score=sm['recall']),check('memory_relevance','memory',not sm['unexpected'],expected=[*required,*useful,*optional],actual=returned,score=sm['precision']),check('memory_excluded','memory',not bool(set(returned)&set(exp.get('excluded_memory_ids',[]))),expected=exp.get('excluded_memory_ids',[]),actual=returned,critical=True)])
        if useful:checks.append(check('useful_context','memory',not um['missing'],expected=useful,actual=returned,score=um['recall']))
        if 'expected_write_statuses' in exp:checks.append(exact('memory_write_status','memory',[w['status'] for w in writes],exp['expected_write_statuses']))
        if 'expected_retrieval_status' in exp:checks.append(exact('memory_retrieval_status','memory',normalized['retrieval_status'],exp['expected_retrieval_status']))
        return record(case,{'writes':writes,'raw_retrieval':raw,'normalized_retrieval':normalized,'returned_memory_labels':returned},checks,metrics=metrics,observations={**obs,'boundary':'legacy_memory_service_plus_supervisor_normalizer','profile_memory_integration_measured':False})
    if kind=='profile_memory_integration':
        # Target capability is not provided by the pinned production ProfileRequest.
        # Do not implement memory selection inside the evaluator to manufacture a pass.
        from agent.profile.profile_agent import run_profile_agent
        raw=log.call('profile.prepare',run_profile_agent,deepcopy(inp['request']),input_data=inp['request'],message='통합 메모리 계약 확인',console=True)
        actual=raw.get('memories') if isinstance(raw,dict) else None
        if actual is None:
            return {**record(case,raw,[],observations={**obs,'boundary':'Profile Agent public function'}),'status':'not_supported','error_type':'IntegratedProfileMemoryContractNotPresent'}
        return record(case,raw,[check('integrated_memory','memory',expected=exp,note='New Profile memory output contract requires adapter review')],observations=obs)
    if kind=='profile_db_regression':
        raise NotSupported('DB-backed approval and write require dedicated disposable database integration; not simulated')
    from agent.profile.profile_agent import run_profile_agent
    from agent.supervisor.tools.profile_prepare_adapter import normalize_prepare_result
    req=inp['request']; original=deepcopy(req)
    raw=log.call('profile.prepare',run_profile_agent,req,input_data=req,message='프로필 추출/조회/수정 제안 (영구 저장 아님)',console=True)
    # Use actual boundary normalizer: converts current profile agent output to official contract.
    if inp.get('normalize',False):
        args={k:deepcopy(v) for k,v in original.items() if k!='current_profile'}
        out=log.call('profile.normalize',normalize_prepare_result,raw,current_profile=original.get('current_profile',{}),args=args,input_data={'raw':raw,'current_profile':original.get('current_profile',{}),'args':args},message='실제 Profile 반환 계약 정규화')
    else:out=raw
    checks.append(check('input_preserved','read_preserve',req==original,expected=original,actual=req,critical=True))
    fields={f.get('target_field'):f['amount_krw'] for f in out.get('extracted_info',[]) if f.get('target_field')}
    if 'extracted_fields' in exp:
        expected=exp['extracted_fields']; hits=sum(fields.get(k,MISSING)==v for k,v in expected.items());p=hits/len(fields) if fields else float(not expected);r=hits/len(expected) if expected else 1.0
        metrics['extraction_f1']=2*p*r/(p+r) if p+r else 0.0
        checks.append(check('extracted_fields','extract_update',fields==expected,expected=expected,actual=fields,score=metrics['extraction_f1']))
    if 'changes' in exp:
        changes={f"{c['domain']}_profile.{c['field']}":c['value'] for c in out.get('changes',[])}
        checks.append(exact('change_proposal','extract_update',changes,exp['changes'],critical=not exp['changes']))
    if 'temporary_fields' in exp:checks.append(exact('temporary_profile','extract_update',_flat(out.get('profile',{})),exp['temporary_fields']))
    if 'missing_fields' in exp:
        wanted=set(exp['missing_fields']);actual=set(out.get('missing_info',[]));sm=set_metrics(actual,wanted);metrics['clarification_f1']=sm['f1'];checks.append(check('missing_fields','clarification',actual==wanted,expected=sorted(wanted),actual=sorted(actual),score=sm['f1']))
    if 'field_status' in exp:
        actual=out.get('field_status',{});checks.append(exact('field_status','read_preserve',actual,exp['field_status']))
    if 'ambiguity_types' in exp:checks.append(exact('ambiguity_types','extract_update',sorted(x['type'] for x in out.get('ambiguities',[])),sorted(exp['ambiguity_types'])))
    if 'read_fields' in exp:
        # Real read boundary is tested using a deterministic service fixture, not pretending to test SQL.
        from agent.supervisor.tools.profile_read_adapter import build_profile_reader
        class FixtureDB:
            def get_profile_fields(self,paths):
                data={};source=original.get('current_profile',{})
                for path in paths:
                    d,f=path.split('.',1)
                    if d in source and f in source[d]:data.setdefault(d,{})[f]=deepcopy(source[d][f])
                return data
        result=log.call('profile.read',build_profile_reader(FixtureDB()),inp['read_paths'],input_data={'fields':inp['read_paths']},message='합성 저장소 조회 계약 (SQL 미검증)',console=True);flat=_flat(result.get('profile',result));checks.append(exact('read_fields','read_preserve',flat,exp['read_fields']));metrics['read_accuracy']=float(flat==exp['read_fields']);out={'prepare_result':out,'read_result':result}
    return record(case,out,checks,metrics=metrics,observations={**obs,'boundary':'profile_prepare_and_read_contract','permanent_db_write_measured':False})
