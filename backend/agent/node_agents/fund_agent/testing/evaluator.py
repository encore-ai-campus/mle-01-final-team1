"""Fund의 실제 LLM 선택/오프라인 재현을 동일 연산 실행기로 검증한다.
기대값은 모델에 전달하지 않는다. 수정 질문은 정답률에 포함하지 않는다.
"""
from __future__ import annotations

import csv
import json
import time
from copy import deepcopy
from datetime import date
from pathlib import Path
from statistics import mean
from types import SimpleNamespace
from uuid import uuid4

from ..runtime.agent import run_fund_agent
from ..runtime.result_view import RESULT_SCHEMA_VERSION, resolve_series
from ..tools import discover_tools

HERE=Path(__file__).parent
CASES_PATH=HERE/'eval_cases.json'
QUESTIONS_PATH=HERE/'eval_questions.json'
EVAL_VERSION='fund_v4_3_package'
IDENTITY=('task_id','run_id','plan_revision','scenario_id')


def load_cases(path=CASES_PATH):
    raw=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(raw,list) or not raw:raise ValueError('평가 케이스 배열 필요')
    seen=set(); specs=discover_tools()
    for c in raw:
        if not isinstance(c,dict) or not isinstance(c.get('id'),str) or c['id'] in seen:raise ValueError('케이스 ID 중복/형식 오류')
        seen.add(c['id']); r=c.get('request')
        if not isinstance(r,dict) or any(k not in r for k in (*IDENTITY,'objective','user_query','profile_view')):raise ValueError(f'{c["id"]}: AgentInput 필수 필드 누락')
        if not isinstance(r['objective'],str) or not isinstance(r['user_query'],str) or not r['objective'].strip() or not r['user_query'].strip() or not isinstance(r['profile_view'],dict):raise ValueError('작업 지시/질문/프로필 형식 오류')
        if type(r['plan_revision']) is not int or not isinstance(r['task_id'],str) or not isinstance(r['run_id'],str):raise ValueError('실행 식별자 오류')
        date.fromisoformat(c['as_of'])
        expected=c.get('expected')
        if not isinstance(expected,dict) or expected.get('status') not in ('completed','needs_input','failed'):raise ValueError('기대 상태 필요')
        for rule in expected.get('values',[]):
            if rule.get('tool') not in specs or not isinstance(rule.get('path'),str) or 'equals' not in rule:raise ValueError('기준값 규칙 오류')
        if not isinstance(c.get('replay_calls'),list) or not c['replay_calls']:raise ValueError('재현 호출 필요')
        for call in c['replay_calls']:
            if call.get('name') not in (*specs,'request_missing_inputs') or not isinstance(call.get('arguments'),dict):raise ValueError('재현 호출 형식 오류')
    return raw


def load_questions(path=QUESTIONS_PATH,cases_path=CASES_PATH):
    references={c['id']:c for c in load_cases(cases_path)}
    questions=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(questions,list) or not questions:raise ValueError('질문 배열 필요')
    cases=[];seen=set()
    for row in questions:
        if not isinstance(row,dict) or set(row)-{'id','question','objective','fixture_id'}:raise ValueError('질문 항목은 id/question/objective/fixture_id만 허용')
        cid=row.get('id');question=row.get('question');objective=row.get('objective')
        if not isinstance(cid,str) or not cid.strip() or cid in seen or not isinstance(question,str) or not question.strip():raise ValueError('질문/ID 형식 오류')
        seen.add(cid); fixture=references.get(row.get('fixture_id',cid))
        if fixture is None:raise ValueError(f'{cid}: 기존 fixture_id를 지정하세요. 새 프로필/후보는 --cases-file 사용.')
        c=deepcopy(fixture);r=c['request'];c['id']=cid
        if objective is None:objective=r['objective'] if question==r['user_query'] else question
        if not isinstance(objective,str) or not objective.strip():raise ValueError('objective 형식 오류')
        unchanged=(question==r['user_query'] and objective==r['objective'])
        r.update(user_query=question,objective=objective)
        if not unchanged:
            c.pop('expected',None);c.pop('replay_calls',None)
        cases.append(c)
    return cases


class ReplayModel:
    """기준 호출을 실제 run_fund_agent의 bind_tools/invoke 인터페이스로 재생한다."""
    model='offline_replay'
    def __init__(self,calls):
        self.calls=0;self.usage=[];self.input_sizes=[];self.last_error=None
        self.last_calls=[{'name':c['name'],'args':{k:deepcopy(v) for k,v in c.items() if k!='name'}} for c in calls]
    def bind_tools(self,tools,tool_choice='required'):
        names={t['function']['name'] for t in tools}
        if any(c['name'] not in names for c in self.last_calls):raise ValueError('미등록 재현 도구')
        return self
    def invoke(self,messages,config=None):
        self.calls+=1
        return SimpleNamespace(tool_calls=deepcopy(self.last_calls),invalid_tool_calls=[])


def get_value(obj,path):
    for key in path.split('.'):
        if isinstance(obj,dict):obj=obj[key]
        elif isinstance(obj,list):obj=obj[int(key)]
        else:raise KeyError(path)
    return obj


def _check(checks,name,passed,detail=None):
    checks.append({'name':name,'passed':bool(passed),**({'detail':detail} if detail is not None else {})})


def evaluate(request,output,expected=None):
    checks=[]; data=output.get('data',{}); records=data.get('calculations',[])
    completed=[r for r in records if r.get('status')=='completed']
    _check(checks,'identity',all(output.get(k)==request[k] for k in IDENTITY))
    _check(checks,'status_contract',output.get('status') in ('completed','needs_input','failed'))
    _check(checks,'schema_version',data.get('result_schema_version')==RESULT_SCHEMA_VERSION)
    _check(checks,'json_serializable',_json_ok(output))
    _check(checks,'completed_has_result',output.get('status')!='completed' or bool(completed))
    _check(checks,'blocked_not_completed',output.get('status')!='completed' or (all(r['status']=='completed' for r in records) and not data.get('missing_requirements')))
    evidence=data.get('calculation_evidence',{}); aliases={r['alias']:r for r in completed}
    _check(checks,'unique_calculation_aliases',len({r['alias'] for r in records})==len(records))
    metrics=data.get('metrics',[])
    _check(checks,'metric_identity',len({m.get('metric_id') for m in metrics})==len(metrics) and all(
        all(m.get(k)==request[k] for k in IDENTITY) and m.get('evidence_ref') in evidence and m.get('evidence_ref') in output.get('evidence_refs',[]) and m.get('calculation_alias') in aliases
        for m in metrics))
    _check(checks,'metric_source_values',all(_metric_matches(m,aliases) for m in metrics))
    series_ok=True
    for s in data.get('series',[]):
        try:
            rows=resolve_series(output,s['series_id']); months=[row[s['time_key']] for row in rows]
            series_ok &= bool(rows) and months==sorted(set(months)) and all(c['key'] in row for c in s['columns'] for row in rows)
        except (KeyError,TypeError,ValueError,IndexError):series_ok=False
    _check(checks,'series_reference',series_ok)
    _check(checks,'result_references',all(_view_matches(v,aliases,evidence,request) for v in data.get('goal_results',[])+data.get('asset_snapshots',[])))
    _check(checks,'asset_accounting',all(_accounting(r) for r in completed if r['tool']=='project_future_assets'))
    if expected is None:
        _check(checks,'no_execution_failure',output.get('status')!='failed')
        return checks
    _check(checks,'expected_status',output.get('status')==expected['status'],{'expected':expected['status'],'actual':output.get('status')})
    called={r['tool'] for r in records};done={r['tool'] for r in completed}
    _check(checks,'required_tools',set(expected.get('required_tools',[]))<=done,{'expected':expected.get('required_tools',[]),'actual':sorted(done)})
    if 'allowed_tools' in expected:_check(checks,'allowed_tools',called<=set(expected['allowed_tools']),sorted(called))
    if 'needed_fields' in expected:_check(checks,'missing_fields',set(expected['needed_fields'])<=set(output.get('needed_fields',[])),output.get('needed_fields',[]))
    for rule in expected.get('values',[]):
        candidates=[r for r in completed if r['tool']==rule['tool'] and (not rule.get('candidate_ref') or any(p.get('candidate_ref')==rule['candidate_ref'] for p in r.get('provenance',[])))]
        actual=[]
        for r in candidates:
            try:actual.append(get_value(r['data'],rule['path']))
            except (KeyError,TypeError,IndexError,ValueError):pass
        # 같은 도구의 다른 후보 수치가 같아도 candidate_ref를 만족해야 한다.
        passed=any(type(x) is type(rule['equals']) and x==rule['equals'] for x in actual)
        _check(checks,f"value:{rule['tool']}:{rule.get('candidate_ref','')}:{rule['path']}",passed,{'expected':rule['equals'],'actual':actual})
    for rule in expected.get('series',[]):
        _check(checks,'series:'+rule['kind'],any(s['kind']==rule['kind'] and s['point_count']==rule['count'] for s in data.get('series',[])))
    return checks


def _metric_matches(m,aliases):
    try:
        v=aliases[m['calculation_alias']]['data'][m['name']]
        if isinstance(v,str) and m['unit']=='%':return float(v)==m['value']
        return v==m['value'] and type(v) is type(m['value'])
    except (KeyError,ValueError,TypeError):return False


def _view_matches(v,aliases,evidence,request):
    try:
        r=aliases[v['source']['calculation_alias']]
        return all(v[k]==request[k] for k in IDENTITY) and v['evidence_ref']==r['evidence_ref'] and v['evidence_ref'] in evidence
    except (KeyError,TypeError):return False


def _accounting(r):
    try:
        d=r['data'];rows=d['schedule'];last=rows[-1]
        net=d['opening_net_worth_krw']
        for row in rows:
            net+=row['income_krw']+row['cash_support_krw']+row['expense_offset_krw']+row['product_interest_krw']-row['living_expenses_krw']-row['loan_interest_krw']-row['fees_and_one_time_expenses_krw']
            if net!=row['net_worth_krw'] or row['projected_total_assets_krw']!=row['cash_krw']+row['other_assets_krw']+row['unmatured_principal_krw'] or row['net_worth_krw']!=row['projected_total_assets_krw']-row['total_debt_krw']:return False
        return (last['net_worth_krw']==d['projected_net_worth_krw'] and last['projected_total_assets_krw']==d['projected_total_assets_krw'] and
                sum(row['cash_support_krw'] for row in rows)==d['total_cash_support_krw'] and sum(row['product_interest_krw'] for row in rows)==d['total_product_interest_krw'])
    except (KeyError,TypeError,IndexError):return False


def _json_ok(v):
    try:json.dumps(v,ensure_ascii=False,allow_nan=False);return True
    except (TypeError,ValueError):return False


def run_case(case,model=None,*,mode='replay',repeat=1):
    request=deepcopy(case['request']); request['run_id']='eval_'+uuid4().hex[:16]
    original=deepcopy(request)
    if mode=='replay':model=ReplayModel(case['replay_calls'])
    before_calls=model.calls;before_usage=len(model.usage);before_sizes=len(model.input_sizes)
    started=time.perf_counter();output=run_fund_agent(request,model=model,as_of=date.fromisoformat(case['as_of']))
    checks=evaluate(original,output,case.get('expected'))
    _check(checks,'input_unchanged',original==request)
    _check(checks,'one_selection_call',model.calls-before_calls==1)
    error=getattr(model,'last_error',None)
    _check(checks,'api_or_selection_error',error is None,error)
    usage=model.usage[before_usage:]; totals={k:sum(u[k] for u in usage if k in u) if any(k in u for u in usage) else None for k in ('input_tokens','output_tokens','total_tokens','cached_input_tokens','reasoning_tokens')}
    return {'case_id':case['id'],'repeat':repeat,'criteria_mode':'reference' if 'expected' in case else 'general',
            'mode':mode,'status':'error' if error else 'executed','passed':all(c['passed'] for c in checks),
            'request':original,'output':output,'checks':checks,'selected_calls':deepcopy(model.last_calls),
            'llm_calls':model.calls-before_calls if mode=='real' else 0,'replay_calls':model.calls-before_calls if mode=='replay' else 0,
            'usage':totals,'input_sizes':model.input_sizes[before_sizes:],'elapsed_seconds':round(time.perf_counter()-started,3),
            'error':error}


def write_reports(out,records,metadata):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    ref=[r for r in records if r['criteria_mode']=='reference'];general=[r for r in records if r['criteria_mode']=='general']
    summary={'metadata':metadata,'planned':metadata['planned'],'recorded':len(records),'executed':sum(r['status']=='executed' for r in records),'reference_cases':len(ref),
             'reference_passed':sum(r['passed'] for r in ref),'reference_pass_pct':round(100*sum(r['passed'] for r in ref)/len(ref),2) if ref else None,
             'general_cases':len(general),'general_contract_passed':sum(r['passed'] for r in general),'errors':sum(r['status']=='error' for r in records),
             'llm_calls':sum(r['llm_calls'] for r in records),'replay_calls':sum(r['replay_calls'] for r in records),
             'total_tokens':sum(r['usage']['total_tokens'] or 0 for r in records) if any(r['usage']['total_tokens'] is not None for r in records) else None,
             'mean_elapsed_seconds':round(mean(r['elapsed_seconds'] for r in records),3) if records else None}
    for name,value in [('results.json',{'metadata':metadata,'records':records}),('summary.json',summary)]:
        tmp=out/(name+'.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8');tmp.replace(out/name)
    tmp=out/'summary.csv.tmp'
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['case_id','repeat','criteria_mode','mode','passed','agent_status','llm_calls','total_tokens','elapsed_seconds','failed_checks']);w.writeheader()
        for r in records:w.writerow({**{k:r[k] for k in ('case_id','repeat','criteria_mode','mode','passed','llm_calls','elapsed_seconds')},'agent_status':r['output']['status'],'total_tokens':r['usage']['total_tokens'],'failed_checks':';'.join(c['name'] for c in r['checks'] if not c['passed'])})
    tmp.replace(out/'summary.csv');return summary
