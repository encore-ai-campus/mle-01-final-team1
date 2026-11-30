"""Supervisor와 같은 방식의 Fund 독립 평가 진입점. 기본 실제 API(앞 3개).
--mode replay 또는 --self-test는 비용 없이 실행한다. 모든 기본 데이터는 가상 데이터다.
"""
from __future__ import annotations

if __name__=='__main__' and not __package__:
    import sys
    from pathlib import Path
    script_dir=Path(__file__).resolve().parent
    sys.path[:]=[p for p in sys.path if Path(p or '.').resolve()!=script_dir]
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    __package__='agent.node_agents.fund_agent'

import argparse
import sys
import unittest
from datetime import datetime
from pathlib import Path
from .llm.openai_api import OpenAIFundModel
from .testing.evaluator import CASES_PATH,QUESTIONS_PATH,EVAL_VERSION,load_cases,load_questions,run_case,write_reports


def main(argv=None):
    parser=argparse.ArgumentParser(description='Fund Agent 도구 선택 및 금융 연산 평가')
    parser.add_argument('--mode',choices=['real','replay'],default='real',help='real: 실제 API(기본), replay: 기록된 도구 호출 실행(무료)')
    parser.add_argument('--suite',default='quick',help='quick(앞 3개), all, standalone (no upstream), ID 그룹(F/B/C/P/G/S/E 등)')
    parser.add_argument('--case',nargs='+',help='선택 케이스 ID; suite보다 우선')
    inputs=parser.add_mutually_exclusive_group()
    inputs.add_argument('--questions-file',type=Path,default=QUESTIONS_PATH)
    inputs.add_argument('--cases-file',type=Path,help='질문/fixture/기대값/재현 호출 직접 작성')
    parser.add_argument('--repeat',type=int,default=1)
    parser.add_argument('--list',action='store_true')
    parser.add_argument('--self-test',action='store_true',help='전체 Fund 단위 테스트(LLM 미호출)')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args(argv)
    if args.self_test:
        backend=Path(__file__).resolve().parents[3]
        tests=unittest.defaultTestLoader.discover(str(backend/'tests'),pattern='test_fund*.py')
        return 0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1
    if not 1<=args.repeat<=100:parser.error('repeat는 1~100')
    try:cases=load_cases(args.cases_file) if args.cases_file else load_questions(args.questions_file)
    except (ValueError,TypeError,KeyError,OSError) as exc:parser.error(f'평가 파일 오류: {exc}')
    if args.case:
        by_id={c['id']:c for c in cases}; ids=list(dict.fromkeys(x.upper() for x in args.case))
        if any(i not in by_id for i in ids):parser.error('없는 케이스 ID: '+','.join(i for i in ids if i not in by_id))
        cases=[by_id[i] for i in ids]
    elif args.suite=='quick':cases=cases[:3]
    elif args.suite=='standalone':cases=[c for c in cases if not c['request'].get('upstream_results') and c['request'].get('scenario_id') is None]
    elif args.suite!='all':cases=[c for c in cases if c['id'].startswith(args.suite.upper()+'-')]
    if not cases:parser.error('선택된 질문 없음')
    planned=len(cases)*args.repeat
    if args.list:
        for c in cases:print(c['id'], '[기준값]' if 'expected' in c else '[일반 계약 검사]',c['request']['user_query'])
        print(f'{planned}건 예정; API 호출 없음');return 0
    if args.mode=='replay' and any('replay_calls' not in c for c in cases):parser.error('변경 질문은 기존 재현 호출을 사용하지 않습니다. --mode real 또는 새 --cases-file 사용.')
    out=args.output or QUESTIONS_PATH.parent/'results'/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    if out.exists() and (not out.is_dir() or any(out.iterdir())):parser.error('새 디렉터리 또는 빈 디렉터리를 지정하세요.')
    try:model=OpenAIFundModel.from_env() if args.mode=='real' else None
    except (ValueError,ModuleNotFoundError) as exc:print(f'API 설정 오류: {exc}',file=sys.stderr);return 2
    meta={'evaluation_version':EVAL_VERSION,'execution_mode':args.mode,'model':model.model if model else 'offline_replay',
          'synthetic_fixtures':True,'specialist_execution':True,'live_neo4j':False,'live_product_policy':False,'semantic_judge':False,
          'planned':planned,'max_api_calls':planned if model else 0,'started_at':datetime.now().astimezone().isoformat(),
          'cases_file':str(args.cases_file or args.questions_file),'case_ids':[c['id'] for c in cases]}
    print(f'Fund {args.mode} 평가 | {meta["model"]} | {planned}건 | 실제 API 최대 {meta["max_api_calls"]}회')
    print('가상 프로필/후보를 사용하며 금융 계산은 실제 Python 실행. 기대값은 모델에 미전달.',flush=True)
    records=[];stopped=False
    try:
        for rep in range(1,args.repeat+1):
            for case in cases:
                r=run_case(case,model,mode=args.mode,repeat=rep);records.append(r)
                write_reports(out,records,meta)
                tag=('PASS' if r['criteria_mode']=='reference' else 'CONTRACT_PASS') if r['passed'] else 'CHECK_FAIL'
                fail=','.join(x['name'] for x in r['checks'] if not x['passed'])
                print(f"{case['id']}#{rep} {tag} | {r['output']['status']} | 계산 {len(r['output']['data'].get('calculations',[]))} | LLM {r['llm_calls']}회 | {r['usage']['total_tokens']} tokens"+(f' | {fail}' if fail else ''),flush=True)
                if r['error'] and any(f'HTTP {code}:' in r['error'] for code in (400,401,403,404,429)):
                    stopped=True;meta['stop_reason']=r['error'];break
            if stopped:break
    except KeyboardInterrupt:stopped=True;meta['stop_reason']='interrupted'
    except Exception as exc:stopped=True;meta['stop_reason']='runner_error:'+type(exc).__name__;print(meta['stop_reason'],file=sys.stderr)
    meta.update(stopped_early=stopped,unexecuted=planned-len(records),finished_at=datetime.now().astimezone().isoformat())
    summary=write_reports(out,records,meta)
    print(f"\n기준값 통과 {summary['reference_passed']}/{summary['reference_cases']} | 일반 계약 통과 {summary['general_contract_passed']}/{summary['general_cases']} | 실행 {len(records)}/{planned}")
    print(f'결과 폴더: {out.resolve()}')
    return 0 if not stopped and len(records)==planned and all(r['passed'] for r in records) else 1


if __name__=='__main__':raise SystemExit(main())
