# 일반 상담 Langfuse 추적 확장

기준: main `c90de8074a09377bb55bd56ad21ca81323c330c6` (PR #100 로그 개선 병합). 기존 일반 상담 로그, 평가 로그, Windows 호환 수정과 운영 에이전트를 보존한다.

## 활성화: 기존 환경변수만 사용

새로운 환경변수를 추가하지 않는다. 이미 사용 중인 `backend/.env`의 설정이 다음과 같으면 백엔드 재시작 후 일반 상담의 구조화 I/O가 자동으로 표시된다.

```dotenv
APP_ENV=development
LANGFUSE_ENABLED=true
```

기존 Langfuse 키, URL, tracing environment를 그대로 사용한다. 이전 제안의 `LANGFUSE_CONSULTATION_IO_ENABLED`는 삭제된 설정이며, 더 이상 읽지 않는다. 실제 `.env`와 `.env.example`을 변경하지 않는다.

- `APP_ENV=development` + `LANGFUSE_ENABLED=true`: 신규 Cloud I/O 자동 활성화. 운영 환경에서는 신규 구조화 I/O를 전송하지 않는다. 기존 Langfuse 동작은 그대로다.
- `LANGFUSE_ENABLED=false`: 신규 Cloud I/O 비활성화. 로컬 기록의 기존 정책은 유지한다.
- 기존 `CONSULTATION_TRACE_LEVEL`은 로컬 파일 수준만 결정한다. 미설정 시 `summary`, `off`인 경우 로컬 파일을 쓰지 않더라도 Cloud I/O는 독립적으로 동작한다. `detail`은 가상 개발 프로필에서만 사용한다. 어떤 로컬 수준도 Cloud의 데이터 허용 범위를 확장하지 않는다.
- 기존 `CONSULTATION_TRACE_CONSOLE`은 로컬 로그 터미널 표시만 제어한다. 별도 설정 없이 기본값을 사용해도 된다.

## 화면의 계층과 의미

실제로 호출된 작업만 보인다. 호출이 생략되거나 재계획이 발생하면 트리가 달라진다. 아래는 예시이며, 기존 callback/LLM span이 추가로 표시될 수 있다.

```text
consultation.web (CLI: consultation.graph)
  consultation.graph
    node.entry / node.context_loader
    agent.supervisor
      profile.prepare / profile.read_fields
      memory.prefetch / memory.retrieve
      supervisor.step.*
    node.plan_validator / node.dispatcher
    agent.product
      search.plan / search.retrieve / search.select
    agent.policy
      search.plan / search.retrieve / search.select
    agent.fund
    node.collector
    agent.final_advice
    node.output_guard / node.renderer
```

API 호출 한 건 단위로 새 계층을 만들고, 실제 병렬 호출은 전달된 Trace context로 같은 Trace에 연결한다. LangGraph/LLM 기존 callback은 재사용하고 새 LLM/DB 호출을 하지 않는다. `supervisor.step.*`은 실제 구조화 callback을 관찰한 시점이며 전체 내부 단계 소요 시간을 뜻하지 않는다. Fund 하위 개별 계산 호출은 별도 Span으로 가장하지 않고 반환된 `calculations`, `parameters`, `metrics`, 상태 등에서 확인한다.

각 신규 Span의 Input/Output에는 관찰한 실제 요청 및 반환을 구조 투영한 JSON이 표시된다. 필드 경로, 종류, 목록/매핑의 개수, 허용된 상태·분류·제한된 운영 카운터를 보여 준다. 예: `$.agent_outbox[0].status`, `$.agent_outbox[0].data.candidates`. 금액·금리 값·상품명·질문/답변 원문·기억 내용·개인정보·인증정보는 외부로 보내지 않는다. 동적 키는 제한된 로컬 위치로 표현하고 실제 식별자를 복사하지 않는다. 원래 SDK의 원문 I/O 삭제 정책과 상태 타임라인/토큰/비용 허용 규칙을 유지한다. 신규 전송용 메타데이터는 허용된 경로와 값만 다시 재구성한 뒤 native I/O로 변환한다.

로컬 기록도 활성화되어 파일이 정상 생성된 경우 `local_trace_id`와 `local_span_id` 메타데이터로 `backend/logs/consultation_trace/.../trace.jsonl`의 같은 실행/호출을 찾는다. Cloud-only 실행은 대응 로컬 파일이 없다. point callback에는 대응 local_span_id가 없을 수 있다. 실제 값이 필요한 경우 로컬 detail 파일을 확인한다. `truncated` 및 최상위 Output의 `dropped_spans`는 수집 제한을 뜻한다. 새 추적은 최대 256 Span/요청 및 128 필드/입출력으로 제한된다. 로그 생성 실패나 SDK 실패는 기존 상담 결과/예외를 변경하지 않는다. 로컬 저장소 생성에 실패해도 Cloud I/O는 가능한 경우 독립적으로 유지한다. 반대로 Cloud I/O 오류가 로컬 기록을 중단하지 않는다. SDK의 기존 비동기 전송을 사용하고 요청마다 flush/대기를 하지 않는다. 전송 지연/종료/SDK 오류 등으로 일부 또는 전부가 누락될 수 있다.

## 검증 및 운영

```powershell
cd backend
uv run --no-sync python -m pytest -q tests/test_consultation_io.py tests/test_local_consultation_trace.py tests/test_consultation_observability.py tests/test_workflow_input.py
```

백엔드 pytest에서는 신규 Cloud I/O 클라이언트 경계만 기본적으로 차단한다(환경변수 변경 없음). 신규 테스트는 가짜 SDK를 명시적으로 주입하며 실제 네트워크를 사용하지 않는다. 설치된 SDK의 마스킹 타입 및 실제 LangGraph 병렬 config 전파에 대한 테스트도 포함한다. 기존 Langfuse 관측 정책은 별도로 변경하지 않는다. `agent_test`의 독립 평가 루틴에 신규 cloud 호출을 추가하지 않는다. 실제 서버에 HTTP를 보내는 live E2E는 서버 입장에서는 일반 요청이므로 기능이 활성화되어 있으면 추적될 수 있다. E2E 서버의 모든 Langfuse 기록을 끄려면 기존 `LANGFUSE_ENABLED=false`를 사용한다.

정상적인 상담 1회를 실행한 뒤 Langfuse Trace의 계층과 각 Span의 Input/Output을 확인한다. 실제 Cloud 전송 확인은 사용자 환경에서 필요하다. 비정상 시 로그를 확인하고 기존 `LANGFUSE_ENABLED=false`로 Langfuse 전송을 비활성화할 수 있다. 신규 기능만 끄는 별도 환경변수는 의도적으로 두지 않았다. 기록 파일의 Git ignore는 기존 `/backend/logs/` 규칙 그대로 사용한다. CI/CD, 운영 에이전트 판단, State/graph edge, 의존성 lock, `.env.example`은 변경하지 않는다.
