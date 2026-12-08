"""Additive, review-grounded presentation. No new arithmetic or qualification claims."""
from __future__ import annotations
from copy import deepcopy
import re
from agent.node_agents.final_advice_agent.tools.source_text import safe_source_text
from agent.node_agents.search.catalog_conditions import catalog_presentation


def obj(x): return x if isinstance(x,dict) else {}
def rows(x): return x if isinstance(x,list) else []

def _normalized(s):
    return re.sub(r'[\s.。]+','',s).casefold() if isinstance(s,str) else ''

# Exact whole-field expressions only. N/A, '-' and '미기재' are NOT explicit negatives.
_NO_RESTRICTION={'제한없음','가입제한없음','가입대상제한없음','가입대상제한없다','누구나','누구나가입가능','가입제한없습니다','제한없습니다'}
_NO_PREFERENCE={'없음','우대조건없음','우대금리없음','우대사항없음','별도우대조건없음','해당없음'}
_UNKNOWN={'','-','–','—','미기재','미공시','미확인','정보없음','알수없음','n/a','na','null'}


def condition_breakdown(candidate,source_texts):
    canonical = catalog_presentation(candidate)
    if canonical is not None:
        return canonical
    # Legacy/custom searchers without a canonical successful detail read.
    attrs=obj(candidate.get('key_attributes')); eligibility=obj(candidate.get('eligibility'))
    allowed=set(rows(candidate.get('evidence_refs'))); result=[]
    by_field={}
    for t in source_texts:
        if isinstance(t,dict) and t.get('evidence_ref') in allowed and not t.get('may_be_truncated') and t.get('value')==attrs.get(t.get('field')):
            by_field.setdefault(t['field'],[]).append(t)
    # These references come from the live retriever's exact field/text mapping.
    for m in rows(attrs.get('condition_source_refs')):
        if not isinstance(m,dict) or m.get('evidence_ref') not in allowed:continue
        f=m.get('field'); raw=attrs.get(f)
        if f not in ('eligible_member','special_condition','income_condition_note') or not isinstance(raw,str) or not raw.strip() or len(raw)>=2400:continue
        entry={'field':f,'value':raw,'evidence_ref':m['evidence_ref']}
        if not any(x['evidence_ref']==entry['evidence_ref'] and x['value']==entry['value'] for x in by_field.get(f,[])):
            by_field.setdefault(f,[]).append(entry)
    for field,scope,label,neg in [('eligible_member','eligibility','가입 대상',_NO_RESTRICTION),('special_condition','preferential_rate','우대 및 특별 조건',_NO_PREFERENCE),('income_condition_note','eligibility','소득 조건',set())]:
        if field=='income_condition_note' and not candidate.get('policy_id'): continue
        if field!='income_condition_note' and not candidate.get('product_id'): continue
        raw=attrs.get(field); norm=_normalized(raw); sources=by_field.get(field,[])
        status='not_disclosed' if norm in _UNKNOWN else 'needs_check'
        if len(sources)==1 and norm in neg: status='no_restriction' if scope=='eligibility' else 'no_preferential_condition'
        elif not sources and norm not in _UNKNOWN: status='source_unresolved'
        elif len(sources)>1: status='ambiguous'
        # An explicit contradictory restriction code is not silently discarded.
        if field=='eligible_member' and status=='no_restriction' and attrs.get('join_restriction_code') not in (None,'','1',1): status='ambiguous'
        record={'field':field,'scope':scope,'label':label,'status':status}
        if len(sources)==1: record.update(source_text=sources[0]['value'],evidence_ref=sources[0]['evidence_ref'])
        result.append(record)
    for check in rows(eligibility.get('checks')):
        if not isinstance(check,dict) or check.get('evidence_ref') not in allowed: continue
        status={'matched':'satisfied','not_matched':'not_satisfied','unknown':'needs_check'}.get(check.get('status'),'needs_check')
        result.append({'field':check.get('field'),'scope':'eligibility','label':check.get('label'),'status':status,'evidence_ref':check['evidence_ref']})
    for check in rows(eligibility.get('text_review_checks')):
        if isinstance(check,dict) and check.get('evidence_ref') in allowed:
            result.append({'scope':'eligibility','label':check.get('condition'),'status':'needs_check','evidence_ref':check['evidence_ref']})
    availability=candidate.get('availability','unknown')
    return {'eligibility_status':eligibility.get('status','needs_check'), 'availability_status':availability,
            'conditions':result,'actual_rate_status':'not_confirmed' if candidate.get('product_id') else 'not_applicable',
            'complete':False if eligibility.get('status')!='eligible' else not any(r['status'] in ('ambiguous','not_disclosed','needs_check','source_unresolved','not_satisfied') for r in result),
            'note':'개별 원문과 확인된 항목의 판정입니다. 전체 가입 자격, 실제 적용금리 및 심사 결과를 보장하지 않습니다.'}


def assessments(resolved):
    text_by_key={}
    for item in resolved.items.values():
        if item['kind']=='T': text_by_key.setdefault(obj(item.get('internal')).get('candidate_key'),[]).append(item['payload'])
    out={}
    for key,item in resolved.items.items():
        if item['kind']!='C': continue
        p=item['payload']; c=obj(obj(item.get('internal')).get('candidate'))
        out['/'.join(str(p.get(k,'')) for k in ('source_task_id','source_run_id','candidate_id'))]=condition_breakdown(c,text_by_key.get(key,[]))
    return out



def _fact_coverage(task,data,items):
    """Only exact requested fact references count, not recommendation metrics/text.

    Check against both raw result and surviving verified F references. A discovery
    query without explicit IDs is covered only by a complete entity's requested fields.
    """
    from agent.contracts.retrieval import fact_matches_target
    spec=obj(task.get('search_spec')); targets=rows(spec.get('targets'))
    required={x for x in rows(spec.get('fact_fields')) if isinstance(x,str)}
    visible={(i['payload'].get('fact_id'),i['payload'].get('field'),
              obj(i['payload'].get('entity_ref')).get('kind'),obj(i['payload'].get('entity_ref')).get('id'))
             for i in items if i.get('kind')=='F' and isinstance(i.get('payload'),dict)}
    facts=[]
    for f in rows(data.get('facts')):
        if not isinstance(f,dict):continue
        entity=obj(f.get('entity_ref'))
        key=(f.get('fact_id'),f.get('field'),entity.get('kind'),entity.get('id'))
        if (f.get('status') in ('verified','user_reported') and f.get('value') is not None
                and f.get('fact_id') and entity.get('id') and key in visible):facts.append(f)
    if not required or not facts:return False
    groups=[]
    if targets:
        for t in targets:
            if not isinstance(t,dict):return False
            matching=[f for f in facts if fact_matches_target(t,f)]
            # Ambiguous matches must not be pooled into a fictitious complete entity.
            all_matching=[f for f in rows(data.get('facts')) if isinstance(f,dict) and fact_matches_target(t,f)]
            identities={(obj(f.get('entity_ref')).get('kind'),obj(f.get('entity_ref')).get('id')) for f in all_matching}
            if len(identities)!=1:return False
            groups.append(matching)
    else:
        by_entity={}
        for f in facts:
            e=f['entity_ref'];by_entity.setdefault((e['kind'],e['id']),[]).append(f)
        groups=list(by_entity.values())
    return bool(groups) and all(required<={f.get('field') for f in g} for g in groups)

def build_coverage(state,resolved):
    """Structural coverage only; it does not prove semantic satisfaction of a question."""
    plan=obj(state.get('execution_plan')); items=list(resolved.items.values()); results=[]; group={}
    excluded=getattr(resolved,'excluded',None) or {}
    for t in rows(plan.get('tasks')):
        if not isinstance(t,dict):continue
        tid=t.get('task_id'); out=resolved.accepted.get(tid); data=obj(obj(out).get('data'))
        used=[i for i in items if obj(i.get('payload')).get('source_task_id')==tid]
        reasons=[]; outcome=None; marker=obj(data.get('partial_calculation'))
        if tid in excluded: reasons.append('CANDIDATE_DISCLOSURE_GAP')
        elif not out: reasons.append(resolved.blocked.get(tid,'TASK_UNVERIFIED'))
        elif t.get('agent') in ('policy','product'):
            outcome=obj(data.get('search_meta')).get('outcome','unknown')
            if outcome in ('no_match','unsupported_scope','unknown'): reasons.append('NO_VERIFIED_SEARCH_COVERAGE')
            elif outcome=='partial': reasons.append('SEARCH_PARTIAL')
            mode=obj(t.get('search_spec')).get('mode') or data.get('mode')
            if mode!=data.get('mode'):reasons.append('SEARCH_MODE_MISMATCH')
            if mode in ('recommendations','mixed') and not any(i['kind']=='C' for i in used): reasons.append('NO_VERIFIED_CANDIDATE')
            if mode in ('facts','mixed') and not _fact_coverage(t,data,used):reasons.append('REQUESTED_FACT_INCOMPLETE')
        elif not any(i['kind'] in ('M','S','G','A','R') for i in used): reasons.append('NO_VERIFIED_CALCULATION')
        if marker: reasons.append('FUND_PARTIAL_CALCULATION')
        reasons.extend(o.get('code','OMISSION') for o in resolved.omissions if o.get('task_id')==tid)
        row={'task_id':tid,'run_id':t.get('run_id'),'scenario_id':t.get('scenario_id'),'agent':t.get('agent'),
             'status':'excluded' if tid in excluded else 'partial' if out and reasons else 'covered' if out else 'unavailable','reason_codes':list(dict.fromkeys(reasons)),
             'reference_count':len(used)}
        if outcome: row['search_outcome']=outcome
        if marker: row['partial_calculation']=deepcopy(marker)
        if isinstance(t.get('candidate_scope'),dict): row['candidate_scope']=deepcopy(t['candidate_scope'])
        results.append(row); group.setdefault(t.get('scenario_id'),[]).append(row)
    scenario_rows=[]
    for s in resolved.scenarios:
        own=[x for x in group.get(s['id'],[]) if x['status']!='excluded']
        status='covered' if own and all(x['status']=='covered' for x in own) else 'partial' if any(x['status']!='unavailable' for x in own) else 'unavailable'
        scenario_rows.append({'scenario_id':s['id'],'label':s['label'],'status':status,'task_ids':[x['task_id'] for x in own]})
    goals=[]
    registry=obj(obj(state.get('consultation_context')).get('scoped_registry'))
    # The Phase 1 registry is request-local; only exact goal references count.
    if obj(state.get('intent')).get('analysis_mode')=='roadmap':
        for g in rows(registry.get('goals')):
            if not isinstance(g,dict) or not isinstance(g.get('goal_ref'),str):continue
            ref=g['goal_ref']; matched=[i for i in items if i['kind'] in ('G','R','M') and i['payload'].get('goal_ref')==ref]
            goals.append({'goal_ref':ref,'status':'covered' if matched else 'unavailable',
                          'source_task_ids':list(dict.fromkeys(i['payload']['source_task_id'] for i in matched))})
    status='not_applicable' if resolved.general else 'partial' if not results or any(t['status'] not in ('covered','excluded') for t in results) or any(s['status']!='covered' for s in scenario_rows) or any(g['status']!='covered' for g in goals) else 'covered'
    return {'schema_version':'coverage.v1','status':status,'basis':'reviewed_task_and_reference_coverage_not_semantic_guarantee',
            'tasks':results,'scenarios':scenario_rows,'goals':goals,'verified_task_count':len(resolved.accepted),
            'unresolved_task_count':sum(t['status'] not in ('covered','excluded') for t in results)}


_PRODUCT_FACT_DETAILS = {
    'eligible_member', 'join_method', 'special_condition', 'min_subscription_amount_krw',
    'additional_note', 'early_termination_terms', 'early_repayment_terms', 'repayment_method',
}


def product_fact_cards(resolved, sections):
    """Present catalog facts cited in the verified answer, grouped by lookup and product."""
    refs = [ref for section in sections for ref in rows(section.get('fact_refs'))]
    cards = {}
    for item in resolved.items.values():
        if item['kind'] != 'F':
            continue
        payload = item['payload']
        entity = obj(payload.get('entity_ref'))
        if (entity.get('kind') != 'product_id' or payload.get('source_kind') != 'catalog'
                or payload.get('status') != 'verified' or payload not in refs):
            continue
        context = item['context']
        key = (payload['source_task_id'], entity['id'])
        card = cards.setdefault(key, {
            'product_id': entity['id'], 'source_task_id': key[0], 'scenario_id': payload.get('scenario_id'),
            'name': '', 'institution_name': '', 'rate_options': [], 'details': [],
        })
        for field, source_key in (('name', 'target_name'), ('institution_name', 'institution_name')):
            name = context.get(source_key)
            if not card[field] and safe_source_text(name):
                card[field] = name
        option = item['internal'].get('rate_option')
        if option:
            card['rate_options'].append({
                'rate_option_id': payload['rate_option_id'],
                **{k: v for k, v in option.items() if k not in ('target_name', 'institution_name')},
            })
        elif payload['field'] in _PRODUCT_FACT_DETAILS:
            value = item['internal'].get('value')
            if safe_source_text(value) or (payload['field'] == 'min_subscription_amount_krw' and type(value) is int):
                card['details'].append({'field': payload['field'], 'value': value})
    visible = [card for card in cards.values() if card['name'] and (card['rate_options'] or card['details'])]
    for card in visible:
        card['rate_options'].sort(key=lambda option: (-int(option['disclosure_month']), option.get('term_months', 0)))
    return visible


def enrich_response(state,resolved,response):
    coverage=build_coverage(state,resolved); response['objective_coverage']=coverage
    dashboard=response.get('dashboard'); mapping=assessments(resolved)
    if not isinstance(dashboard,dict): return response
    dashboard['objective_coverage']=deepcopy(coverage)
    for card in [*rows(response.get('candidate_cards')),*rows(dashboard.get('candidate_catalog'))]:
        ref=obj(card.get('ref')); key='/'.join(str(ref.get(k,'')) for k in ('source_task_id','source_run_id','candidate_id'))
        if key in mapping: card['condition_assessment']=deepcopy(mapping[key])
        # Exact candidate+source+scenario binding; no same-name merge.
        linked=[c['calculation_id'] for c in rows(dashboard.get('calculations')) if isinstance(c,dict) and key in rows(c.get('candidate_refs')) and c.get('scenario_id')==card.get('scenario_id') and isinstance(c.get('calculation_id'),str)]
        card['dashboard_calculation_ids']=list(dict.fromkeys(linked))
    # Provide independent, verified groups even if the original comparison is blocked.
    # No new arithmetic, differences or ranking; consumers must respect basis/unit/date.
    groups=[]
    for c in rows(dashboard.get('calculations')):
        if not isinstance(c,dict) or not isinstance(c.get('calculation_id'),str):continue
        cid=c['calculation_id']
        metrics=[m for m in rows(dashboard.get('metrics')) if isinstance(m,dict) and m.get('dashboard_calculation_id')==cid]
        if not metrics:continue
        groups.append({'calculation_id':cid,'source_task_id':c.get('source_task_id'),'source_run_id':c.get('source_run_id'),
                       'scenario_id':c.get('scenario_id'),'candidate_refs':deepcopy(rows(c.get('candidate_refs'))),
                       'metric_ids':[m['metric_id'] for m in metrics if isinstance(m.get('metric_id'),str)]})
    dashboard['verified_comparison_view']={'status':'side_by_side_only' if groups else 'unavailable','coverage_status':coverage['status'],
        'groups':groups,'candidate_metric_rows':candidate_metric_rows(dashboard),'winner':None,'note':'검증된 독립 계산을 표시합니다. 평가 기간·세금·납입 조건이 다른 수치를 직접 비교하지 않습니다.'}
    if coverage['status']=='partial':
        note='요청의 일부 작업 또는 조건을 확인하지 못했습니다. 아래 내용은 검증된 범위의 결과이며 전체 추천이나 비교가 완료된 것은 아닙니다.'
        if getattr(resolved, 'info_template', None):
            note='일부 항목은 조회 자료에서 확인되지 않아 확인된 내용만 안내했습니다.'
        warnings=response.setdefault('warnings',[])
        if note not in warnings: warnings.append(note)
        if note not in response['answer']: response['answer']+='\n\n'+note
    return response


def attach_condition_source_refs(response):
    """Carry field-specific evidence from the original hit review_text into its
    surviving public attributes. No new query, no change to eligibility/filtering.
    The existing search engine validates every nested evidence_ref.
    """
    if not isinstance(response,dict):return response
    for hit in rows(response.get('hits')):
        if not isinstance(hit,dict):continue
        attrs=obj(hit.get('key_attributes')); refs=set(rows(hit.get('evidence_refs'))); mappings=[]
        for field in ('eligible_member','special_condition','income_condition_note'):
            raw=attrs.get(field)
            if not isinstance(raw,str) or not raw.strip() or len(raw)>=2400:continue
            matches={r['evidence_ref'] for r in rows(hit.get('review_text')) if isinstance(r,dict) and r.get('field')==field and r.get('text')==raw and r.get('evidence_ref') in refs}
            if len(matches)==1:mappings.append({'field':field,'evidence_ref':next(iter(matches))})
        if mappings:attrs['condition_source_refs']=mappings
    return response


def candidate_metric_rows(dashboard):
    """Only like-for-like independently calculated maturity metrics. No differences/winner.
    One cell per exact candidate in the same scenario, tool, period, contribution and tax basis.
    """
    import json
    groups={}
    for c in rows(dashboard.get('calculations')):
        if not isinstance(c,dict) or c.get('tool') not in ('calculate_deposit_maturity','calculate_savings_maturity'):continue
        refs=rows(c.get('candidate_refs')); inputs=obj(c.get('inputs'))
        if len(refs)!=1 or c.get('feasible') is False or not c.get('as_of'):continue
        tool=c['tool']; amount='principal_krw' if tool=='calculate_deposit_maturity' else 'monthly_contribution_krw'
        if type(inputs.get(amount)) is not int or type(inputs.get('term_months')) is not int:continue
        timing=inputs.get('contribution_timing')
        if tool=='calculate_savings_maturity' and timing not in ('beginning','end'):continue
        for m in rows(dashboard.get('metrics')):
            if not isinstance(m,dict) or m.get('dashboard_calculation_id')!=c.get('calculation_id') or m.get('name') not in ('gross_maturity_krw','net_maturity_krw','gross_interest_krw','net_interest_krw') or m.get('unit')!='KRW':continue
            basis='net' if m['name'].startswith('net_') else 'gross'
            if m.get('amount_basis')!=basis:continue
            tax=inputs.get('tax_rate_pct') if basis=='net' else None
            if basis=='net' and tax is None:continue
            sig=json.dumps([c.get('scenario_id'),tool,m['name'],c['as_of'],m.get('value_kind'),basis,inputs[amount],inputs['term_months'],timing,tax],sort_keys=True,default=str)
            group=groups.setdefault(sig,{'scenario_id':c.get('scenario_id'),'tool':tool,'name':m['name'],'amount_basis':basis,'as_of':c['as_of'],
                'term_months':inputs['term_months'],'contribution_basis':{amount:inputs[amount],'contribution_timing':timing,'tax_rate_pct':tax},'cells':[]})
            group['cells'].append({'candidate_ref':refs[0],'calculation_id':c['calculation_id'],'metric_id':m.get('metric_id')})
    result=[]
    for g in groups.values():
        cells=g['cells']; refs=[x['candidate_ref'] for x in cells]
        if len(cells)>=2 and len(set(refs))==len(refs):result.append(g)
    return result
