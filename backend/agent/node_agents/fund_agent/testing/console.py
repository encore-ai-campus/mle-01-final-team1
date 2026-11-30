"""실제 검색 AgentOutput JSON을 받아 독립 계산. 운영 State나 DB를 수정하지 않는다."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from uuid import uuid4
from copy import deepcopy
from ..fund_agent_main import build_fund_agent
from ..runtime.agent import run_calculations


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def make_payload(question, profile, upstream, *, objective=None, scenario_id=None):
    if not isinstance(profile,dict) or not isinstance(upstream,dict):
        raise ValueError('profile/upstream must be objects')
    revisions={x.get('plan_revision') for x in upstream.values() if isinstance(x,dict)}
    scenarios={x.get('scenario_id') for x in upstream.values() if isinstance(x,dict) and x.get('scenario_id') is not None}
    if len(revisions)>1 or len(scenarios)>1 or (scenarios and scenario_id is not None and scenarios!={scenario_id}):
        raise ValueError('서로 다른 실행 리비전/시나리오를 합칠 수 없습니다.')
    sid=scenario_id if scenario_id is not None else next(iter(scenarios),None)
    revision=next(iter(revisions),1)
    if type(revision) is not int or revision<1:raise ValueError('잘못된 plan_revision')
    return {'task_id':'fund_console','run_id':uuid4().hex,'plan_revision':revision,'scenario_id':sid,
            'objective':objective or question,'user_query':question,'profile_view':deepcopy(profile),'upstream_results':deepcopy(upstream)}


def load_upstream(paths):
    upstream={}
    for path in paths:
        raw=read_json(path)
        if not isinstance(raw,dict):raise ValueError('AgentOutput 또는 task_id별 객체 필요')
        rows={raw['task_id']:raw} if 'task_id' in raw and 'status' in raw else raw
        for tid,row in rows.items():
            if tid in upstream or not isinstance(row,dict) or row.get('task_id')!=tid:
                raise ValueError('검색 작업 ID 중복 또는 불일치')
            upstream[tid]=row
    return upstream


def main(argv=None):
    p=argparse.ArgumentParser(description='Fund Agent 개발용 계산 콘솔')
    p.add_argument('--profile',help='임시 Profile View JSON')
    p.add_argument('--upstream',nargs='+',default=[],help='Product/Policy AgentOutput JSON 또는 task_id별 결과 객체')
    p.add_argument('--input',help='완전한 AgentInput JSON. 별도 질문/프로필/검색 파일과 혼용 금지')
    p.add_argument('--question',help='한 번 계산 후 종료')
    p.add_argument('--objective',help='상위 작업 지시')
    p.add_argument('--calls',help='명시적 재현 호출 JSON 배열. LLM/API 미사용, 참조/인용 검증 유지')
    p.add_argument('--output',help='단일 실행 AgentOutput JSON 저장(새 파일만)')
    p.add_argument('--test',action='store_true',help='무료 단위 검사')
    args=p.parse_args(argv)
    if args.test:
        from ..fund_test import main as test_main
        return test_main(['--self-test'])
    if args.input and (args.profile or args.upstream or args.question or args.objective):p.error('--input은 다른 입력 설정과 혼용 불가')
    if args.output and not (args.input or args.question):p.error('--output은 단일 실행 전용')
    if args.output and Path(args.output).exists():p.error('기존 출력 파일을 덮어쓰지 않습니다.')
    try:
        profile=read_json(args.profile) if args.profile else {'basic_profile':{},'financial_profile':{}}
        upstream=load_upstream(args.upstream)
        calls=read_json(args.calls) if args.calls else None
        if calls is not None and not isinstance(calls,list):raise ValueError('호출 배열 필요')
        agent=build_fund_agent()
        def run(payload):
            out=run_calculations(payload,calls) if calls is not None else agent.invoke(payload)
            print(json.dumps(out,ensure_ascii=False,indent=2))
            if args.output:
                with Path(args.output).open('x',encoding='utf-8') as f:json.dump(out,f,ensure_ascii=False,indent=2)
            return 0 if out['status']=='completed' else 1
        if args.input:return run(read_json(args.input))
        if args.question:return run(make_payload(args.question,profile,upstream,objective=args.objective))
        print('[Fund Agent | DEVELOPMENT CONSOLE] '+('REPLAY / Python' if calls is not None else 'LIVE_LLM / Python'))
        print('질문마다 독립 실행. DB 쓰기 없음. 실제 API 모드는 비용 발생; 개인정보/계좌번호 입력 금지.')
        print('명령: :profile, :set <field> <JSON>, :upstream, :load <path>, :clear, :quit')
        while True:
            try:q=input('Fund> ').strip()
            except (EOFError,KeyboardInterrupt):break
            if not q:continue
            if q==':quit':break
            if q==':profile':print(json.dumps(profile,ensure_ascii=False));continue
            if q==':upstream':print(json.dumps(upstream,ensure_ascii=False,indent=2));continue
            if q==':clear':profile={'basic_profile':{},'financial_profile':{}};upstream={};continue
            if q.startswith(':set '):
                try:
                    _,key,raw=q.split(maxsplit=2)
                    if not key.endswith('_krw'):raise ValueError
                    value=json.loads(raw)
                    if value is not None and (type(value) is not int or value<0):raise ValueError
                    profile.setdefault('financial_profile',{})[key]=value
                except (ValueError,TypeError):print('금융 금액 필드와 정수(또는 null)를 입력하세요.')
                continue
            if q.startswith(':load '):
                try:upstream=load_upstream([q[6:].strip().strip('"')])
                except (ValueError,OSError,TypeError):print('검색 결과 파일 오류')
                continue
            run(make_payload(q,profile,upstream,objective=args.objective))
        return 0
    except (ValueError,TypeError,KeyError,OSError) as exc:
        print('입력 또는 파일 오류:',type(exc).__name__);return 2
