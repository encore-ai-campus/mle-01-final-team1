# Supervisor 안정화 v34 — Adaptive Execution

기준: 기존 Supervisor v33, MainState/Decision/Execution Plan 및 Product, Policy, Fund, Evidence, Reflection, Final Advice 계약. 이 문서는 이전 설계안에서 실행 경로와 운영 한도에 관한 변경 사항을 우선 적용하며, 기존 금융 검증 및 프로필 변경 승인 규칙은 그대로 유지한다.

## 1. 목적

단순 질문의 불필요한 LLM 호출과 복합 상담의 반복 조회/판단을 줄인다. Supervisor의 최종 계획 승인, 출처 검증, 시나리오 격리 및 부분 실패 처리라는 기존 책임을 유지한다. LLM을 분류 목적으로 항상 한 번 더 호출하는 설계는 피한다.

## 2. 실행 경로

```mermaid
flowchart TD
    A[인증된 요청 + 대화 맥락] --> S[Adaptive Supervisor]
    S --> Q{안전한 최초 질문인가?}
    Q -->|명시적 공시 금리순 조회| F[정형 Decision 생성]
    Q -->|명시적 일반 개념 질문| D[compose Decision]
    Q -->|기타·후속·복합 질문| C[선택적 읽기 전용 Context Decision]
    C --> B[Profile 및 Memory 필요 항목 조회]
    B --> P[기존 Supervisor Planner]
    F --> V[기존 계획 검증]
    P --> V
    D --> J[일반 답변 생성]
    V --> T[기존 DAG 실행 및 Collector]
    T --> E[Evidence 및 조건부 Reflection]
    E --> R[정형 응답 또는 Final Advice]
    J --> O[Output Guard]
    R --> O
    O --> U[Renderer 및 Chat API]
```

| 경로 | 조건 | 동작 |
|---|---|---|
| public_rate | 최초 단독 질문 전체가 허용된 정형 문법과 일치 | 기존 submit_plan 계약 생성, Product 조건 검색 및 정렬, 검증된 근거 기반 응답 템플릿 |
| direct | 최초 단독 질문이 지원하는 일반 개념 문법과 일치 | 기존 compose 계약으로 일반 설명 생성 |
| advanced | 나머지 모든 질문 및 계약 오류 복구 | 기존 Supervisor 판단·계획·검증 및 전문 Agent 실행 |

`public_rate`는 예금/적금, 기본/최고 금리의 내림차순, 최대 세 후보, 지원 기간 표현으로 범위를 제한한다. 일부 질문은 표현 차이만으로 advanced에 진입할 수 있다. 개인별 가입 자격, 청년 지원금, 우대조건 제한, 대출, 부정문, 기존 상품 해지, 복합 요청 및 후속 질문은 정형 경로가 아니다. 단순 금융 계산도 초기 버전에서는 기존 Fund 경로를 유지한다.

정형 Decision도 기존 Supervisor 계약 및 Plan/Finalize를 통과한다. 검증에 실패하여 추가 판단이 필요하면 advanced로 승격한다. 조회 결과의 실제 금리 옵션, 수치, 원본 참조를 유지하고 개인 가입 자격과 우대금리 적용을 확정하지 않는다. 구조화 답변은 기존 Advice Builder와 Output Guard를 통과하며, 조건을 충족하지 못하면 기존 Final Advice로 전환한다. 검증되지 않은 후보를 표시하기 위해 검수 규칙을 완화하지 않는다.

## 3. 복합 상담의 Context Decision

`SUPERVISOR_DECISION_MODEL`이 지정되면 읽기 전용 사전 판단을 사용할 수 있다. 미확보 프로필 필드(기존 허용 목록, 최대 12개)와 짧은 기억 검색어만 출력한다. 저장, 승인, 가상 시나리오 결정, 에이전트 실행 명령은 허용하지 않는다.

- Profile 필드를 모아 기존 inspect 포트에 전달한다.
- Profile/Memory의 독립적인 읽기 요청은 최대 2개 스레드로 병렬 조회한다. 동일 작업을 임의 중복 실행하지 않는다.
- 기존 인증 사용자에 바인딩된 포트와 snapshot 검사를 유지한다.
- 모델 출력 오류나 미설정 시 기존 초기화 및 Planner 경로를 사용한다. 별도 모델을 설정하지 않으면 분류 호출이 추가되지 않는다.
- 기존 실행계획이 있는 재계획 과정에서는 Context Decision을 다시 실행하지 않는다.

기존 Planner가 최종 DAG/시나리오를 작성한다. 이미 성공한 작업은 기존 실행계획 계약에 따라 유지하고 필요한 작업만 재계획한다. 현 버전에서는 기존 Wave 장벽과 DAG를 유지한다. 분기 간 공통 사실 조회 자동 병합이나 Fund 도구 계획의 시나리오 간 자동 공유는 별도 설계 및 검증이 필요하여 도입하지 않았다.

## 4. 실행 예산과 모델 설정

`invoke_consultation()`으로 실행하면 요청마다 별도 ExecutionBudget을 생성한다. 병렬 Agent 간 잠금으로 LLM 호출 예약을 공유하며, 실패 후 내부 재호출도 예약 횟수에 포함한다. 요청용 Supervisor와 인증 포트를 전역 캐싱하지 않는다. 공유하는 것은 컴파일된 그래프다.

| 설정 | 기본값 |
|---|---:|
| CONSULTATION_SOFT_DEADLINE_SECONDS | 60 |
| CONSULTATION_MAX_LLM_CALLS | 18 |
| CONSULTATION_MAX_CONCURRENCY | 4 |
| SUPERVISOR_MAX_REASON_CALLS | 8 |
| SUPERVISOR_MAX_TOOL_CALLS | 4 |

역할별 timeout 기본값은 Decision 10초, Planner 45초, Search Selector 25초, Fund 30초, Reflection 25초, Final Advice 35초다. 실제 사용 가능한 모델 ID를 환경변수에 지정한다. 지정하지 않은 역할은 기존 `OPENAI_MODEL`을 사용하며, Context Decision은 미설정 시 생략한다. reasoning effort는 해당 모델이 지원하는 경우에만 명시적으로 설정한다.

시간 한도는 **soft deadline**이다. 변경된 Responses API 어댑터의 개별 요청 timeout을 남은 시간으로 제한하고 새로운 호출을 거절한다. 이미 실행 중인 스레드, DB 쿼리, 독립 Profile 서비스의 모델 호출, 임베딩 호출을 강제 중단하거나 전부 집계하는 hard deadline은 아니다.

일시적인 연결/인증 오류, 한도 초과, 검색기 계약 오류 등은 무의미한 전체 재계획을 피한다. 검토 가능한 입력/계획 오류 및 정보 부족은 기존 검증 계약에 따른 처리 대상으로 남긴다. 기존 Evidence/Reflection, Output Guard, safe fallback을 유지한다. 검증된 결과가 없으면 성공으로 위장하지 않는다.

## 5. 책임 경계와 관측

- MainState 스키마, Profile/Memory 서비스 내부 구현, Neo4j 스키마 및 검색기, Fund 계산 로직은 변경하지 않는다.
- 기존 Langfuse 콜백 연결을 보존한다. 추가로 요청의 route, 호출 횟수, 경과 시간, 구간별 운영 이벤트를 반환한다. 프롬프트, 원시 State, 인증 정보는 운영 이벤트에 저장하지 않는다.
- 기존 개발용 `get_workflow().invoke()`도 유지된다. 새 운영 정책을 확인하려면 `invoke_consultation()`을 사용한다. 기존 테스트의 주입형 Supervisor는 기존 실행 방식으로 유지한다.

## 6. 검증 및 출시 기준

독립 테스트는 정확 일치 및 위험 표현 배제, 첫 질문만 경량화, 읽기 전용 모델 계약, 병렬 호출 예산, 제한 시간, 세션 격리를 검사한다. 전체 LangGraph 회귀 테스트 및 실제 검색 결과의 금리·기간·후보수 비교, 복합 시나리오의 원본 대비 동일성, 실제 p50/p95 측정이 추가로 필요하다. 경량 경로를 확대하기 전에 동등성 검증을 수행한다.

목표: 정확한 공시 금리 조회는 정상 조건에서 모델 호출 없이 처리하고, 일반 개념 질문은 답변 생성에만 모델을 사용한다. 복합 질문은 실제 필요한 조회 및 검증을 줄이지 않되 중복된 모델 호출과 조회를 최소화한다. 이는 설계 목표이며 측정 결과가 아니다.
