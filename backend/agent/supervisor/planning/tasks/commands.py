"""Compile typed template requirements into independent specialist task DAGs.

The preview never claims catalogue hits, eligibility, interest, or executed results.
"""
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

PRODUCT_FIELDS = (
    'product_name', 'institution_name', 'eligible_member', 'join_method',
    'special_condition', 'additional_note', 'min_subscription_amount_krw',
    'rate_options', 'rate_type', 'repayment_method',
)
POLICY_FIELDS = (
    'policy_name', 'benefits', 'eligibility_conditions', 'duplication_rules',
    'clawback_rules', 'amount_krw', 'payment_frequency', 'start_date',
    'end_date', 'application_status', 'application_period',
)

MAX_TASKS=12
MAX_SCENARIOS=3


def value(facts,key,default=None):
    x=facts.get(key) or {};return x.get('value',default)


def target_rows(facts, domain):
    row = (facts.get('resolved_targets') or {}).get('value') or []
    return [deepcopy(t) for t in row if isinstance(t, dict)
            and t.get('kind') in {domain + '_name', domain + '_id'}]


def require_target_reference(b, domain):
    b.extra['execution_blocker'] = 'FOLLOWUP_TARGET_REFERENCE_REQUIRED'
    b.checks.append(f'{domain} 대상의 명시적 이름 또는 인증된 이전 후보 식별자를 확인. 순번·대상을 추측하지 않음.')


def facts_task(b, task_id, domain, targets, objective, *, fields=None):
    if fields is None:
        fields = PRODUCT_FIELDS if domain == 'product' else POLICY_FIELDS
    return b.task(task_id, domain, objective, spec={
        'mode': 'facts', 'planning': 'agent', 'targets': deepcopy(targets),
        'fact_fields': list(fields),
    })


def waves(tasks):
    ids={t['task_id'] for t in tasks};done=set();result=[]
    if len(ids)!=len(tasks):raise ValueError('duplicate task IDs')
    for t in tasks:
        if any(d not in ids for d in t['depends_on']):raise ValueError('unknown dependency')
    while len(done)<len(tasks):
        ready=[t['task_id'] for t in tasks if t['task_id'] not in done and set(t['depends_on'])<=done]
        if not ready:raise ValueError('cyclic DAG')
        result.append(ready);done.update(ready)
    return result


def validate(tasks,scenarios):
    if len(tasks)>MAX_TASKS or len(scenarios)>MAX_SCENARIOS:raise ValueError('plan bounds exceeded')
    ids={t['task_id']:t for t in tasks};sids={s['id'] for s in scenarios}
    if len(sids)!=len(scenarios):raise ValueError('duplicate scenario')
    if scenarios and any(s not in {t['scenario_id'] for t in tasks} for s in sids):raise ValueError('empty scenario')
    horizons={s['assumptions'].get('horizon_months') for s in scenarios}
    if len(horizons)>1:raise ValueError('unequal comparison horizon')
    total={'product':0,'policy':0};expanded=len(tasks)
    for t in tasks:
        sid=t['scenario_id'];agent=t['agent']
        if agent not in ('product','policy','fund') or (sid is not None and sid not in sids):raise ValueError('invalid task scope')
        if scenarios and sid is None:raise ValueError('shared specialized work must be verified by the native contract')
        for dep in t['depends_on']:
            if dep not in ids or ids[dep]['scenario_id']!=sid:raise ValueError('cross-scenario dependency')
        if agent in total:
            spec=t.get('search_spec') or {}
            if agent=='product' and 'semantic_query' in spec:raise ValueError('product semantic_query forbidden')
            if spec.get('mode')!='facts':
                limit=spec.get('requested_limit',3)
                if type(limit) is not int or not 1<=limit<=3:raise ValueError('invalid candidate limit')
                total[agent]+=limit
        parent=t.get('candidate_source_task_id')
        if parent:
            if agent!='fund' or parent not in t['depends_on'] or ids[parent].get('search_spec',{}).get('mode')!='recommendations':raise ValueError('invalid candidate fanout')
            if any(t['task_id'] in other['depends_on'] for other in tasks):raise ValueError('candidate fund must be terminal')
            expanded+=ids[parent]['search_spec'].get('requested_limit',3)-1
    if max(total.values())>6 or expanded>MAX_TASKS:raise ValueError('candidate/work budget exceeded')
    return waves(tasks)


@dataclass(frozen=True)
class NodeCommand:
    """A template's specialist command; only allowed TaskDraft keys are emitted."""
    task_id: str
    agent: str
    objective: str
    depends_on: tuple[str, ...] = ()
    scenario_id: str | None = None
    search_spec: dict[str, Any] | None = None
    candidate_source_task_id: str | None = None

    def draft(self):
        out={'task_id':self.task_id,'agent':self.agent,'objective':self.objective,
             'depends_on':list(self.depends_on),'scenario_id':self.scenario_id}
        if self.search_spec is not None:out['search_spec']=deepcopy(self.search_spec)
        if self.candidate_source_task_id is not None:out['candidate_source_task_id']=self.candidate_source_task_id
        return out

    def bindings(self):
        # Diagnostic manifest only, never an extra TaskDraft key. The existing
        # Dispatcher supplies run_id/revision, scoped profile, and upstream results.
        return {'task_id':self.task_id,'agent':self.agent,'scope':self.scenario_id or 'single',
                'input_from':list(self.depends_on),'candidate_source_task_id':self.candidate_source_task_id,
                'output_to':'collector','execution_contract':'agent_output'}


class Builder:
    def __init__(self):self.tasks=[];self.commands=[];self.scenarios=[];self.checks=[];self.extra={}
    def task(self,tid,agent,obj,deps=(),sid=None,spec=None,source=None):
        command=NodeCommand(tid,agent,obj,tuple(deps),sid,spec,source)
        self.commands.append(command);self.tasks.append(command.draft());return tid
    def product(self,tid,kind,term=None,limit=3,sid=None,objective=None,sort=None,*,deps=(),term_op='eq'):
        spec={'mode':'recommendations','product_types':[kind],'requested_limit':limit,'planning':'agent','review_focus':['가입 대상·한도·판매 상태 검증','공시 기본/최고금리와 실제 약정금리 구분']}
        if type(term) is int and kind!='loan':spec['filters']=[{'field':'term_months','op':term_op,'value':term}]
        if sort:spec['sort']=[{'field':sort,'direction':'desc'}]
        return self.task(tid,'product',objective or '사용자 조건에 맞는 후보 검색 및 실제 가입 조건 검증',deps=deps,sid=sid,spec=spec)
    def policy(self,tid,question,sid=None,limit=3,objective=None):
        # The policy agent plans its own search terms from the user's (scoped) question.
        spec={'mode':'recommendations','requested_limit':limit,'review_focus':['신청기간·자격·중복 수혜·지원금 지급방식 검증'],'planning':'agent'}
        return self.task(tid,'policy',objective or '정책 검색 및 실제 신청 가능 여부 확인',sid=sid,spec=spec)
    def fund(self,tid,obj,deps=(),sid=None,source=None):return self.task(tid,'fund',obj,deps,sid,source=source)
    def require_branches(self,*ids):
        if tuple(x['id'] for x in self.scenarios)!=ids:raise ValueError('scenario recipe mismatch')
        return ids
    def contract_fact(self,tid,name,sid=None,loan=False):
        if not name:return None
        return self.task(tid,'product','실제 계약 정보와 공시 조건 구분; 해지·상환 규칙 확인. 공시를 약정으로 대체 금지.',sid=sid,spec={'mode':'facts','targets':[{'kind':'product_name','name':name}],'fact_fields':['early_repayment_terms' if loan else 'early_termination_terms','additional_note','rate_options','eligible_member']})
    def result(self):
        wave_list=validate(self.tasks,self.scenarios)
        links=[]
        for task in self.tasks:
            tid=task['task_id'];sid=task['scenario_id']
            if not task['depends_on']:links.append({'from':'dispatcher','to':tid,'channel':'task_input','scenario_id':sid})
            for dep in task['depends_on']:
                links.append({'from':dep,'to':tid,'channel':'verified_upstream_result','scenario_id':sid})
            links.append({'from':tid,'to':'collector','channel':'agent_output','scenario_id':sid})
        manifest=[]
        per_task=(self.extra.get('calculation_contract') or {}).get('per_task',{})
        for c in self.commands:
            row=c.bindings();row['objective']=c.objective
            if c.search_spec is not None:row['search_spec']=deepcopy(c.search_spec)
            if c.task_id in per_task:row['fund_command']=deepcopy(per_task[c.task_id])
            row['wave']=next(i for i,w in enumerate(wave_list,1) if c.task_id in w)
            manifest.append(row)
        return {'scenario_state':{'scenarios':self.scenarios} if self.scenarios else None,'execution_plan':{'tasks':self.tasks},'waves':wave_list,'checks':self.checks,'node_commands':manifest,'node_connections':links,**self.extra}

