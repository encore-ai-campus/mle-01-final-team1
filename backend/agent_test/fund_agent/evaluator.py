from copy import deepcopy
from ..common.metrics import check, at, MISSING, exact
from ..common.report import record


def run(case,opts):
    from agent.node_agents.fund_agent.testing.evaluator import run_case
    from agent.node_agents.fund_agent.llm.openai_api import OpenAIFundModel
    native=deepcopy(case['input']);native['expected']=deepcopy(case['expected'])
    model=OpenAIFundModel.from_env() if opts.mode=='live' else None
    # Existing evaluator owns expectation checking. Live selection never receives replay_calls/expected.
    result=run_case(native,model,mode='real' if model else 'replay',repeat=1)
    checks=[];metrics={}; errors=[]; val_ok=[]; tool_ok=[]
    for c in result['checks']:
        name=c['name']; detail=c.get('detail'); group='calculation' if name.startswith('value:') or name=='asset_accounting' else 'tools' if name in {'required_tools','allowed_tools','missing_fields','expected_status','one_selection_call'} else 'output'
        critical=name.startswith('value:') or name in {'metric_source_values','asset_accounting','identity'}
        checks.append(check(name,group,c['passed'],actual=detail,critical=critical))
        if name.startswith('value:'):
            val_ok.append(c['passed'])
            if name.rsplit(':',1)[-1].endswith('_krw') and isinstance(detail,dict) and type(detail.get('expected')) in (int,float) and isinstance(detail.get('actual'),list) and len(detail['actual'])==1 and type(detail['actual'][0]) in (int,float):errors.append(abs(detail['actual'][0]-detail['expected']))
        if name in {'required_tools','allowed_tools'}:tool_ok.append(c['passed'])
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
