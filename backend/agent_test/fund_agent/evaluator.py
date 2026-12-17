from collections import Counter
from copy import deepcopy
from ..common.metrics import check, at
from ..common.report import record
from ..common.trace import current_trace


def derived_value_checks(calculations, rules):
    """Score sums/differences from uniquely identified observed tool results."""
    checks=[]
    for rule in rules:
        terms=[]
        for term in rule['terms']:
            candidates=[row for row in calculations
                        if row.get('status')=='completed' and row.get('tool')==term['tool']
                        and (row.get('data') or {}).get('principal_krw')==term['principal_krw']]
            value=at(candidates[0].get('data'),term['path']) if len(candidates)==1 else None
            if type(value) is not int or term.get('sign',1) not in (-1,1):
                terms=[]
                break
            terms.append(term.get('sign',1)*value)
        actual=sum(terms) if terms else None
        checks.append(check('value:derived:'+rule['name'],'calculation',
                            actual is not None and actual==rule['equals'],
                            expected=rule['equals'],
                            actual={'expected':rule['equals'],'actual':[actual] if actual is not None else []},
                            critical=True))
    return checks


def tool_call_count_check(calculations, reference_calls):
    """Fail when a reference tool is called more often than the reference plan allows.

    Value checks accept a match from any call, so extra calls of the same tool (e.g. trying
    compound, then simple) could pass while the user is shown a different number. Tools outside
    the reference plan are left to allowed_tools (a deduction, not a critical failure), and fewer
    calls are left to the required_tools/value checks.
    """
    allowed=Counter(c.get('name') for c in reference_calls)
    actual=Counter(row.get('tool') for row in calculations if row.get('tool') in allowed)
    over={tool:{'allowed':allowed[tool],'actual':n} for tool,n in actual.items() if n>allowed[tool]}
    detail={tool:{'allowed':allowed[tool],'actual':actual.get(tool,0)} for tool in sorted(allowed)}
    return check('tool_call_count','tools',not over,expected=dict(allowed),actual=detail,critical=True)


def run(case,opts):
    from agent.node_agents.fund_agent.testing.evaluator import run_case
    from agent.node_agents.fund_agent.llm.openai_api import OpenAIFundModel
    log=current_trace()
    native=deepcopy(case['input']);native['expected']=deepcopy(case['expected'])
    model=OpenAIFundModel.from_env() if opts.mode=='live' else None
    # Existing evaluator owns expectation checking. Live selection never receives replay_calls/expected.
    result=log.call('fund.native_evaluator',run_case,native,model,mode='real' if model else 'replay',repeat=1,
                    input_data={'request':native['request'],'as_of':native['as_of'],'execution_mode':'real' if model else 'replay'},
                    message='기존 Fund 평가기 호출 (선택·계산·채점)',console=True,result_view=lambda r:{'status':r.get('status'),'elapsed_seconds':r.get('elapsed_seconds'),'llm_calls':r.get('llm_calls'),'replay_calls':r.get('replay_calls')})
    log.emit('fund.request','input',data=result.get('request'),message='기존 평가기가 실제 전달한 요청 (run_id 포함)',source='returned_record')
    log.emit('fund.tool_selection','process',data=result.get('selected_calls'),message='실제 선택된 도구 및 인자',source='returned_record')
    data=(result.get('output') or {}).get('data') or {}
    for calculation in data.get('calculations',[]):
        log.emit('fund.calculation','process',data={'calculation':calculation,'evidence':(data.get('calculation_evidence') or {}).get(calculation.get('evidence_ref'))},message=f"{calculation.get('tool','unknown')} / {calculation.get('status','unknown')}",source='returned_record')
    log.emit('fund.output','return',data=result.get('output'),message='실제 계산 및 반환 결과',source='returned_record')

    checks=[];metrics={}; errors=[]; val_ok=[]; tool_ok=[]
    for c in result['checks']:
        name=c['name']; detail=c.get('detail'); group='calculation' if name.startswith('value:') or name=='asset_accounting' else 'tools' if name in {'required_tools','allowed_tools','missing_fields','expected_status','one_selection_call'} else 'output'
        critical=name.startswith('value:') or name in {'metric_source_values','asset_accounting','identity'}
        checks.append(check(name,group,c['passed'],actual=detail,critical=critical))
        if name.startswith('value:'):
            val_ok.append(c['passed'])
            if name.rsplit(':',1)[-1].endswith('_krw') and isinstance(detail,dict) and type(detail.get('expected')) in (int,float) and isinstance(detail.get('actual'),list) and len(detail['actual'])==1 and type(detail['actual'][0]) in (int,float):errors.append(abs(detail['actual'][0]-detail['expected']))
        if name in {'required_tools','allowed_tools'}:tool_ok.append(c['passed'])
    for c in derived_value_checks(data.get('calculations') or [],case['expected'].get('derived_values',[])):
        checks.append(c)
        val_ok.append(c['status']=='pass')
        detail=c['actual']
        if len(detail['actual'])==1:
            errors.append(abs(detail['actual'][0]-detail['expected']))
    if case['input'].get('replay_calls'):
        count_check=tool_call_count_check(data.get('calculations') or [],case['input']['replay_calls'])
        checks.append(count_check);tool_ok.append(count_check['status']=='pass')
    metrics['calculation_accuracy']=sum(val_ok)/len(val_ok) if val_ok else None
    metrics['mae_krw_per_case']=sum(errors)/len(errors) if errors else None
    # Optional explicit parameter checks use actual tool call arguments, never the gold as input.
    parameter_checks=[]
    for rule in case['expected'].get('parameter_checks',[]):
        calls=result.get('selected_calls') or []
        actual=[at(c,rule['path'],None) for c in calls if c.get('name',c.get('tool'))==rule['tool']]
        passed=any(v==rule['equals'] for v in actual)
        parameter_checks.append(check('parameter:'+rule['tool']+':'+rule['path'],'tools',passed,expected=rule['equals'],actual=actual))
    checks.extend(parameter_checks)
    metrics['parameter_accuracy']=sum(c['status']=='pass' for c in parameter_checks)/len(parameter_checks) if parameter_checks else None
    metrics['tool_selection_accuracy']=float(all(tool_ok)) if tool_ok else None
    obs={k:result.get(k) for k in ('selected_calls','llm_calls','replay_calls','usage','input_sizes')};obs['total_tokens']=(result.get('usage') or {}).get('total_tokens');obs['model']=getattr(model,'model','replay')
    rec=record(case,result['output'],checks,metrics=metrics,observations=obs)
    if result.get('status')=='error':rec['status']='execution_error';rec['error_type']='FundModelOrSelectionError'
    return rec
