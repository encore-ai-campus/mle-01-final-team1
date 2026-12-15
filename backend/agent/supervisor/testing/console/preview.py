"""Run from the repository root or directly from this folder. Standard library preview."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[4]))
    __package__='agent.supervisor.testing.console'
from agent.supervisor.planning.engine import PlanningEngine
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.tasks.router import ModelSelector
from agent.supervisor.planning.tasks.catalog_view import describe,all_templates
from agent.supervisor.planning.tasks.flows import flow_for


def dump(value):return json.dumps(value,ensure_ascii=False,indent=2,default=str)

def print_plan(result,*,full=False):
    if full:
        print(dump(result));return
    print(f'\n=== {result["template_title"]} ({result["template_id"]}, v{result["template_version"]}) ===')
    print(f'상태: {result["status"]} | 분류: {result["selection"]} | 다음 노드: {result["next_node"]}')
    print(f'Profile 조회 {result["context_calls"]["profile"]}회 / Memory 조회 {result["context_calls"]["memory"]}회 | Memory 상태: {result["memory_status"]}')
    print('※ 읽기 전용 계획 미리보기. 검색/재무계산/실제 프로필 저장은 실행하지 않습니다.')
    if result['profile_status']:
        print('\n[프로필 상태]')
        for k,v in result['profile_status'].items():print(f'  {k}: {v}')
    if result['facts']:
        print('\n[확보된 사실 및 출처]')
        for k,v in result['facts'].items():print(f'  {k}: {json.dumps(v.get("value"),ensure_ascii=False,default=str)} ({v.get("source")})')
    if result['pending_input']:
        print('\n[추가 입력 필요]')
        for q in result['pending_input']:print(f'  {q["id"]} | {q["fields"][0]} | {q["question"]}')
    if result['requirements']:
        print('\n[요구사항 검증]')
        for r in result['requirements']:print(f'  {r["field"]}: {r["status"]} -> {r["resolution"]}')
    if result['scenario_state']:
        print('\n[독립 비교 시나리오]')
        for s in result['scenario_state']['scenarios']:print(f'  {s["id"]}: {s["label"]} ({s["assumptions"].get("horizon_months","미확인")}개월)')
    if result.get('goal_allocation'):
        a=result['goal_allocation'];print('\n[목표별 원금 배분]')
        for g in a['goals']:print(f'  {g["label"]}: 목표 {g["target_krw"]:,}원 / 원금 {g["principal_at_deadline_krw"]:,}원 / 부족액 {g["shortfall_krw"]:,}원 / 월 고정 {g["base_fixed_krw"]:,}원')
    print('\n[실행 계획 - '+('구조 검증된 미리보기 초안' if result['execution_allowed'] else '실행 보류/제어 작업')+']')
    if result.get('control_action'):print('  '+result['control_action'])
    tasks={t['task_id']:t for t in result['execution_plan']['tasks']}
    for i,wave in enumerate(result['waves'],1):
        print(f'  Wave {i} (병렬 가능)')
        for tid in wave:
            t=tasks[tid];print(f'    {tid} [{t["agent"]}] {t["scenario_id"] or "single"} ← {", ".join(t["depends_on"]) or "-"}')
            print(f'      {t["objective"]}')
            if t.get('search_spec'):print('      search_spec: '+json.dumps(t['search_spec'],ensure_ascii=False))
    flow=result.get("control_flow") or {}
    print("\n[제어 노드 경로] " + flow.get("runtime_mode", "unknown"))
    if flow.get('skipped_on_direct_path'):
        print('  직접 경로 생략: '+', '.join(flow['skipped_on_direct_path']))
    if result.get('direct_template_match') is False:print('  현재 문장은 엄격한 직접 실행 패턴 미충족: 기존 계획기로 검토')
    print('  '+('entry → route → requirements → ask_user (답변 대기)' if result['pending_input'] else 'entry → route → '+('context_join → ' if flow.get('profile_reads') or flow.get('memory_required') else '')+'requirements → compile → native validator'))
    if result.get('calculation_contract'):
        print('  Fund 도구 힌트: '+result['calculation_contract']['tool_hint'])
        print('  계산 입력 바인딩: '+json.dumps(result['calculation_contract']['bindings'],ensure_ascii=False))
    print('  실제 작업 연결:')
    for edge in result.get('node_connections',[]):print(f'    {edge["from"]} → {edge["to"]} ({edge["channel"]})')
    print('  전체 분기와 작업 연결: /json 또는 --json의 control_flow, node_commands, node_connections')
    print('\n[검증 규칙]')
    for c in result['checks']:print('  - '+c)
    if result.get('memory_review_required'):print('  - 관련 Memory 발견: 선호·이전 상담 근거를 검토한 뒤 적용; 과거 수치를 현재 사실로 자동 채택하지 않음')
    if 'repo_validation' in result:print('\n[기존 main 계약 검증]\n'+dump(result['repo_validation']))


def main(argv=None):
    parser=argparse.ArgumentParser(description='Supervisor 계획 검증 CLI')
    parser.add_argument('--question','-q',help='단일 질문. 생략하면 대화형 CLI')
    parser.add_argument('--state-file',type=Path,help='가상 profile/memory/facts JSON. 실제 계좌 조회 없음')
    parser.add_argument('--template',choices=sorted(REGISTRY),help='템플릿 직접 선택 (테스트용)')
    parser.add_argument('--json',action='store_true',help='전체 JSON 출력')
    parser.add_argument('--output',type=Path,help='마지막 결과만 명시 경로에 JSON 저장')
    parser.add_argument('--llm-select',action='store_true',help='규칙이 불명확할 때 기존 환경변수의 모델로 템플릿만 선택')
    parser.add_argument('--model',help='--llm-select 사용 시 기존 모델 설정 덮어쓰기')
    parser.add_argument('--validate-repo',action='store_true',help='설치된 기존 Supervisor 계약으로도 구조 검증')
    parser.add_argument('--list',action='store_true',help='등록 템플릿 목록 및 경로 유형')
    parser.add_argument('--describe',choices=sorted(REGISTRY),help='특정 템플릿의 필수정보·시나리오·노드 명령 상세 JSON')
    parser.add_argument('--catalog',action='store_true',help='전체 템플릿의 구조화 명령 카탈로그 JSON')
    args=parser.parse_args(argv)
    if args.describe or args.catalog:
        data=describe(args.describe) if args.describe else all_templates()
        rendered=dump(data);print(rendered)
        if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(rendered+'\n',encoding='utf-8')
        return 0
    if args.list:
        for k,t in REGISTRY.items():print(f'{k:31} {flow_for(k).mode:26} {t.title}')
        return 0
    # Existing .env may be loaded only if the user explicitly enables LLM.
    selector=None
    if args.llm_select:
        try:
            from dotenv import load_dotenv
            root=Path(__file__).resolve().parents[5]
            for p in (root/'backend'/'.env',root/'.env'):
                if p.exists():load_dotenv(p,override=False)
        except ImportError:pass
        try:selector=ModelSelector(args.model)
        except ValueError as exc:parser.error(str(exc))
    try:
        fixture=json.loads(args.state_file.read_text(encoding='utf-8-sig')) if args.state_file else {}
        if not isinstance(fixture,dict):raise ValueError('fixture must be object')
    except (OSError,ValueError) as exc:parser.error(str(exc))
    engine=PlanningEngine.from_fixture(fixture.get('profile'),fixture.get('memory'),selector=selector)
    session=None;last=None
    def run(text,answers=None,force_new=False):
        nonlocal session,last
        last,session=engine.run(text,session,answers=answers,template_id=args.template if session is None else None,seed_facts=fixture.get('facts') if session is None else None,force_new=force_new)
        if args.validate_repo:
            from agent.supervisor.planning.adapter import validate_against_repo
            try:last['repo_validation']=validate_against_repo(last)
            except Exception as exc:last['repo_validation']={'status':'failed_or_unavailable','error_type':type(exc).__name__,'message':str(exc)[:350]}
        print_plan(last,full=args.json)
        if args.output:
            args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(dump(last)+'\n',encoding='utf-8')
    if args.question is not None:
        try:run(args.question)
        except ValueError as exc:print(f'입력/계획 오류: {exc}',file=sys.stderr);return 2
        return 1 if (last.get('repo_validation') or {}).get('status')=='failed_or_unavailable' else 0
    print('Supervisor | /new 새 상담 | /answer {질문ID: 값} | /json 마지막 JSON | /templates 목록 | /describe ID 상세 | /quit 종료')
    print('입력한 값은 이 프로세스의 상담 상태에만 보관합니다. --state-file은 명시 가상 데이터입니다.')
    while True:
        try:
            text=input('\n질문 또는 추가 답변 > ').strip()
            if not text:continue
            if text in ('/quit','/exit'):break
            if text=='/new':session=None;last=None;print('새 상담을 시작합니다.');continue
            if text=='/templates':
                for k,t in REGISTRY.items():print(k,t.title)
                continue
            if text.startswith('/describe '):
                print(dump(describe(text.split(None,1)[1])));continue
            if text=='/json':print(dump(last) if last else '실행된 계획 없음');continue
            if text.startswith('/answer '):
                if session is None:print('대기 중인 질문 없음');continue
                answers=json.loads(text[8:]);run('',answers);continue
            run(text)
        except (EOFError,KeyboardInterrupt):print();break
        except (ValueError,TypeError,KeyError) as exc:print(f'입력/계획 오류: {exc}')
    return 0

if __name__=='__main__':raise SystemExit(main())
