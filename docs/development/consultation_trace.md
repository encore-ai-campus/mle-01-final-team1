# 일반 상담 실행 로그 (Local Consultation Trace)

기준: `main` `5afd489fe961b51946abaf06623542cb371aedbb`.

## 목적 및 적용 범위

`agent_test`는 골든셋 평가용이며, 이 모듈은 골든셋 없이 실제 일반 상담을 실행할 때 사용하는 별도 관측 기능이다. 프런트의 일반 채팅(POST 및 SSE), `invoke_consultation()`, `python -m agent.graph.cli` 전체 상담 CLI에 연결한다. 기존 `dev_evaluation` Excel/CSV, Langfuse, SSE 진행 이벤트, 평가 프로그램을 변경하거나 대체하지 않는다.

개별 전문 에이전트를 직접 실행하는 독립 콘솔, `get_workflow().invoke()`를 직접 호출하는 사용자 작성 스크립트, 별도의 승인 API 및 DB 쿼리 내부까지 자동 추적하는 패치는 아니다. 일반 상담 API 내부의 입력 확인 단계 및 최종 API 반환은 기록한다. 입력 확인용 Profile 포트와 그래프 내부의 요청별 포트는 별도로 관찰한다. 상담 후 별도 저장 제안·실제 DB 커밋 내부는 API 응답 상태로만 확인할 수 있다.

## 설정

일반 백엔드 환경 파일 `backend/.env`에 다음 설정을 추가한다. 기존 환경 파일은 덮어쓰지 않는다. 서버를 재시작한다.

```dotenv
APP_ENV=development
CONSULTATION_TRACE_LEVEL=detail
CONSULTATION_TRACE_CONSOLE=true
```

- `summary` (development 기본값): 구조, 호출 순서, 반환 상태, 알려진 필드명, 개수 및 시간 중심. 임의 문자열과 금융 금액을 기록하지 않는다. 내부 ID는 비교용 참조로 변환한다.
- `detail`: 실제 구조화 입력, 반환, 계획, 검색 조건, 조회 후보, 계산 결과, 근거 및 일부 상담 문장/재무정보가 포함된다. **합성 테스트 계정/가상 프로필에서만 사용한다.** 민감 키 및 흔한 토큰·식별정보 형식을 제거하지만 완전한 익명화가 아니다. 사용자 이름, 특수 형식 계좌번호, 자유서술의 민감한 정보 등이 남을 수 있다.
- `off`: 신규 추적만 중지한다. 기존 개발 모드 Excel 및 Langfuse 설정은 각각의 원래 정책을 따른다.
- `APP_ENV`가 development가 아닌 경우(미설정 포함), 새 추적은 무조건 비활성이다. 알 수 없는 로그 레벨 역시 비활성으로 처리한다.
- `CONSULTATION_TRACE_CONSOLE=true`이면 stderr에 민감한 값 없이 이벤트명/입력·반환·오류/소요시간 및 경로를 표시한다. 기본 false. CLI `--quiet`로 기존 출력을 줄일 때 신규 콘솔 추적도 끄려면 이 값을 false로 설정한다. JSON stdout을 오염시키지 않는다.

## 실행

웹에서 기존 방식으로 로그인하고 가상 프로필로 상담하면 된다. `agent_test.run`은 실행할 필요가 없다. 터미널 전체 상담도 지원한다.

```powershell
cd backend
$env:APP_ENV = "development"
$env:CONSULTATION_TRACE_LEVEL = "detail"
$env:CONSULTATION_TRACE_CONSOLE = "true"
uv run python -m agent.graph.cli --question "월 50만 원씩 2년간 적금에 넣을 때 기본금리가 높은 상품을 추천해 줘" --summary-only
```

CLI는 실제 LLM/DB 비용과 프로젝트 설정이 필요하다. 추적 기능 자체는 LLM, Neo4j, PostgreSQL을 추가 호출하지 않는다.

## 저장 위치

```text
backend/logs/
├── dev_evaluation/              # 기존 Excel/CSV 로그 유지
└── consultation_trace/
    └── YYYY-MM-DD/               # KST
        └── HHMMSS_trace_<unique>/
            ├── trace.jsonl       # AI/프로그램 분석용
            └── trace.md          # 사람용, VS Code Markdown 미리보기
```

웹은 HTTP 상담 요청당 하나의 디렉터리를 생성한다. 그래프가 호출되는 경우 같은 디렉터리 안에 그래프 및 하위 이벤트를 기록한다. 입력 확인만 수행한 요청도 자체 로그를 가진다. 터미널 및 단독 `invoke_consultation`은 각 실행당 하나를 생성한다. `consultation_ref`/`turn_ref`는 서버 상담/턴 ID에서 만든 참조이며 인증 사용자 ID는 기록하지 않는다. 기존 `/backend/logs/` ignore 규칙이 적용되므로 추가 `.gitignore` 수정이 필요하지 않다.

## 관측 경계

| 이벤트 | 관측 내용 |
|---|---|
| `api.chat` | 인증 정보를 제외한 요청의 선택 필드, 실제 API 반환의 답변/후보/상태/실행 요약. 입력 확인만 반환한 경우도 포함 |
| `graph.invoke` | 실제 그래프 입력의 관련 State 및 그래프 반환 요약. 일반 API/CLI 모두 같은 단일 실행 |
| `node.supervisor`, `supervisor.step` | 실제 Supervisor 입력·반환 계획, 공개된 구조화 판단/도구 관찰/노드 이동 콜백. 내부 비공개 추론 및 원본 모델 프롬프트는 수집하지 않음 |
| `port.profile_agent`, `port.get_profile_fields`, `port.get_profile_change_snapshot` | 실제 Profile 준비/조회 요청과 반환 |
| `port.retrieve_memory`, `port.load_memory_context`, `port.load_advice_snapshot` | 실제 인증 범위에 바인딩된 기억/이전 답변 조회 요청과 반환 |
| `node.task_runner` | 실제 task_runner 경계에 들어온 에이전트 작업 입력과 검증 후 반환(outbox). 예산/계약 문제로 본체 호출 이전에 실패할 수도 있음 |
| `search.plan`, `search.retrieve`, `search.select` | 검색기의 자체 계획기/조회기/선택기 실제 호출 입력과 반환. 해당 단계가 실행되지 않으면 로그도 없음 |
| Fund의 `node.task_runner` | 계산 입력과 반환된 calculations/metrics/provenance/누락 필드. 도구 개별 실행 시각이나 실제 LLM 내부 호출은 재구성하지 않음 |
| `node.collector`, `node.plan_validator`, `node.dispatcher` 등 | 기존 state_delta.summarize 재사용. 필드 변경, 작업 상태, acceptance 결과, 재계획 등 |
| `node.final_advice_stage`, `node.output_guard`, `node.safe_fallback`, `node.renderer` | 선행 결과, 답변 초안/최종 참조, 근거 수락 및 렌더링 상태. 실제 호출된 노드만 기록 |
| `trace.finish` | 실제 상위 실행의 종료 상태, 시간, 제한 때문에 기록하지 못한 이벤트 개수 |

병렬 작업은 기록 순서(`seq`)와 실제 호출의 짝(`span_id`)을 구분하고, `parent_span_id`와 task 정보로 상위/하위 연결을 확인한다. `phase=return`은 호출에서 반환되었다는 의미이며 금융 업무의 성공과 동일하지 않다. 실제 업무 상태는 `data.status`, `agent_outbox`, `workflow_report`, 최종 API 응답에서 확인한다. `supervisor.step`은 기존 콜백의 구조화 출력, Fund 계산 이력은 실제 반환 기록이다. 비관찰 내부 추론은 생성하지 않는다. 검색기가 예외를 잡고 실패 반환을 만드는 경우 상위 반환에서도 해당 실패를 확인할 수 있다.

JSONL 예시(설명용):

```json
{"schema_version":"consultation.trace.v1","seq":7,"trace_id":"trace_example","source":"web_chat","level":"detail","event":"search.select","phase":"return","span_id":"span_example","parent_span_id":"span_task","duration_ms":120.5,"task":{"agent":"product","task_id":"product_search","run_id":"run_example"},"data":{"mode":"recommendations","selected":[{"source_id":"PRODUCT-A"}]},"truncated":false,"redacted":false}
```

필요한 데이터만 제한적으로 직렬화한다. 이벤트당 약 48KiB, 실행당 최대 512개 이벤트 및 JSONL 약 4MiB의 상한, 문자열/배열/깊이/노드 수 제한이 있다. 과대 데이터는 축약된 실제 입력/출력 또는 구조적 요약으로 대체하고 `truncated`를 표시한다. 파일 수의 자동 삭제는 하지 않는다. 중요한 실행 기록은 로컬에서 안전하게 관리하고 필요 없는 기록은 삭제한다. 개별 이벤트를 즉시 flush하므로 정상 종료 전에도 확인할 수 있다(강제 종료 시 마지막 기록 손실 가능). 파일 시스템 장애는 업무 호출 실패와 분리하며 일부 로그가 남지 않을 수 있다. 상세 직렬화 및 로컬 I/O는 개발 환경에 소량의 추가 비용을 발생시킨다.

## 설치 및 검증

패치 ZIP은 새로운 로그 모듈·테스트·이 문서와 설치 스크립트를 포함한다. 정확히 기준 main에서 수정할 4개 파일의 Git blob 해시 및 변경 앵커를 검증한 후 작은 연결 변경만 수행한다. 원격 Git 쓰기, 브랜치, 패키지 추가, CI 변경은 없다. 로컬 코드가 기준과 다르면 수정하지 않고 중단한다. 변경 파일은 다음 네 개다.

- `backend/agent/graph/runtime.py`: 실제 그래프 호출/요청별 Supervisor·검색기 연결
- `backend/agent/graph/observability.py`: 이미 존재하는 노드 관측 래퍼에 로컬 기록 추가
- `backend/agent/graph/cli.py`: 기존 단일 stream 실행에 로컬 추적 연결
- `backend/api/chat.py`: 공통 웹 상담 함수의 API 입력/반환 및 입력 확인 포트 연결

새 `backend/agent/dev_evaluation/local_trace.py`가 로깅을 담당한다. 검색, 계산, 프로필, 메모리, Supervisor 및 Final Advice 본체, LangGraph 노드/엣지, State 스키마, 저장 승인/권한, 기존 골든셋 및 채점 로직은 수정하지 않는다.

```powershell
python .\apply_consultation_trace.py --repo . --check
python .\apply_consultation_trace.py --repo .
git diff --check
cd backend
uv run python -m pytest -q tests/test_local_consultation_trace.py
```

설치 스크립트 경로는 압축을 해제한 실제 경로에 맞춘다. 적용하기 전에 로컬 변경 사항을 확인한다. 새 모듈의 오프라인 테스트는 실제 서비스 호출 없이 순서, 호출 횟수/결과 보존, 요청/스레드 격리, 마스킹, 상한, 장애 시 계속 실행 등을 확인한다. 저장소 전체 통합 및 실 DB/LLM 테스트를 대신하지 않는다. 실제 웹에서 합성 질문, 추가 질문, 일반 설명, 금융상품/정책 검색, 계산을 각각 실행하여 기존 응답과 새 JSONL/Markdown을 함께 확인한다. `APP_ENV=production` 또는 `CONSULTATION_TRACE_LEVEL=off`에서는 새 폴더가 생성되지 않는지 확인한다.
