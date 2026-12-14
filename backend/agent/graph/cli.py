"""직접 입력으로 실제 Supervisor/전체 LangGraph/LLM을 실행하고 답변과 State를 출력한다.
VSCode 파일 직접 실행 및 python -m agent.graph.cli를 지원한다.
"""
from __future__ import annotations
import argparse, json, os, sys, traceback
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter
from typing import Callable

BACKEND=Path(__file__).resolve().parents[2]
if __name__=='__main__' and not __package__:
    script_dir=Path(__file__).resolve().parent
    sys.path[:]=[p for p in sys.path if Path(p or os.getcwd()).resolve()!=script_dir]
    sys.path.insert(0,str(BACKEND))
PACKAGES=('langgraph','langchain-core','langfuse','pydantic','python-dotenv','neo4j')


def environment_info():
    packages={}
    for name in PACKAGES:
        try: packages[name]=version(name)
        except PackageNotFoundError: packages[name]='not installed'
    return {'python':sys.executable,'python_version':sys.version.split()[0],'packages':packages}


def check_environment():
    from dotenv import load_dotenv
    load_dotenv(BACKEND/'.env',override=False)
    info=environment_info(); checks={}
    for name in ('agent.graph.runtime','agent.supervisor.llm.openai_api','agent.supervisor.tools.integration',
                 'agent.profile.profile_agent','agent.node_agents.fund_agent.fund_agent_main','agent.nodes.review_common',
                 'agent.node_agents.final_advice_agent','agent.nodes.renderer',
                 'agent.nodes.output_guard','services.observability','langfuse.langchain'):
        try: import_module(name); checks[name]='ok'
        except Exception as exc: checks[name]={'error_type':type(exc).__name__,'missing_module':getattr(exc,'name',None)}
    info['imports']=checks
    info['env_present']={k:bool(os.getenv(k,'').strip()) for k in ('OPENAI_API_KEY','OPENAI_MODEL','NEO4J_URI','NEO4J_USERNAME','NEO4J_USER','NEO4J_PASSWORD','LANGFUSE_PUBLIC_KEY','LANGFUSE_SECRET_KEY','LANGFUSE_BASE_URL')}
    info['langfuse_enabled_setting']=os.getenv('LANGFUSE_ENABLED','false').lower() in {'true','1','yes','on'}
    return info


def diagnostic_text(value):
    return ' '.join(''.join(ch if ch.isprintable() else ' ' for ch in str(value)).split())[:500]


def safe_error(exc):
    print(f'\n[ERROR] {type(exc).__name__}',file=sys.stderr)
    if isinstance(exc,ModuleNotFoundError):
        print('누락 모듈: '+str(exc.name),file=sys.stderr)
        print('backend에서 uv sync --locked 실행 후 재실행하세요.',file=sys.stderr)
    elif type(exc).__name__=='OpenAIConnectionError': print(str(exc),file=sys.stderr)
    elif type(exc).__name__=='SupervisorContractError': print(diagnostic_text(exc),file=sys.stderr)
    else: print('환경 설정 또는 그래프/State 계약을 확인하세요. 원본 예외는 표시하지 않습니다.',file=sys.stderr)
    for frame in traceback.extract_tb(exc.__traceback__)[-8:]:
        file=Path(frame.filename)
        try: name=str(file.resolve().relative_to(BACKEND))
        except (ValueError,OSError): name=file.name
        print(f'  {name}:{frame.lineno} ({frame.name})',file=sys.stderr)


def show_update(namespace,updates,emit):
    for node,patch in updates.items():
        if node.startswith('__'): continue
        path='/'.join([*(str(x).split(':',1)[0] for x in namespace),node]); emit(f'[NODE] {path}')
        if not isinstance(patch,dict): continue
        decision=patch.get('decision')
        if isinstance(decision,dict):
            kind=decision.get('kind','unknown'); tool=decision.get('tool_name')
            emit(f'       decision: {kind}'+(f' / {tool}' if tool else ''))
            if kind=='invalid' and decision.get('reason'): emit('       reason: '+diagnostic_text(decision['reason']))
        if patch.get('candidate_error'): emit('       plan error: '+diagnostic_text(patch['candidate_error']))
        if patch.get('retry'):
            emit('       retry: true'); issues=patch.get('issues') or []
            if issues: emit('       issue: '+diagnostic_text(issues[-1]))
        if patch.get('next_node'): emit(f"       next: {patch['next_node']}")
        if namespace: continue
        report=patch.get('workflow_report')
        if not isinstance(report,dict): continue
        if node=='supervisor' and report.get('supervisor_route'): emit(f"       route: {report['supervisor_route']}")
        if node=='plan_validator': emit('       planned waves: '+json.dumps(report.get('planned_waves',[]),ensure_ascii=False))
        if node=='dispatcher' and report.get('waves'):
            for item in report['waves'][-1]: emit(f"       {item['task_id']}: {item['action']}")
        if node in ('replan_execution','replan_review') and report.get('replans'):
            r=report['replans'][-1]; emit(f"       replan: {r['reason']} / {', '.join(r['task_ids'])}")
        if node in ('plan_validator','collector','output_guard') and isinstance(report.get('acceptance' if node != 'output_guard' else node),dict):
            data={k:v for k,v in report['acceptance' if node != 'output_guard' else node].items() if k!='issues'}; emit('       '+json.dumps(data,ensure_ascii=False))
        if node=='final_advice_stage' and report.get('composition_status'):
            emit(f"       composition: {report['composition_status']} / attempt {report.get('advice_attempts')}")
            details=(report.get('composition') or {}).get('error_details')
            if details: emit('       reference_error: '+json.dumps(details,ensure_ascii=False))
        if node=='safe_fallback':
            emit('       fallback: '+report.get('composition_status','unknown')+' / no additional LLM call')
        stages=report.get('stages') or []
        if stages and stages[-1].get('status') in ('skipped','failed'):
            stage=stages[-1]; emit(f"       {stage['status']}: {stage.get('reason','unavailable')}")


def run_stream(graph,state,*,emit:Callable[[str],None]):
    """단 한 번의 실행. 동일 질문을 invoke로 다시 호출하지 않는다."""
    from agent.dev_evaluation.local_trace import run_graph

    def execute(state, config):
        final=None
        stream_config = {'config': config} if config else {}
        for part in graph.stream(state,stream_mode=['updates','values'],subgraphs=True,version='v2',**stream_config):
            namespace,mode,data=part['ns'],part['type'],part['data']
            if mode=='updates' and isinstance(data,dict): show_update(namespace,data,emit)
            elif mode=='values' and not namespace and isinstance(data,dict): final=data
        if final is None or not isinstance(final.get('workflow_report'),dict): raise RuntimeError('No final workflow report')
        return final

    return run_graph(execute, state, {}, source='graph_cli')


def result_view(result,elapsed,*,langfuse_enabled):
    """요약 보고서. 기존의 원본 프로필/대화 제외 경계를 유지한다."""
    report=result.get('workflow_report') or {}
    return {'status':report.get('status'),'phase':result.get('phase'),'elapsed_seconds':round(elapsed,3),
            'langfuse_configured':langfuse_enabled,'consultation_id':result.get('consultation_id'),'turn_id':result.get('turn_id'),
            'intent':result.get('intent'),'execution_plan':result.get('execution_plan'),'scenario_state':result.get('scenario_state'),
            'pending_input':result.get('pending_input',[]),'final_advice':result.get('final_advice'),
            'review_results':result.get('review_results',{}),'workflow_report':report}


def main(argv=None):
    p=argparse.ArgumentParser(description='실제 API 전체 금융 상담 LangGraph 직접 실행')
    p.add_argument('--question',help='새 질문; 생략하면 직접 입력')
    p.add_argument('--state-file',type=Path,help='신뢰할 수 있는 로컬 MainState JSON')
    p.add_argument('--state-output',type=Path,help='전체 MainState 로컬 JSON 저장')
    p.add_argument('--summary-only',action='store_true',help='전체 State 대신 요약 보고서만 표시')
    p.add_argument('--no-langfuse',action='store_true');p.add_argument('--check-env',action='store_true')
    p.add_argument('--quiet',action='store_true',help='진행 및 별도 답변 표시 생략; 최종 JSON만 stdout')
    a=p.parse_args(argv)
    if a.no_langfuse: os.environ['LANGFUSE_ENABLED']='false'
    if a.check_env:
        print(json.dumps(check_environment(),ensure_ascii=False,indent=2));return 0
    tracing=False;graph=None
    def emit(line):
        if not a.quiet: print(line,file=sys.stderr,flush=True)
    try:
        from agent.graph.runtime import get_workflow
        from agent.graph.state import MainState
        from agent.supervisor.runtime import as_jsonable, read_json
        from agent.nodes.context import prepare_input
        from services.observability import is_langfuse_enabled
        raw=read_json(a.state_file) if a.state_file else None
        if a.state_file and not isinstance(raw,dict): raise ValueError('MainState JSON object required')
        question=a.question
        if raw is None and question is None:
            print('실제 API 호출 비용이 발생합니다. 개인 식별정보·계좌번호를 입력하지 마세요.',file=sys.stderr)
            print('[Workflow] 질문을 입력하세요:',file=sys.stderr,flush=True);question=input().strip()
        state=prepare_input(raw,question);tracing=is_langfuse_enabled()
        keys=['OPENAI_API_KEY','OPENAI_MODEL']+(['LANGFUSE_PUBLIC_KEY','LANGFUSE_SECRET_KEY'] if tracing else [])
        missing=[k for k in keys if not os.getenv(k,'').strip()]
        if missing: print('[ENV] backend/.env 설정 필요: '+', '.join(missing),file=sys.stderr);return 1
        emit(f"[START] Langfuse: {'enabled' if tracing else 'disabled'}")
        graph=get_workflow(); started=perf_counter(); result=run_stream(graph,state,emit=emit)
        elapsed=perf_counter()-started; report=result['workflow_report']; response=report.get('response') or {}
        if not a.quiet:
            print('\n===== 최종 답변 =====',file=sys.stderr)
            print(response.get('answer') or report.get('message') or '완료된 답변 없음',file=sys.stderr)
            # Comparison is structured, not repeated by the LLM. Show the actual table rows separately.
            for comparison in response.get('comparisons',[]):
                print('\n[비교 결과] '+str(comparison.get('status')),file=sys.stderr)
                for row in comparison.get('rows',[]):
                    cells=[f"{c['scenario_id']}: {c['metric']['value']} {row['unit']}" for c in row.get('cells',[]) if isinstance(c.get('metric'),dict)]
                    print(row['name']+' / '+' / '.join(cells),file=sys.stderr)
            print('\n===== 반환 State / 실행 결과 =====',file=sys.stderr)
            if not a.summary_only: print('주의: 로컬 전체 State에 프로필/금융정보가 포함될 수 있습니다.',file=sys.stderr)
        # A full State is returned to the terminal only, not sent as a Langfuse attribute.
        saved={k:v for k,v in result.items() if k in MainState.__annotations__}
        output=result_view(result,elapsed,langfuse_enabled=tracing)
        output['answer']=response.get('answer');output['response']=response or None
        # Avoid duplicating response data within the printed report.
        output['workflow_report']={k:v for k,v in output['workflow_report'].items() if k!='response'}
        if not a.summary_only: output['state']=saved
        print(json.dumps(as_jsonable(output),ensure_ascii=False,indent=2),flush=True)
        if a.state_output:
            a.state_output.parent.mkdir(parents=True,exist_ok=True)
            a.state_output.write_text(json.dumps(as_jsonable(saved),ensure_ascii=False,indent=2),encoding='utf-8')
            emit('[STATE] 지정한 로컬 파일에 MainState 저장 완료 (민감정보 포함 가능)')
        return 0 if output['status'] in ('completed','partial','waiting_for_user','connection_check_completed') else 1
    except (EOFError,KeyboardInterrupt): print('\n실행을 중단했습니다.',file=sys.stderr);return 130
    except Exception as exc:
        safe_error(exc)
        if tracing: print('Langfuse 연결 오류 여부는 --no-langfuse로 구분할 수 있습니다.',file=sys.stderr)
        return 1
    finally:
        if tracing and graph is not None:
            try:
                from langfuse import get_client
                get_client().flush();emit('[LANGFUSE] flush 요청 완료 (서버 수신은 대시보드에서 확인)')
            except Exception as exc: print(f'[LANGFUSE] flush 오류: {type(exc).__name__}',file=sys.stderr)


if __name__=='__main__': raise SystemExit(main())
