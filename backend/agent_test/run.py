"""Single interactive entry point: python -m agent_test.run or python agent_test/run.py."""
from __future__ import annotations
if __package__ in (None,''):
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]));__package__='agent_test'

import argparse, json, sys, unittest
from pathlib import Path
from .common.schema import AGENTS, REFLECTION_AGENT, ROOT, BACKEND, load_cases, load_metrics
from .common.bootstrap import initialize
from .common.options import Options
from .common.mode_policy import independent_agents, resolve_mode
from .common.runner import execute, select_cases, compare
from .common.trace import LEVELS

NAMES=['슈퍼바이저','프로필 에이전트 (기억 포함)','금융상품 검색 에이전트','정책 검색 에이전트','펀드 에이전트','리플랙션 에이전트','파이널 어드바이스','전체 상담 E2E']


def load_env():
    # Existing backend environment; no new dependency and no key values printed.
    try:
        from dotenv import load_dotenv
    except ImportError:return
    load_dotenv(BACKEND/'.env',override=False)


def print_json(obj):print(json.dumps(obj,ensure_ascii=False,indent=2,default=str))


def validate():
    print_json(initialize());bad=False
    for agent in AGENTS:
        try:
            c=load_cases(agent);load_metrics(agent)
            print(f'{agent}: {len(c)} golden cases; fixture={sum("fixture" in x["modes"] for x in c)}, live={sum("live" in x["modes"] for x in c)}')
        except Exception as exc:bad=True;print(f'{agent}: {type(exc).__name__}: {exc}')
    tests=unittest.defaultTestLoader.discover(str(ROOT/'tests'),pattern='test_*.py',top_level_dir=str(BACKEND))
    result=unittest.TextTestRunner(verbosity=2).run(tests)
    return 1 if bad or not result.wasSuccessful() else 0


def menu(trace_level='detail'):
    print_json(initialize())
    while True:
        print('\n========== Agent Evaluation ==========')
        for i,n in enumerate(NAMES,1):print(f'{i}. {n}')
        all_choice=str(len(AGENTS)+1);check_choice=str(len(AGENTS)+2)
        print(f'{all_choice}. 전체 독립 Agent 평가 (1~{len(independent_agents())})\n{check_choice}. 골든셋 / 평가기 검증 (API 없음)\n0. 종료')
        try:choice=input('번호 입력: ').strip()
        except (EOFError,KeyboardInterrupt):return 0
        if choice=='0':return 0
        if choice==check_choice:validate();continue
        if choice not in {str(i) for i in range(1,len(AGENTS)+2)}:print(f'0~{check_choice} 사이 번호를 입력하세요.');continue
        targets=independent_agents() if choice==all_choice else [AGENTS[int(choice)-1]]
        try:
            mode=input('실행 모드: 0=Agent별 기본, 1=Fixture/Replay, 2=Live [0]: ').strip() or '0'
            if mode not in ('0','1','2'):print('잘못된 실행 모드');continue
            mode={'0':'auto','1':'fixture','2':'live'}[mode];judge=False;allow=False;version=None
            if any(resolve_mode(a,mode)=='live' for a in targets):
                if input('실제 API 비용 및 읽기 전용 검색 카탈로그 조회에 동의합니까? (y/N): ').strip().lower()!='y':continue
                load_env()
                if any(a!=REFLECTION_AGENT and resolve_mode(a,mode)=='live' for a in targets):
                    judge=input('별도 LLM 의미 채점 사용? (y/N): ').strip().lower()=='y'
                version=input('진단용 데이터 버전 표기 (정책 지문은 자동 검증, 없으면 Enter): ').strip() or None
                if 'e2e' in targets:allow=input('합성 사용자 Graph E2E의 실제 모델/검색 호출을 허용합니까? (기존 API E2E는 별도 격리 검증 필요) (y/N): ').strip().lower()=='y'
            scope=input('범위: 1=전체, 2=앞 3개, 3=이전 오답만 [1]: ').strip() or '1'
            if scope not in ('1','2','3'):print('잘못된 범위');continue
            graph_e2e = 'e2e' in targets and all(c['kind']=='graph_e2e' for c in load_cases('e2e'))
            include_multi = graph_e2e or ('e2e' in targets and allow and input('기존 API E2E 복수 전략 사례 포함? (y/N): ').strip().lower()=='y')
            execute(targets,Options(mode=mode,judge=judge,data_version=version,allow_e2e=allow,trace_level=trace_level),quick=scope=='2',failed_only=scope=='3',include_multi=include_multi)
        except (EOFError,KeyboardInterrupt):print('\n취소');continue
        except Exception as exc:print('실행 준비 오류:',type(exc).__name__)


def main(argv=None):
    p=argparse.ArgumentParser(description='통합 에이전트 평가기')
    which=p.add_mutually_exclusive_group();which.add_argument('--agent',choices=AGENTS);which.add_argument('--all',action='store_true')
    p.add_argument('--mode',choices=['auto','fixture','live'],default='auto');p.add_argument('--judge',action='store_true');p.add_argument('--judge-model');p.add_argument('--allow-e2e',action='store_true');p.add_argument('--base-url',default='http://127.0.0.1:8000');p.add_argument('--timeout',type=int,default=180);p.add_argument('--max-reason-calls',type=int,default=6);p.add_argument('--data-version');p.add_argument('--case',nargs='+');p.add_argument('--quick',action='store_true');p.add_argument('--failed-only',action='store_true');p.add_argument('--include-multi',action='store_true')
    action=p.add_mutually_exclusive_group();action.add_argument('--check',action='store_true');action.add_argument('--init',action='store_true');action.add_argument('--list',action='store_true');action.add_argument('--compare',action='store_true');action.add_argument('--export-catalog',choices=['product','policy']);action.add_argument('--build-gold',type=Path);action.add_argument('--rescore-supervisor',type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--trace-level',choices=LEVELS,default='detail',help='detail: 입력/반환/처리 로그, summary: 이벤트만, off: 추가 로그 끔')
    p.add_argument('--graph-budget', choices=['production','expanded'], help='Graph E2E only: operational or expanded diagnostic budget')
    p.add_argument('--repeat', type=int, default=1, help='Graph E2E only: run each case N times (1-10) to separate stable and flaky results')
    p.add_argument('--golden-set', help='Graph E2E only: run a variant under e2e/variant_sets instead of golden_set')
    args=p.parse_args(argv)
    if args.golden_set and args.agent!='e2e':p.error('--golden-set requires --agent e2e')
    if not 1<=args.repeat<=10:p.error('--repeat must be between 1 and 10')
    if args.repeat>1 and args.agent!='e2e':p.error('--repeat requires --agent e2e')
    if args.judge and args.mode=='fixture':p.error('--judge requires a Live evaluation')
    if args.judge and args.agent==REFLECTION_AGENT:p.error('Reflection uses native scoring without a separate Judge')
    if args.case and not args.agent:p.error('--case requires --agent')
    if args.timeout<=0 or args.max_reason_calls<=0:p.error('positive time/call limits required')
    if args.rescore_supervisor:
        from .common.rescore import rescore
        try:print_json(rescore(args.rescore_supervisor,args.out));return 0
        except (OSError,ValueError,KeyError,TypeError) as exc:print('Rescore failed:',str(exc));return 2
    if args.check:return validate()
    if args.init:
        results=initialize();print_json(results)
        return 0 if all(x['status']=='preserved' for x in results.values()) else 1
    if args.export_catalog:
        if not args.out:p.error('--export-catalog requires --out path')
        from .common.catalog import export_catalog
        try:print_json(export_catalog(args.export_catalog,args.out));return 0
        except Exception as exc:print('Catalog export failed:',type(exc).__name__);return 2
    if args.build_gold:
        from .common.catalog import build_gold
        try:print_json(build_gold(args.build_gold));return 0
        except Exception as exc:print('Gold build failed:',type(exc).__name__);return 2
    if not (args.agent or args.all or args.list or args.compare):return menu(args.trace_level)
    print_json(initialize())
    targets=[args.agent] if args.agent else independent_agents()
    if args.list:
        for a in targets:
            print('\n'+a)
            try:
                for c in select_cases(a,resolve_mode(a,args.mode),ids=args.case,quick=args.quick,failed_only=args.failed_only,include_multi=args.include_multi,golden_set=args.golden_set):print(c['case_id'],c['gold_status'],c['question'])
            except ValueError as exc:print(exc);return 2
        return 0
    if args.compare:print_json([compare(a,resolve_mode(a,args.mode)) for a in targets]);return 0
    if any(resolve_mode(a,args.mode)=='live' for a in targets):load_env()
    opts=Options(mode=args.mode,judge=args.judge,judge_model=args.judge_model,base_url=args.base_url,timeout=args.timeout,data_version=args.data_version,max_reason_calls=args.max_reason_calls,allow_e2e=args.allow_e2e,trace_level=args.trace_level,graph_budget_mode=args.graph_budget,repeat=args.repeat,golden_set=args.golden_set)
    summary=execute(targets,opts,ids=args.case,quick=args.quick,failed_only=args.failed_only,include_multi=args.include_multi)
    # 0 only when all selected suites actually passed. Review/not_run is not success.
    return 0 if summary and set(summary)==set(targets) and all(s.get('run_status')=='finished' and s.get('planned_cases',0)>0 and s.get('status_counts',{}).get('passed',0)==s['planned_cases'] for s in summary.values()) else 1

if __name__=='__main__':raise SystemExit(main())
