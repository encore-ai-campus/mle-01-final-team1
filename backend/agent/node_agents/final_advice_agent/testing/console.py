"""독립 실행 도구. 실제 API와 오프라인 검증을 명시적으로 구분한다."""
from __future__ import annotations
import argparse
import json
import sys
import unittest
from pathlib import Path
from ..agent import run_final_advice, prepare_advice
from ..contracts import AdviceContractError
from .fixtures import CASES, case, ReplayModel


def main(argv=None):
    p=argparse.ArgumentParser(description='Final Advice Agent 개발 콘솔')
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--self-test',action='store_true',help='네트워크/LLM 없이 회귀 테스트')
    mode.add_argument('--state-file',type=Path,help='신뢰하는 개발용 MainState JSON')
    mode.add_argument('--case',choices=CASES,help='가상 검수 결과 테스트 케이스')
    mode.add_argument('--question',help='일반 금융 개념 질문(개인 분석/상품 검색 금지)')
    p.add_argument('--replay',action='store_true',help='테스트용 고정 응답 모델; 실제 답변 품질 검증 아님')
    p.add_argument('--inspect',action='store_true',help='LLM 없이 검수 참조 및 비교 결과만 표시(민감정보 포함 가능)')
    p.add_argument('--general',action='store_true',help='서버가 일반 설명으로 분류한 State만 명시적으로 실행')
    p.add_argument('--output',type=Path,help='결과 JSON 저장 (개인정보 포함 가능)')
    args=p.parse_args(argv)
    if args.self_test:
        from .test_agent import FinalAdviceTests
        from .test_hierarchy import HierarchyTests
        suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(cls) for cls in (FinalAdviceTests,HierarchyTests))
        result=unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1
    try:
        general=args.general or args.question is not None or args.case=='general'
        if args.state_file: state=json.loads(args.state_file.read_text(encoding='utf-8-sig'))
        elif args.case:
            state=case(args.case); print('[TEST FIXTURE] 가상 데이터 및 가상 검수 결과입니다.',file=sys.stderr)
        else: state={'messages':[{'role':'user','content':args.question}]}
        if args.inspect:
            r,c,ctx=prepare_advice(state,general=general)
            result={'mode':'inspect_only','accepted_task_ids':list(r.accepted),'blocked_tasks':r.blocked,'omissions':r.omissions,'context':ctx,'comparison':c}
        else:
            if args.replay: print('[REPLAY] 가상 응답입니다. 실제 API 호출 없음.',file=sys.stderr)
            else: print('[LIVE OPENAI] 실제 API 비용 발생. 개인 식별/계좌 정보를 입력하지 마세요.',file=sys.stderr)
            result=run_final_advice(state,model=ReplayModel() if args.replay else None,general=general)
        output=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)
        if args.output: args.output.write_text(output+'\n',encoding='utf-8')
        else: print(output)
        return 0 if args.inspect or result['status'] in ('draft_ready','partial') else 2
    except AdviceContractError as e:
        print(json.dumps({'status':'failed','code':str(e)},ensure_ascii=False),file=sys.stderr); return 2
    except Exception as e:
        print(json.dumps({'status':'failed','code':type(e).__name__},ensure_ascii=False),file=sys.stderr); return 2
