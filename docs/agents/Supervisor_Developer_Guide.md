# Supervisor 개발 및 연동 가이드

> **기준:** 2026-12-08 · 기존 main 기반 최소 입력 계약 및 선택 프로필 조회 보완
>
> **기준 원본:** [GitHub main `dc145bb0`](https://github.com/encore-ai-campus/mle-01-final-team1/tree/dc145bb09e2717934a69aa15d85a377fed2bc2d3) · PR #85의 첫 상담 입력 확인 및 진행 표시 유지
>
> **정본:** `docs/agents/Supervisor_Developer_Guide.md`. 기존 Supervisor 내부 README와 v30~v34의 현재 적용 계약을 이 문서로 통합한다. 각 템플릿 폴더의 `TEMPLATES.md`는 코드와 함께 유지하는 개발자용 상세 카탈로그이며 실행 설정 파일은 아니다. 과거 패치의 적용 방법이나 수치는 현행 기준으로 사용하지 않는다.
>
> **검증 범위:** 원본 Git 객체 일치와 패키지 검사, Python 구문 및 독립 테스트를 확인한다. 실제 애플리케이션 전체 회귀와 운영 DB·LLM·웹 통합은 로컬에서 별도로 확인해야 한다.

## 1. 목적과 책임

Supervisor는 사용자의 상담 목적을 파악하고 필요한 정보를 확보한 뒤, 기존 전문 Agent에 전달할 **시나리오별 작업 명령과 실행 의존성(DAG)**을 준비하는 제어 계층이다. 기존처럼 모든 상담에서 LLM이 처음부터 계획을 작성하게 하지 않고, 검증된 상담 유형은 사전 정의된 시나리오 및 노드 연결 템플릿을 활용한다.

설계 원칙은 다음과 같다.

- 단순 질문은 불필요한 프로필·메모리 조회, 상품·정책 검색을 생략한다.
- 개인화 상담은 필요한 Profile/Memory 조회를 병렬 처리하고, 이미 확인된 값과 실제 필수 누락을 구분한다.
- 경제적 대안을 비교할 때만 독립 시나리오를 생성한다. 상품 후보, 여러 금융 목표, 상호보완적 작업을 경제적 대안과 혼동하지 않는다.
- 노드 연결은 전문 Agent의 작업 목적, 입력 범위, 선행 결과, 실행 순서를 구조화한다. 금융계산은 Fund의 검증된 도구가 담당한다.
- 템플릿은 질문·답변·금융상품·금리·지원금의 고정 정답이 아니다. 실제 입력 및 검증된 근거를 사용한다.
- 직접 계획 발행에 필요한 검증을 통과하지 못하면 기존 제한된 LLM 계획 경로로 전환한다. 승인·재계획·이전 상담 복원 등 안전성이 중요한 기존 경로를 보존한다.

| 구성 | 책임 |
|---|---|
| Supervisor | 의도 분류, 정보 요구사항, 템플릿 선택 및 작업 계획, 추가 질문, 예외 판단 |
| Profile | 사용자 필드 조회·검증·추출, 실제 프로필 변경 후보 준비 |
| Memory | 이전 상담, 사용자 선호 및 결정 등 맥락 조회 |
| Product | 금융상품 검색 및 공시·가입 조건 확인 |
| Policy | 정책 검색 및 신청·수혜 조건 확인 |
| Fund | 사용자 입력·검증된 참조에 근거한 재무계산 |
| 상위 Validator / Dispatcher / Collector | 계획 검증, 작업별 독립 실행 및 최신 결과 수집 |
| Evidence / Reflection / Final Advice | 근거·결과 검증, 전략 비교 및 최종 답변 종합 |

### 1.1 Supervisor와 전문 Agent의 권한 경계

Supervisor는 **무엇을, 누가, 어떤 순서로** 할지만 정한다. **어떻게 검색·계산할지**는 담당 전문 Agent가 스스로 계획·실행·복구한다.

| Supervisor 담당 | Supervisor 금지 (전문 Agent 소유) |
|---|---|
| 의도 분류, 작업 목적(`mode`), 시나리오·의존성, 예산 | 검색어(`semantic_query`) 생성, 검색 전략(`retrieval`), 검색기 선택 |
| 사용자가 명시한 조건의 구조화(상품 종류, 명시 필터·정렬·개수, 물은 항목) | 대상명 해석(기관명/상품명 분리, 표기 정규화), 추가 조회 항목 |
| 검증된 ID 전달(실제 holding/liability/enrollment, 선행 결과 참조) | 계산 도구·방법 선택, 전문 Agent 내부 실패 진단과 재검색 |

이 경계는 코드 계약으로 강제한다.

- `agent/contracts/search_spec.py::delegate_spec()`: Supervisor의 모든 product/policy 명령은 `normalize_plan()`에서 위임형 요청(`planning: "agent"`)으로 정규화된다. `semantic_query`·`retrieval`은 읽지 않고 제거하며, 남은 조건만 검증한다. Supervisor LLM 스키마(`llm/schema_constraints.py`)에도 두 필드가 없다.
- `SearchAgent`(`node_agents/search/engine.py`): 위임형 요청을 받으면 `plan()` → 실행 → 결과 검토 → 대상을 찾지 못하면(`no_match`, 사실 미완결) 결과를 피드백으로 **1회만** 재계획(`run_planned`)한다. 계획기는 단독 콘솔과 같은 `search/planner.py::AutoPlanner`이며, 모델이 없으면 결정적 기본 계획(`basic_plan`)을 쓴다. 정확한 검증 ID 사실 조회는 계획 없이 그대로 실행한다.
- `merge_delegated()` / `executed_for()`: 에이전트 계획은 요청의 mode·상품 종류·검증 ID·필터·정렬·개수·요청 항목을 보존해야 한다. Collector(`validate_candidate_output`)는 결과의 `search_meta.executed_spec`이 전달 조건을 보존했는지 재검사한다. `search_meta.plan_source`(`request`/`agent_model`/`agent_rules`/`agent_recovery`)로 계획 출처를 관측한다.
- Fund: Supervisor는 작업 목적(서버 마커)과 사용자 원문 인용만 전달한다. `calculation_contract.tool_hint`는 진단용이며, 실제 도구 호출 구성은 Fund 런타임(`fund_agent/runtime/agent.py`)이 결정한다.

단독 실행(`financial_product_agent_main.py`, `policy_agent_main.py` 콘솔)과 운영(Supervisor 경유)은 같은 `SearchAgent.plan()`/`run_planned()`을 사용하므로 같은 질문·같은 계획기에서 같은 검색 요청을 만든다(`tests/test_info_templates_and_delegation.py`).

Supervisor가 금융상품 가입이나 해지, 대출 실행, 실제 프로필 저장을 직접 수행하지 않는다. 새 템플릿도 기존 MainGraph의 공개 실행 계약을 사용하며, 별도의 운영 그래프나 새로운 MainState 최상위 필드를 만들지 않는다.

## 2. 적용 및 실행

### 2.1 완전 교체본 생성

`supervisor_full_builder.zip`은 완성 폴더 자체가 아니라 원본 Git 객체와 신규 코드로 완전 교체용 ZIP을 생성하는 키트다. 기존 작업 폴더에서 파일을 복사하거나 병합하지 않는다. 기준 커밋의 원본 45개 파일은 Git blob SHA와 크기로, 신규 payload는 SHA256으로 검증한다.

프로젝트 루트에서 기존 backend 가상환경을 사용하는 PowerShell 예시:

```powershell
$downloads = Join-Path $env:USERPROFILE 'Downloads'
$builder = Join-Path $downloads 'supervisor_full_builder'
Expand-Archive -LiteralPath (Join-Path $downloads 'supervisor_full_builder.zip') `
    -DestinationPath $builder -Force
& .\backend\.venv\Scripts\python.exe (Join-Path $builder 'build_supervisor.py') --repo . --fetch
```

기준 커밋이 로컬에 없을 때만 `--fetch`가 `git fetch origin main`을 수행한다. 브랜치 전환·커밋·리셋·기존 작업 폴더 삭제는 하지 않는다. 기존 ZIP과 출력 경로가 충돌하면 중단하며 `--output`으로 다른 경로를 선택할 수 있다. 의도적으로 출력 ZIP을 교체하는 경우에만 `--force`를 사용한다.

생성 성공 후 Downloads의 `supervisor_full.zip`을 확인한다. ZIP에는 `supervisor/` 하나가 들어 있다. `BUILD_MANIFEST.json`의 `source_commit`, 파일 해시, `stage_test_status: passed`를 확인한다. 기존 supervisor 작업 폴더에 직접 수정한 내용은 자동으로 포함되지 않으므로 교체 전 팀원 변경과 로컬 diff를 확인해야 한다.

### 2.2 완전 교체 절차

1. 백엔드 실행을 종료한다.
2. 기존 `backend/agent/supervisor/`를 저장소 외부에 백업한다.
3. 완성 ZIP을 별도 위치에 풀고 그 안의 `supervisor/` 폴더를 확인한다.
4. 기존 폴더를 제거한 뒤 새 `supervisor/`를 `backend/agent/` 아래에 넣는다. 기존 파일과 병합하지 않는다.
5. 이 문서를 프로젝트의 `docs/agents/Supervisor_Developer_Guide.md`로 저장한다.
6. 12절의 테스트를 실행하고 문제가 있으면 백업한 기존 폴더로 원복한다.

`supervisor.zip`이라는 이전 덮어쓰기용 ZIP을 완전 교체본으로 사용하면 안 된다. 이 가이드의 완전 교체 대상은 빌더 검사를 통과한 `supervisor_full.zip`이다. `supervisor` 밖의 Profile, Memory, Product, Policy, Fund, 공용 State, API, DB 등은 현재 프로젝트의 구현을 계속 사용한다.

### 2.3 실행 환경과 CLI

기존 Python 가상환경과 프로젝트 의존성을 사용한다. 실제 계획 모드 및 선택적 LLM 분류에 필요한 키와 모델은 기존 `backend/.env` 또는 환경변수에서 읽는다. 키를 문서·코드·Git에 저장하지 않는다. `OPENAI_MODEL`은 기존 API 계약과 호환되고 접근 권한이 있는 모델을 사용한다.

```powershell
# 저장소 루트에서 실행 (가상환경이 활성화된 상태)
python backend/agent/supervisor/supervisor_main.py --list
python backend/agent/supervisor/supervisor_main.py --describe contract_switch
python backend/agent/supervisor/supervisor_main.py --preview
python backend/agent/supervisor/supervisor_main.py --preview --validate-repo
python backend/agent/supervisor/supervisor_main.py
```

| 방식 | 의미 |
|---|---|
| 기본 실행 또는 `--live-plan` | 기존 실제 Supervisor 계획 모드. 필요 시 실제 LLM 호출. 전문 Agent 실행이나 최종 상담 전체의 테스트는 아님 |
| `--preview` | 로컬 계획 미리보기. 기본적으로 LLM·실제 DB·검색·Fund 실행 없음 |
| `--preview --validate-repo` | 로컬 미리보기 + 현재 저장소의 실제 계약 검증기 적용 |
| `--preview --llm-select` | 모호한 질문에서 기존 모델을 이용한 템플릿 선택 허용. API 비용 발생 가능 |
| `--list`, `--describe ID`, `--catalog` | 코드에서 직접 생성하는 템플릿 목록 및 연결 상세. API 없음 |

일반 계획 실행에서는 API 키나 모델 설정 오류를 가짜 응답으로 대체하지 않는다. 직접 경로에서 계획용 모델 호출을 생략하더라도 기본 CLI 초기화는 기존 모델 설정을 요구할 수 있다.

미리보기 모드에서 `--question`, `--json`, `--output`, `--template`, `--state-file`을 사용할 수 있다. `--state-file`은 `profile`, `memory`, `facts`를 담은 테스트 fixture이며 운영 인증 State가 아니다. 대화형 입력에서는 `/new`, `/answer {질문ID: 값}`(유효 JSON), `/json`, `/templates`, `/describe ID`, `/quit`를 지원한다.

```powershell
python backend/agent/supervisor/supervisor_main.py --preview --question "5만원씩 3%에 1년 적금하면 얼마야?" --json --output plan.json
python backend/agent/supervisor/supervisor_main.py --catalog --output supervisor_templates.json
```

실제 계획 모드는 `--question`, `--state-file`(MainState JSON), `--memory-file`(로컬 MemoryWriteRequest 배열), `--advice-file`(이전 상담 스냅샷), `--output`, `--state-output`, `--quiet`, `--regression`을 기존대로 지원한다. 실제 계획 CLI의 `--question`은 새 turn을 초기화한다. 검증된 상담 재개는 서버에서 만든 State를 전달해야 하며 `--preview`의 가상 세션과 다르다.

## 3. 전체 구조

### 3.1 처리 흐름

```mermaid
flowchart TD
    A[사용자 질문 또는 검증된 추가 답변] --> B[TemplateSupervisor 초기 제어 및 의도 분류]
    B --> C{보호된 기존 경로인가}
    C -->|승인·기존 계획·이전 결과·비정형| R[기존 제한된 Reason 경로]
    C -->|신규·안전한 재개| D{엄격한 직접 경로}
    D -->|계산·공개 사실 조회| G[입력 검증 및 직접 결정]
    D -->|개인화·복합| P[Profile inspect]
    D -->|개인화·복합| M[Memory retrieve]
    P --> J[조회 결과·상담 Context 통합]
    M --> J
    J --> T[요구사항 검사·시나리오/노드 템플릿]
    G --> K{계획 직접 발행 가능 여부}
    T --> K
    K -->|필수 입력 부족| Q[ask_user 결정]
    K -->|안전한 계획| S[submit_plan 결정]
    K -->|모호·검증 실패| R
    R -->|도구 요청| U[Tools]
    U --> R
    R -->|계획| S
    R -->|질문·종합| F[Finalize]
    S --> V[Plan: 기존 정규화·검증]
    V --> F
    Q --> F
    F -->|제한적 복구| R
    F --> O[SupervisorOutcome]
    O -->|ask_user| W[상위 질문 UI 및 상태 보존]
    W --> A
    O -->|plan_validator| X[상위 Validator / Dispatcher]
    X --> Y[전문 Agent 작업 / Collector]
    Y --> Z[Evidence / Reflection / Final Advice]
    O -->|final_advice| Z
```

이 그림은 책임 및 가능 경로를 나타낸다. `flows.py`의 제어 노드 목록은 조건부 연결 명세이지, 독립적으로 실행되는 새 LangGraph가 아니다. 실제 내부 Graph의 `reason → tools / plan → finalize` 구조는 유지된다. 직접 경로에서는 초기 제어부가 안전한 Decision을 미리 설정하고 Reason이 이를 소비하므로 계획용 LLM 호출을 줄인다. `general`·`public_rate`는 기존 안전한 fast_decision 경계를 사용한다.

### 3.2 폴더 구성

```text
backend/agent/supervisor/
├── __init__.py / __main__.py
├── supervisor_main.py             # 공개 Supervisor 및 CLI 진입점
├── adaptive.py / contract_aware.py # 기존 운영 import 경로
├── runtime.py                     # 실제 계획 단독 실행
├── core/
│   ├── controller.py              # TemplateSupervisor, 우선 경로 결정
│   ├── executor.py                # 기존 노드 실행 본체
│   ├── adaptive_support.py         # 기존 적응형 판단·호출 한도
│   └── contract_support.py         # 기존 계약 인입 지원
├── scenario_planning/
│   ├── registry.py                # 경제적 분기 정의
│   ├── compiler.py                # 시나리오 상태 생성
│   └── TEMPLATES.md               # 분기 규칙과 비교 조건 참고표
├── node_planning/
│   ├── registry.py                # 상담 유형, 필수 입력, 조회 필드
│   ├── router.py                  # 의도 분류
│   ├── flows.py                   # 경로 유형, 제어 연결 명세
│   ├── commands.py                # TaskDraft, 작업 연결 매니페스트
│   ├── compiler.py                # 전문 작업 DAG 생성
│   ├── calculation_catalog.py     # 계산 전용 입력·도구 힌트
│   ├── lookup_catalog.py          # 공개 사실 조회 입력·필드
│   ├── catalog_view.py            # 코드 기반 상세 카탈로그
│   ├── TEMPLATES.md               # 연결 명령 및 예시 참고표(정보 요청 6종은 가이드 6.4절)
│   └── recipes/                   # control/savings/contracts/goals/
│                                  # calculations/lookups
├── context/
│   ├── collector.py               # 읽기/출처 통합(미리보기 지원)
│   ├── intake.py                  # 자연어 입력 해석(미리보기 지원)
│   └── requirements.py            # 정보 요구사항 검증(미리보기 지원)
├── nodes/
│   ├── context_load.py            # 운영 Profile/Memory 읽기
│   ├── calculation_gate.py        # 계산·추가 답변 직접 경로 검사
│   ├── template_gate.py           # 실제 계획 발행 조건 및 계약 검사
│   ├── scoped_template_gate.py    # 계약/목표 범위 검증
│   └── reason.py / tools.py / plan.py / finalize.py
├── planning/
│   ├── engine.py                  # 독립 계획 미리보기
│   ├── allocation.py              # 목표 배분 미리보기
│   └── adapter.py                 # 기존 계약 검증 연결
├── console/preview.py             # 미리보기·목록·상세 조회
├── tools/                         # 기존 Profile/Memory/Scenario 포트
├── llm/                           # 기존 API·프롬프트·구조화 스키마
├── testing/                       # 기존 평가셋·평가기·계약 테스트
├── tests/                         # 신규 계획 및 연동 회귀 테스트
├── examples/                      # JSON 예시 및 fixture
├── contracts.py / graph.py / state.py / state_policy.py
├── adaptive_decision.py / candidate_budget.py / clarification.py
├── supervisor_test.py
└── BUILD_MANIFEST.json
```

내부 문서 파일과 `__init__.py` 등의 세부 파일은 설명에서 일부 생략했다. 문서 삭제와 실행 코드 삭제는 구별한다. 기존 공개 클래스·함수의 import 경로는 보존한다. `Supervisor`, `AdaptiveSupervisor`, `ContractAwareSupervisor`는 새 `TemplateSupervisor`를 가리키며, 기존 실행 및 예외 처리 지원 클래스는 내부에서 재사용한다.

## 4. 상담 경로와 직접 발행 기준

등록된 41개 템플릿은 동일한 수준으로 자동 실행되지 않는다. `flow_for()`의 분류는 다음과 같다.

| 경로 | 개수 | 설명 |
|---|---:|---|
| `direct_if_validated` | 9 | 기존 안전한 빠른 판단 또는 필수 사실·범위 검증을 통과하면 직접 결정 |
| `fund_only_if_validated` | 10 | 전체 문장의 엄격한 계산 문법 및 입력 검증을 통과하면 Fund 작업만 발행 |
| `product_only_if_validated` | 1 | 명시된 상품명·허용 사실 필드의 공개 조회 |
| `policy_only_if_validated` | 1 | 명시된 정책명·허용 사실 필드의 공개 조회 |
| 정보 요청 (`product_only`/`policy_only`/`search_only_if_validated`) | 6 | 의미 분류 + 원문 근거 슬롯 검증을 통과한 단순 조회·검색·비교 (6.4절) |
| `recipe_guided` | 11 | 사전 연결 계획을 LLM에 제공하고 현재 사실 및 기존 계약으로 조정·검증 |
| `protected_adaptive` | 3 | 승인·이전 상담·비정형 처리의 기존 안전 경로 |
| **합계** | **41** | 직접 발행은 실제 게이트 통과 조건이며, 41종 모두의 무LLM 실행을 뜻하지 않음 |

직접 경로는 기존 승인 대기, 이미 발행한 실행계획·시나리오, 기존 실행/검수 결과, 과거 검증 답변 설명, 조건 정정 등 보호할 상태를 덮어쓰지 않는다. 일부 개인화 경로는 관련 Memory가 발견되면 기존 제한된 판단으로 넘긴다. 단순 적금·예금의 직접 계획은 검증된 `consultation_context.facts` 및 `guided_kind` 등을 이용한다. 미리보기에서 추출하거나 fixture로 보충한 값, 확인되지 않은 기억을 실제 실행의 권위 있는 데이터로 간주하지 않는다.

복합 경로의 직접 발행에는 다음과 같은 추가 제약이 있다.

- `multi_goal_planning`: 실제 사용자 원문에서 목표 금액·기한·월 예산이 확인된 원금 배분 요청에 한해 기존 Fund 도구(`allocate_goal_schedule`)를 연결한다. "원금 기준/배분만" 같은 명시 표현뿐 아니라 상품·금리·이자·투자·대출·정책을 언급하지 않은 "저축 계획/배분/로드맵" 요청도 같은 원금 배분으로 본다. 상품 추천까지 요청한 경우 예시 DAG를 참고하는 일반 계획을 사용한다.
- `maintain_and_add`: 기존 계약 유지 의사와 독립적인 신규 월 예산 및 추천 요청이 확인되면 신규 검색·후보별 Fund 계산을 발행할 수 있다. 기존 계약 만기금을 반드시 계산하는 경로는 아니다.
- `contract_switch`: 사용자 진술 적금의 슬롯이 확인되어야 한다. 전체 기간·경과 기간·월 납입액·약정금리는 원문 인용이어야 하고, 납입원금은 원문 인용 또는 파생 슬롯(월 납입액×경과 기간), 비교 기간은 원문 인용("앞으로 1년 뒤", "1년 뒤 기준/시점/총자산", "남은 1년") 또는 파생 슬롯(비교 시점을 말하지 않았을 때 기존 계약 만기까지 남은 기간; 작업 지시에 가정으로 명시)이다. 파생 슬롯은 모든 입력이 원문 인용일 때만 인정한다. 말한 비교 시점이 남은 기간과 다르면 파생값으로 바꾸지 않는다(`CONTRACT_FACTS_INCONSISTENT`). 이 조건과 함께 인증 조회에서 기존 계약이 미등록이거나, 보유 계약을 조회할 수 없거나(비로그인·조회 불가), 같은 이름의 등록 계약 1건이 진술한 조건과 충돌 없이 일치하는 경우 `scoped_template_gate.py`의 좁은 요건을 통과하면 직접 발행한다. 등록 계약과 조건이 충돌하거나 후보가 여럿인 경우는 기존 계약 검증 경로를 따른다. 템플릿을 적용하지 못한 이유는 `workflow_report.template_gate`(`decision`=`direct`/`guided`, `reason` 코드)와 `contract_intake` 상태로 남으며, 개발 평가 export의 "실패/추가 확인 원인"에 표시된다. `early_terms` 사실 조회가 비어도 전환 계산은 진행한다. 유지(`intake__template_keep`)와 전환(`intake__template_switch`) Fund 작업은 모두 서버가 호출을 구성하며 계획·Fund 모델을 쓰지 않는다. 전환 분기는 해지 환급금을 납입 원금(중도해지 이자 미확인 시 보수적 하한)으로 보고 재예치 후보 1개에 예치하고, 같은 월 납입액을 신규 적금 후보 1개에 납입한다(두 후보 옵션 기간이 비교 기간과 같아야 함). 두 분기 모두 `calculate_strategy_assets`로 같은 비교 기간·같은 총 투입원금의 세전 총자산을 산출하므로 기존 시나리오 비교 규칙에서 정량 비교표가 생성된다. 가정은 결과 경고로 명시하고 실제 환급액 확정은 하지 않는다. 전환 분기의 재예치·신규 적금 검색에는 서버가 그 계산이 실제로 쓰는 값(재예치 금액=납입원금, 신규 월 납입액, 비교 기간)을 출처와 함께 `consultation_inputs`로 전달하므로 검색 Agent가 보유 자산을 다시 묻지 않는다(`scope.replacement_inputs`). 유지 분기는 원문 인용만으로 `calculate_switch_break_even_rate`(재예치·신규 적금에 같은 금리를 받을 때 유지와 같아지는 손익분기 금리; 해지이율 미확인 시 납입원금 환급 기준의 상한)를 함께 계산하므로, 대체 후보를 찾지 못해도 "신규 금리 몇 % 이상이면 해지가 유리한지"를 Final Advice가 제시한다. Supervisor는 이 계산을 고르지 않는다.
- `context_correction`, `profile_update`, `custom`: 강제로 미리보기 계획을 발행하지 않는다.

이런 게이트를 통과하지 못하는 것은 상담 실패가 아니다. 기존 Reason/Tools/Plan/Finalize에서 허용된 추가 조회·확인·계획 보완을 수행한다.

## 5. 시나리오 분기 템플릿

`scenario_planning/`은 무엇을 비교하고 어떤 범위로 분리할지를 관리한다. 어떤 전문 Agent를 실행할지는 `node_planning/`이 담당한다.

| 모드 | 등록 유형 수 | 의미 |
|---|---:|---|
| `single` | 21 | 단일 목적, 단일 전략 또는 상품 후보 조회 |
| `strategy_compare` | 10 | 서로 다른 경제적 행동·가정 비교 |
| `roadmap` | 2 | 목표별 기간·예산 계획 |
| `complementary` | 2 | 함께 활용할 상품·정책 또는 기존 계약+신규 저축 |

### 5.1 경제적 전략 비교 10종

| 템플릿 | 시나리오 A | 시나리오 B |
|---|---|---|
| `contract_switch` | `keep`: 기존 계약 유지 | `switch`: 해지 후 재운용 |
| `deposit_switch` | `keep`: 기존 계약 유지 | `switch`: 해지 후 재운용 |
| `policy_switch` | `keep`: 기존 계약 유지 | `switch`: 정책금융상품으로 전환 |
| `loan_repayment` | `baseline`: 기존 상환 유지 | `alternative`: 조기상환 |
| `loan_refinance` | `baseline`: 기존 대출 유지 | `alternative`: 대환 대출 |
| `debt_vs_savings` | `baseline`: 저축 우선 | `alternative`: 부채 상환 우선 |
| `liquidity_crisis` | `baseline`: 가용 현금 사용 | `alternative`: 기존 계약 해지 등 자금 마련 |
| `contract_maturity` | `baseline`: 만기 후 유동자금 보관 | `alternative`: 만기 후 재예치 |
| `budget_reallocation` | `baseline`: 기존 계약 유지 | `alternative`: 허용 범위 내 납입·예산 조정 |
| `fixed_rate_comparison` | `rate_a`: 금리 A | `rate_b`: 금리 B |

### 5.2 목표별 배분과 상호보완

| 템플릿 | 처리 기준 |
|---|---|
| `financial_goal` | 단일 목표의 금액·기간·초기 자금에서 필요한 납입 및 전망 산정 |
| `multi_goal_planning` | 목표별 금액·기한·예산 분리, 공통 자금 중복 배정 방지 |
| `product_policy_combination` | 상품과 정책을 경쟁 대안이 아닌 병행 구성 요소로 취급 |
| `maintain_and_add` | 기존 계약의 보호와 신규 가용예산 분리 |

서로 다른 목표나 상품 후보에 별도 작업을 배정하더라도 반드시 경제적 전략 분기를 생성하는 것은 아니다. 여러 상품 후보의 독립 계산은 기존 candidate fan-out 계약을 사용한다.

### 5.3 비교·격리 규칙

- 경제적 전략 비교는 기존 계약상 2~3개 독립 시나리오를 허용한다. 현재 정형 전략 템플릿은 기본 두 분기를 제공한다. 필요하지 않은 세 번째 시나리오를 강제로 만들지 않는다.
- 비교 기간(horizon)과 계약 만기(term), 현재 원금과 미래 납입액을 구분한다. 같은 비교 시점·투입 가능 자금·과세 및 이자 가정을 사용한다.
- 분기마다 최소 한 개의 독립 작업이 있어야 한다. 서로 다른 분기의 검색/계산 결과에 교차 의존하지 않는다. 공통 조회는 두 분기 이상이 그대로 사용할 동일한 분기 무관 사실 조회에 한한다. 공통 Fund와 공통 추천 작업은 금지한다.
- 해지·대환 비교에서는 환급금, 손실되는 약정 이자·지원금, 수수료, 남은 자금 및 이후 현금흐름을 구분한다. 실제 중도해지율을 약정금리로 대체하지 않는다.
- 실제 계약의 `holding_ref` / `liability_ref`는 인증된 사용자의 계약 ID이며 공개 카탈로그의 상품 ID와 구분한다. 실제 행동은 상담 시나리오의 가상 가정일 뿐 실행되지 않는다.
- 실제 조건 확인이 부족하면 조건부 계산·추가 확인 또는 우위 판단 유보로 처리한다. 결과는 종합 단계에서만 비교한다.

## 6. 노드 연결 템플릿 카탈로그 (41종)

아래 연결표는 현재 `examples/template_catalog.json`의 컴파일러 생성 예시를 기준으로 정리했다. `+`는 같은 정적 Wave에서 실행 가능한 독립 작업, `→`는 다음 Wave이다. 실제 운영의 작업 순서와 데이터 의존성은 `depends_on`을 정본으로 한다. Wave 표의 모든 작업이 항상 발행되거나 실제 실행된다는 의미는 아니다.

경로 표기: **직접** = direct_if_validated, **보조** = recipe_guided, **보호** = protected_adaptive. 계산 및 공개 조회 전용 경로는 별도로 표기한다.

### 6.1 기본·개인화·복합 상담 (23종)

| 템플릿 ID / 유형 | 경로 | 전문 작업 연결 예시 | 주요 공통 필수 입력 |
|---|---|---|---|
| `general` — 금융 개념 설명 | 직접 | 일반 설명 종합 | 공통 필수 입력 없음(개별 조건 확인) |
| `public_rate` — 공개 금융상품 금리 조회 | 직접 | `product:rate_search` | 공통 필수 입력 없음(개별 조건 확인) |
| `saving_recommendation` — 맞춤 적금 추천 | 직접 | `product:product_search` + `fund:principal_check` → `fund:candidate_calculation` | 월 신규 저축 가능액 · 희망 저축 기간 |
| `deposit_allocation` — 목돈·비상금 분리 예금 | 직접 | `product:product_search` + `fund:principal_check` → `fund:candidate_calculation` | 운용할 보유자금 · 별도 비상금 · 희망 예치 기간 |
| `loan_eligibility` — 전세/기타 대출 자격 검토 | 보조 | `product:loan_search` + `fund:loan_need` | 전세보증금·자기자금·필요 대출액(요청에 따라) |
| `policy_eligibility` — 정책 검색·자격 판단 | 직접 | `policy:policy_search` | 공통 필수 입력 없음(개별 조건 확인) |
| `product_policy_combination` — 상품·정책 병행 활용 | 직접 | `product:product_search` + `fund:principal_check` + `policy:policy_search` → `fund:candidate_calculation` | 월 신규 저축 가능액 · 희망 저축 기간 |
| `context_correction` — 이전 상담 설명·오해 정정 | 보호 | 검증된 이전 상담 복원·설명 | 공통 필수 입력 없음(개별 조건 확인) |
| `multi_goal_planning` — 다중 목표 저축 | 직접 | `product:goal_1_search` + `product:goal_2_search` → `fund:goal_1_fund` + `fund:goal_2_fund` | 목표별 이름·금액·기한 · 전체 월 저축 예산 · 목표에 배정 가능한 초기 저축액 |
| `maintain_and_add` — 기존 계약 유지 및 추가 가입 | 직접 | `fund:existing_keep` + `product:new_search` → `fund:new_candidate` | 기존 계약 상품명 · 현재 납입 원금 · 기존 계약 전체 기간 · 이미 납입한 기간 · 기존 월 납입액 · 추가 월 저축 가능액 |
| `contract_switch` — 적금 유지 vs 해지 후 전환 | 직접 | `fund:keep_projection` + `product:early_terms` + `product:replacement_deposit` + `product:replacement_saving` → `fund:switch_projection` | 기존 계약 상품명 · 현재 납입 원금 · 기존 계약 전체 기간 · 이미 납입한 기간 · 기존 월 납입액 · 비교 기간 |
| `deposit_switch` — 예금 유지 vs 해지 후 재예치 | 보조 | `fund:keep_projection` + `product:early_terms` + `product:replacement_deposit` → `fund:switch_projection` | 기존 계약 상품명 · 현재 납입 원금 · 기존 계약 전체 기간 · 이미 납입한 기간 · 비교 기간 |
| `policy_switch` — 기존 계약 vs 정책금융 전환 | 보조 | `fund:keep_projection` + `product:early_terms` + `policy:replacement_policy` → `fund:switch_projection` | 기존 계약 상품명 · 현재 납입 원금 · 기존 계약 전체 기간 · 이미 납입한 기간 · 기존 월 납입액 · 비교 기간 |
| `loan_repayment` — 대출 유지 vs 조기 상환 | 보조 | `fund:baseline_fund` + `fund:alternative_fund` | 남은 대출 원금 · 상환에 사용할 자금 · 비교 기간 |
| `loan_refinance` — 대출 유지 vs 대환 | 보조 | `fund:baseline_fund` + `product:alternative_search` → `fund:alternative_fund` | 남은 대출 원금 · 비교 기간 |
| `debt_vs_savings` — 부채 상환 vs 저축 | 보조 | `product:baseline_search` + `fund:alternative_fund` → `fund:baseline_fund` | 월 여유자금 · 비교 기간 |
| `financial_goal` — 단일 금융 목표 계획 | 보조 | `fund:goal_plan` | 목표 금액 · 목표까지 남은 기간 · 목표에 사용할 현재 저축액 |
| `liquidity_crisis` — 긴급 유동자금 마련 | 보조 | `fund:baseline_fund` + `fund:alternative_fund` | 필요한 긴급 자금 |
| `contract_maturity` — 만기 후 재운용 | 보조 | `fund:baseline_fund` + `product:alternative_search` → `fund:alternative_fund` | 만기 대상 계약 · 재운용 기간 |
| `budget_reallocation` — 소득·지출 변화와 재배분 | 보조 | `fund:baseline_fund` + `fund:alternative_fund` | 현재 월 가용자금 · 비교 기간 |
| `policy_portfolio` — 복수 정책 활용 | 보조 | `policy:policy_search` | 공통 필수 입력 없음(개별 조건 확인) |
| `profile_update` — 프로필 변경 요청 | 보호 | Profile 변경 후보·승인 | 공통 필수 입력 없음(개별 조건 확인) |
| `custom` — 비정형·혼합 상담 | 보호 | 기존 제한된 LLM 계획 | 공통 필수 입력 없음(개별 조건 확인) |

`maintain_and_add`, `multi_goal_planning`, `contract_switch`는 현재 질문의 검증된 원문 인용값만 실행하므로, 로그인 사용자의 과거 상담 메모리가 조회(`found`)되어도 직접 경로를 유지한다(다른 직접 템플릿은 메모리 검토를 위해 기존 계획 경로로 넘어간다). 이 세 템플릿은 4절의 운영 직접 경로와 위 예시 DAG가 달라질 수 있다. `product_policy_combination`의 예시는 적금 기준이며 실제 요청에 따라 예금 입력/검색으로 전환한다. `loan_eligibility`의 보증금·자기자금·필요 대출액은 조건부 입력이다. 정책의 자격 필드는 검색된 실제 정책의 요건에 따라 추가 확인한다. 공통 필수 입력이 없다는 것은 무조건 자격을 판단할 수 있다는 뜻이 아니다.

### 6.2 계산 전용 (10종)

다음 경로는 안전한 독립 계산 문장으로 분류되면 Profile, Memory, Product, Policy를 생략한다. 누락 필드가 있는 허용 문장은 해당 입력을 확인한 뒤 발행한다. 다른 문장 형태나 복리·세후·실제 계약·추천 등의 복합 의도가 포함되면 일반 경로로 넘어갈 수 있다.

| 템플릿 ID | 필수 입력 | Fund 도구 힌트 |
|---|---|---|
| `simple_calculation` | `calculation_amount_krw`, `term_months`, `calculation_rate_pct`, `calculation_kind` | `calculate_savings_maturity` / `calculate_deposit_maturity` |
| `savings_principal` | `monthly_contribution_krw`, `term_months` | `calculate_savings_principal` |
| `deposit_allocation_calculation` | `deposit_total_krw`, `emergency_reserve_krw` | `calculate_deposit_allocation` |
| `loan_payment_calculation` | `loan_principal_krw`, `term_months`, `calculation_rate_pct`, `repayment_method` | `calculate_loan_schedule` |
| `cashflow_calculation` | `monthly_net_income_krw`, `monthly_living_expenses_krw`, `monthly_debt_payment_krw` | `calculate_cashflow` |
| `net_worth_calculation` | `total_assets_krw`, `total_debt_krw` | `calculate_net_worth` |
| `debt_burden_calculation` | `monthly_net_income_krw`, `monthly_debt_payment_krw` | `calculate_debt_burden` |
| `housing_gap_calculation` | `jeonse_deposit_krw`, `own_funds_krw` | `calculate_housing_funding_gap` |
| `goal_gap_calculation` | `target_amount_krw`, `available_assets_krw` | `calculate_funding_gap` |
| `fixed_rate_comparison` | `calculation_amount_krw`, `term_months`, `rate_a_pct`, `rate_b_pct`, `calculation_kind` | 금리별 독립 `calculate_savings_maturity` / `calculate_deposit_maturity` |

금액은 원 단위, 기간은 개월, 금리는 연 퍼센트로 전달한다. 단순 예금·적금 계산의 기본 명시 가정은 명목 연이율·단리·세전이며 적금은 월말 정액 납입이다. 가정 대출은 고정 명목 연이율 및 월말 상환을 사용한다. 원금 계산은 이자를 제외한다. 부채 부담률 계산은 실수령액 대비 상환액의 산술 비율이며 규제상 DSR이나 대출 승인 판단이 아니다. 자금 부족액과 실제 대출 가능액도 구분한다.

`fund_command`의 입력 매핑과 도구 이름은 계획 설명용 힌트이다. 운영 Fund가 해당 도구를 무조건 자동 실행하거나 LLM을 호출하지 않는다는 의미는 아니다. 실제 Fund 실행·도구 인수·수치 근거 검증은 기존 Fund 계약을 따른다.

### 6.3 공개 사실 조회 전용 (2종)

| 템플릿 ID | 예시 | 연결 |
|---|---|---|
| `product_facts_lookup` | 상품 "e-정기예금"의 금리와 가입조건 알려줘 | Product `public_facts` / `facts` |
| `policy_facts_lookup` | 정책 "청년 지원사업"의 신청기간과 신청방법 알려줘 | Policy `public_facts` / `facts` |

엄격한 직접 경로에서는 공개 대상 이름을 따옴표로 명시하고 허용된 사실 항목만 요청한다. 상품은 금리·가입조건·중도해지조건·중도상환조건·상환방식·판매조건, 정책은 신청기간·신청방법·지원내용·자격조건·중복수혜조건을 조회할 수 있다. 이 경로는 개인의 가입·신청 자격 판정이 아니다. 대상 이름은 검색 힌트이며 실제 계약 ID가 아니다.

### 6.4 단순 정보 요청 템플릿 (6종)

템플릿은 **담당 Agent와 순서만** 고정한다. 검색 방법은 담당 Agent가 정한다(1.1절).

| 템플릿 ID | 유형 | 예시 | 연결 |
|---|---|---|---|
| `product_lookup` | 특정 상품 조회 | 카카오뱅크 자유적금 알려줘 | Product `facts` (사용자 명시 이름 target) |
| `product_search` | 일반 상품 검색 | 이자 많이 주는 적금 3개 | Product `recommendations` (말한 상품 종류·개수) |
| `institution_products` | 금융기관별 상품 조회 | 카카오뱅크 적금 종류 | Product `recommendations` (기관명은 objective의 사용자 조건) |
| `policy_lookup` | 특정 정책 조회 | 청년도약계좌 | Policy `facts` |
| `policy_search` | 일반 정책 검색 | 청년 취업 지원 정책 | Policy `recommendations` |
| `info_compare` | 상품·정책 정보 비교 | 두 상품의 가입조건 비교 | 도메인별 `facts` → Final Advice 종합 |

단순 금융 계산(예: 월 50만 원씩 2년)은 기존 계산 전용 템플릿(6.2절, Fund)이 담당한다.

분류는 문장별 정규식이 아니라 의미 분류(`node_planning/info_catalog.py::LiveInfoClassifier`, 구조화 출력 1회)로 한다. 모델은 템플릿과 슬롯을 **제안**만 하고, 서버(`verify_info`)가 슬롯을 원문에 근거해 채택한다. 상품·정책·기관명은 원문에 쓰인 표기만(띄어쓰기 무시), 상품 종류는 원문이 말한 것만, 개수는 원문이 말한 경우만 인정한다. 본인 자금·보유 계약·목표·본인 자격 판단은 `consultation`으로 분류되어 기존 상담 경로를 유지한다. 분류는 새 질문의 계획 단계에서 규칙 경로가 `custom`/일반 추천·정책 경로일 때만, 기존 작업·승인·이력이 없을 때만 실행한다. 분류기가 설정되지 않으면(`live_info_classifier()`가 `None`) 기존 규칙 경로만 사용한다.

### 6.5 연결 명령의 상세 조회

`node_planning/catalog_view.py`는 레지스트리와 실제 컴파일러로 상세 설명을 생성한다. 이 문서의 요약표와 달리 다음 명령은 필수 입력, Profile 조회 목록, Memory 여부, 시나리오 및 노드별 실제 초안, 의존성, `search_spec`, 계산 매핑을 전부 JSON으로 확인할 수 있다.

```powershell
python backend/agent/supervisor/supervisor_main.py --describe saving_recommendation
python backend/agent/supervisor/supervisor_main.py --describe contract_switch
python backend/agent/supervisor/supervisor_main.py --describe simple_calculation
python backend/agent/supervisor/supervisor_main.py --catalog --output supervisor_templates.json
```

추가 정보가 필요한지에 대한 문서용 예시와 fixture는 실제 사용자의 정보가 아니다. 카탈로그의 `sample_fixture_fields`를 확인한다. `--describe`에서 출력되는 계획은 별도의 실제 상담 승인이나 검색 결과가 아니다.

## 7. Profile / Memory 및 추가 질문

### 7.1 병렬 조회와 역할 분담

Profile은 현재 실제 사용자 정보와 저장된 계약의 조회·검증·추출을 담당한다. Memory는 과거 상담·추천·선호·결정 등을 제공한다. Profile/Memory 모두 질문 창을 직접 발행하지 않으며, 사용자 질문이 필요한지에 대한 최종 판단은 Supervisor와 상위 상담 흐름의 책임이다.

`core/controller.py`는 템플릿의 관련 프로필 조회 목록을 기존 정규 필드 allowlist와 대조한다. 일반 적금·예금·정책 및 병행 상담은 `registry.py`의 `SAVING_READS` / `POLICY_READS`를 활용한다. 기존 검색 binding 및 Fund가 이미 사용하는 정보만 보완하며, 공통 `PROFILE_FIELD_SETS`와 실제 전송·레코드 범위는 변경하지 않는다. 선택 정보는 확보된 값만 사용하고 누락·조회 실패 자체를 사용자 필수 질문으로 취급하지 않는다. `nodes/context_load.py::load()`는 필요한 읽기 작업을 최대 2개의 스레드로 병렬 실행한다. 이미 요청된 조회의 안전한 재사용 여부도 확인한다. 읽기 권한, 실제 현재 값, 조회 실패 상태를 보존하고 두 결과를 내부 State/관찰에 전달한다. 기본 wait 제한은 12초이다. 실행 중인 스레드를 강제 종료할 수 없으므로 실제 DB 서비스의 연결·쿼리 타임아웃도 필요하다. 직접 계산/공개 조회는 이 읽기 단계를 생략한다. 승인·기존 계획 등 보호 경로에는 기존 조회 정책이 적용될 수 있다.

| 정보 | 처리 원칙 |
|---|---|
| 현재 사용자 진술 | 검증 후 이번 상담에 사용. 저장된 프로필 변경과 구분 |
| 인증된 Profile | 현재 실제 정보 및 계약 근거 |
| 이전 Memory | 관련 맥락 및 선호. 과거 금액·계약을 현재 확인값으로 자동 채택하지 않음 |
| 공개 카탈로그 | 일반 상품·정책 조건. 개인의 실제 약정·수혜 근거와 구분 |
| 계산 또는 시나리오 가정 | 출처와 가정 표시. 실제 자산이나 실행된 계약으로 저장 금지 |

현재 대화의 명시된 조건을 우선 사용하되, 실제 계약이나 저장 정보와 충돌하는 경우 신뢰도와 상담 결과의 영향을 검사한다. 프로필과 메모리 조회 결과에 값이 있다는 이유만으로 모든 값을 `consultation_context.facts`로 자동 합성하지 않는다. 운영 직접 계획은 기존 서버가 검증한 `user_reported` / `derived` 등의 허용 입력을 사용한다. 미리보기의 `context/` 모듈은 별도 테스트 계층이다.

### 7.2 Profile 포트 및 조회 상태

- `inspect`: 읽기 전용 `operation="inspect"`, `is_temporary=true`, 정규 `fields`를 사용한다. `get_profile_fields`와 계약 스냅샷 연동은 기존 어댑터에서 처리한다.
- `prepare`: 기존 `run_profile_agent()`에 `instruction`, `is_temporary`, 서버가 주입한 `current_profile`, 선택 `required_fields`, `change_requested`를 전달한다. 새 정보 추출·변경 후보와 기존 실제 스냅샷은 구분한다.
- `ProfileResult.missing_info`, `field_status`, `missing_inputs`, `extracted_info`, `ambiguities`는 부족·모호·변경 사항에 대한 관찰이다. 목록 자체가 곧 사용자에게 질문할 필드라는 의미는 아니다.

| `field_status` | 의미 및 처리 |
|---|---|
| `available` | 확인된 값. 0, false, 빈 목록도 해당 필드에서 유효할 수 있음 |
| `missing` | 실제 확인 후 미등록/미확인 |
| `not_loaded` | 미조회 또는 응답에 포함되지 않음 |
| `ambiguous`, `conflict`, `invalid` | 모호, 충돌, 검증 오류. 중요도에 따라 확인 |
| `unavailable`, `failed`, `access_denied` | 서비스 불가, 조회 실패, 권한 거부. 미등록으로 간주하지 않음 |

기존 어댑터의 소득 기간·세전/세후 구분을 유지한다. 월 세후 순소득은 `financial_profile.monthly_net_income_krw`, 연 세전 소득은 `financial_profile.annual_gross_income_krw`에 대응한다. 기타 미지원/모호한 소득값은 임의 환산하거나 실제 값으로 저장하지 않는다. 기존 계약 조회의 누락과 신규 계약 등록 정보 부족(`missing_inputs`)도 구별한다.

### 7.3 Memory 포트

기존 `SupervisorPorts`의 `retrieve_memory`, `load_memory_context` 및 필요 시 `load_advice_snapshot`을 사용한다. 인증된 사용자에만 연결하며 요청은 `query`, `limit`, `memory_types`를 포함한다. 주요 기억 유형은 `consultation_summary`, `recommendation`, `user_decision`, `user_preference`이다.

새 컨텍스트 로더의 기본 요청은 최대 10개 기억을 사용한다. 기존 읽기 정책 및 실제 포트 내부의 검색 횟수는 경로별로 다를 수 있다. `retrieval_status`는 `found`, `no_match`, `failed`, `access_denied`, `not_requested` 등을 구분한다. 권한 거부 시 읽은 내용을 노출하지 않고, `no_match`는 전체 기억이 없다는 의미가 아니다. 같은 turn의 검증된 조회는 재사용할 수 있다. 같은 상담의 추가 질문 재개에서 원래 질의 digest와 상태가 일치하는 경우 메모리 결과를 재사용할 수 있으나, API가 이전 조회를 보존하지 않는다면 다시 조회할 수 있다. 프로필의 최신성은 서버/API가 관리한다.

로컬 미리보기는 명시적 fixture를 사용한다. 실제 CLI의 Memory MVP도 기본 빈 로컬 서비스이며 `--memory-file`에 명시한 기록만 적재한다. 운영 PostgreSQL과 동일한 영속 저장으로 간주하지 않는다.

### 7.4 추가 질문 및 재개 계약

템플릿의 `Requirement`는 필드, 라벨, 입력 종류, 단계, 필수 여부 및 정보 출처를 표현한다. 필수 값이 없더라도 DB 검색·계산·이전 상태로 해소할 수 있는지 먼저 판단한다. 단순 선택적 정보가 부족하다는 이유만으로 모든 상담을 중단하지 않는다.

기존 직접 실행 게이트는 `context/requirements.py:required_user_fields()`의 필수 사용자 intake 입력만 사용한다. 정량 적금 추천은 월 납입액·기간, 비상금 분리 예금은 전체자금·비상금·기간, 정책 검색은 공통 필수 프로필 없이 진행한다. `reads`는 선택 조회 범위다. 적응형 경로에는 최소 입력/미리보기 누락/선택 조회 목록을 안내하되 실제 State의 검증된 값과 전문 작업의 필요 조건이 우선한다. 추가 목표, 명시적 자격 확정, 기존 계약 및 승인 절차는 기존 검증을 유지한다.

이 변경은 기존 직접 경로의 허용 범위를 넓히지 않으며, 메모리 검토·첫 상담 확인·공통 검색 selector의 결과 상태 및 재검색 동작을 수정하지 않는다. 따라서 자유로운 자연어 및 복합 상담에서 추가 질문이나 LLM 계획이 완전히 동일해지는 것은 보장하지 않는다.

실제 질문은 기존 `ask_user` Decision과 `pending_input` 계약을 사용한다. `target`은 `supervisor`, `profile` 또는 실제 전문 작업 ID이며, 분기별 정보는 `scenario_id`로 구분한다. Finalize는 질문 ID, 허용 필드, 중복 및 충돌을 검사한다. 모델이 답변 또는 resolved 상태를 직접 만들어서는 안 된다.

```mermaid
sequenceDiagram
    participant UI as Chat UI
    participant API as 상담 API·세션
    participant S as Supervisor
    UI->>API: 최초 질문
    API->>S: MainState + 인증 포트
    S-->>API: ask_user + pending_input
    API-->>UI: 입력 폼·자연어 응답 요청
    UI->>API: 질문 ID별 입력 또는 자연어 답변
    API->>API: 기존 상담 복원·답변 해석·값 검증
    API->>S: 검증된 답변·원래 목적·기존 상태
    S-->>API: 검증된 다음 실행계획 또는 실제 추가 누락
```

현재 `api/consultation_sessions.py`는 같은 상담의 대기 상태, 질문 ID, 계획 및 분기를 복원하고 `collect_context`, `resolve_questions`, `resolve_validated_answers`로 답변을 연결한다. API 재요청에서 `turn_id`는 새로 발급될 수 있다. 동일 상담의 질문·답변 연결과 원래 목적·분기 범위를 보존해야 하며, turn ID가 항상 고정된다고 가정하지 않는다. 검증된 조건 및 검색 재사용은 기존 상위 서비스의 지원 범위에서만 허용한다. 기존 계산·조회 결과를 무조건 재사용하는 구조는 아니다.

예시: `5만원씩 3%에 적금하면` → `term_months` 질문 → `1년이요` → 단일 Fund 작업 발행. 원래 질의, 질문 ID·필드, 검증된 답변 및 새 조건 충돌이 없는지 `calculation_gate.py`가 검사한다. 이 좁은 재개 경로에서는 추가 Profile/Memory/Product/Policy 조회 없이 진행할 수 있다. 금리 정정·새 추천 요청·범위 변경은 기존 판단 경로로 돌아간다. 실제 웹 폼·자연어 응답의 E2E는 별도 검증 대상이다.

## 8. 실행 명령과 공용 계약

### 8.1 Decision 및 State

`core/controller.py`는 템플릿 선택, 초기 관찰, 직접 결정 또는 보조 계획을 준비한다. 기존 `contracts.py`, `nodes/plan.py`, `nodes/finalize.py`, `tools/scenarios.py`는 최종 발행의 권위 있는 검사 계층이다.

| Decision.kind | 처리 |
|---|---|
| `call_tool` | 기존 도구 조회 후 Reason 재진입 |
| `submit_plan` | 전체 전문 작업 DAG 제출 → Plan → Finalize |
| `ask_user` | 기존 질문 계약으로 필요한 정보 요청 |
| `compose` | 일반 설명 또는 기존 검증 자료 기반 종합 경로 |

`SupervisorWorkingState`는 `source`, `decision`, `observations`, 내부 호출 횟수, `candidate_patch` / `candidate_error`, `issues`, `repair_count`, `main_patch`, `next_node` 등을 사용한다. 새로운 템플릿 내부 데이터와 미리보기 JSON은 공용 MainState의 새로운 최상위 필드가 아니다.

`intent`는 `purpose`, `operation`, 필요 시 `analysis_mode`, 검증된 `supplied_values`를 사용한다. 최종 `profile_update_status`는 Python/서버가 기존 승인 상태에 따라 관리한다. `strategy_compare` 등 비교의 분기 요구사항은 기존 검증기를 따른다. 실제 프로필 저장과 일회성 상담값, 가상 시나리오 조건을 구분하며 가상 조건으로 실제 데이터 덮어쓰기 금지.

### 8.2 TaskDraft와 작업 입력

```python
class TaskDraft(TypedDict):
    task_id: str
    agent: Literal['policy', 'product', 'fund']
    objective: str
    depends_on: list[str]
    scenario_id: str | None
    search_spec: NotRequired[dict[str, Any]]
    candidate_source_task_id: NotRequired[str]
```

- `task_id`는 계획 내 고유 ID이며 `depends_on`은 실제 필요한 직접 선행 작업이다. TaskDraft는 최대 작업 수·시나리오 수 등 기존 계약을 따른다(기준 원본 최대 12개 작업, 3개 시나리오).
- `scenario_id`가 있는 작업은 해당 시나리오 범위에서 실행한다. 순환 의존·존재하지 않는 작업·분기 간 금지 연결을 반려한다.
- `candidate_source_task_id`는 지정 검색 후보를 독립 Fund 작업으로 분리하는 상위 candidate fan-out 계약이다.
- `status`, `run_id`, `revision`, `candidate_limit`, `fact_limit`은 서버가 관리·검증한다. 모델 또는 미리보기에서 임의 발행하지 않는다.
- `node_commands`, `node_connections`, `control_flow`, `calculation_contract`, `waves`는 진단/미리보기 매니페스트이다. 실제 MainGraph는 검증된 `execution_plan.tasks`를 소비한다. Evidence, Reflection, Final Advice 등을 가짜 전문 작업으로 삽입하지 않는다.

예시: 맞춤 적금 추천의 연결 구조(간략 TaskDraft 예시).

```json
{
  "tasks": [
    {
      "task_id": "product_search",
      "agent": "product",
      "scenario_id": null,
      "depends_on": [],
      "objective": "사용자 조건에 맞는 12개월 적금 후보 조회",
      "search_spec": {
        "mode": "recommendations",
        "product_types": ["savings"],
        "requested_limit": 3,
        "filters": [{"field": "term_months", "op": "eq", "value": 12}]
      }
    },
    {
      "task_id": "principal_check",
      "agent": "fund",
      "scenario_id": null,
      "depends_on": [],
      "objective": "사용자 월 납입액 및 기간으로 원금 검증"
    },
    {
      "task_id": "candidate_calculation",
      "agent": "fund",
      "scenario_id": null,
      "depends_on": ["product_search"],
      "candidate_source_task_id": "product_search",
      "objective": "배정된 단일 후보의 세전·세후 예상 만기금 계산"
    }
  ]
}
```

이 예시는 사용자 금액·기간 확인이 끝난 상황의 설명용 구조다. 실제 코드에는 사용자 조건과 원문/서버 검증 근거가 포함되며 계산 결과를 여기에서 생성하지 않는다. 실제 후보별 Fund 실행은 Dispatcher가 각 후보에 대해 별도 task/run/candidate scope를 발급하고 기존 상위 검사와 함께 수행한다. 단일 Fund 작업에 경쟁 후보 전체를 넘겨 비교 계산하지 않는다.

### 8.3 SearchSpec과 후보 예산

`agent/contracts/search_spec.py::normalize_spec()`가 검색 명령의 런타임 정본이다. `product`와 `policy`는 구조화 `search_spec`이 필요하고 `fund`에는 금지한다. Supervisor가 발행하는 명령은 위임형(`planning: "agent"`)이며 `mode`와 사용자 명시 조건·검증 ID만 담는다(1.1절). 검색어·검색 전략은 담당 Agent의 실행 계획(`search_meta.executed_spec`)에만 나타난다. `facts`/`mixed`는 허용 대상, 사실 필드 및 선행 사실 참조를 사용한다. 조건이 잘못되면 삭제하거나 무시하는 대신 검증·복구 경로로 보낸다.

| 검색 모드 | 배정 기준 |
|---|---|
| `recommendations` | 작업당 요청 cap 1~3, 전체 계획에서 Product 최대 6개, Policy 최대 6개 |
| `facts` | `candidate_limit=0`; `fact_limit={"max_targets":10,"max_records":30}` |
| `mixed` | 추천 후보와 사실 조회의 두 한도를 각각 적용 |
| Fund | 검색 관련 한도 및 `search_spec` 없음 |

`candidate_budget.py`는 각 Agent 종류별 추천 목적에 최소 슬롯 1개를 배정하고, `task_id` 순서로 요청 상한까지 라운드로빈 배정한다. 7개 이상의 추천 목적은 반려/간소화한다. 이전의 분기별 고정 2~3개 배정 공식은 사용하지 않는다. 적합한 후보가 부족할 때 억지로 채우지 않는다. 여기에서 6개는 각 검색 Agent 종류별 후보 상한이지 두 종류 합계 6개나 DB 원문 검색 수의 제한이 아니다.

Dispatcher의 `search_agent_input()`은 검증된 spec과 한도를 전달하고 Collector의 `validate_candidate_output()`은 모드, 후보/사실 배열, 상한, 식별자, 검색 상태 및 허용 조건을 재검사한다. 정상 `no_match`/`unsupported_scope`와 실행 실패를 구분한다. 공식 조건이 없음, 조건 미확인, 조건 충족, 조건 미충족도 구분해야 한다. 미확인을 조건 없음으로 바꾸거나 부적격 후보를 추천하지 않는다.

### 8.4 상위 MainGraph 반환

```python
@dataclass(frozen=True)
class SupervisorOutcome:
    update: dict[str, Any]
    next_node: Literal['plan_validator', 'ask_user', 'final_advice']
    tool_calls: int = 0
```

| next_node | 의미 |
|---|---|
| `plan_validator` | 발행된 실행 계획을 상위 그래프에서 검증·실행 |
| `ask_user` | 필수 사용자 입력 또는 변경 승인 대기 |
| `final_advice` | 기존 검증 결과 설명 또는 일반 응답 종합 |

부분 업데이트만 반환하며 전문 Agent 결과를 직접 만들지 않는다. `agent.graph.runtime`은 기존 공개 import 및 인증 바인딩 경로를 유지한다. 운영 `invoke_consultation()`은 요청별 ExecutionBudget과 포트를 주입하며, 컴파일된 상위 그래프가 캐시되더라도 사용자별 서비스·프로필·Supervisor 인스턴스를 전역으로 공유하지 않는다.

## 9. 실제 계약·프로필 변경·재계획

### 9.1 실제 계약 및 가상 전략

현재 사용자 진술에 실제 등록 계약이 없는 경우 `tools/contract_intake.py`의 읽기 전용 확인 절차를 통해 임시 계약 사실을 보존한다. 임의 실제 ID 생성, 공개 약관을 개인의 실제 약정 조건으로 확정하는 행동은 금지한다. `baseline_ref`, `holding_actions`, `liability_actions`, `allocation_pct`의 기존 검증을 유지한다. 가상 배분은 퍼센트 범위 및 합계를 검사하고 실제 금액과 구분한다.

적금 해약 비교의 예시 DAG:

```mermaid
flowchart TD
    C[동일 비교기간·납입 조건]
    C --> A[keep_projection: Fund]
    C --> B1[early_terms: Product 사실 조회]
    C --> B2[replacement_deposit: Product 추천]
    C --> B3[replacement_saving: Product 추천]
    B1 --> B4[switch_projection: Fund]
    B2 --> B4
    B3 --> B4
    A --> Z[종합 비교 및 검증]
    B4 --> Z
```

전환 분기의 예금과 적금은 서로 경쟁하는 여러 후보를 합치는 것이 아니라 해지 환급금과 미래 월 납입금의 별도 용도를 나타낸다. 위 예시에서 `switch_projection`은 전환 분기의 검색 결과에만 의존한다. 실제 발행 시 `scoped_template_gate`의 조건에 따라 일부 작업 ID/목적이 바뀔 수 있다. 실제 해지율·금리·가입한도·과세가 미확정이면 계산 가정을 명시하며 확정적 우위 판정을 하지 않는다.

### 9.2 프로필 변경 승인

기존 `bind_authenticated_ports()`와 `profile_read_adapter.py`, `profile_prepare_adapter.py`, `profile_change_version.py`를 사용한다. 명시적 저장·변경 요청만 실제 변경 후보로 준비한다. 이번 상담에서 쓸 조건이나 시나리오의 가상 변경을 자동 저장하지 않는다.

승인 후보의 `expected_version`은 인증된 서버가 변경 준비 시점에 읽은 기준에서 확보한다. 모델이나 프런트가 지정하지 않는다. 기준 값·버전·권한이 불명확하면 후보 발행을 차단한다. Finalize가 뒤늦게 새 버전으로 교체해 충돌을 우회하지 않는다. `change_baseline` 원문은 내부 검증용이며 불필요한 공개 trace나 LLM 입력에 포함하지 않는다.

```json
{
  "financial_profile_changes": [
    {
      "change_id": "change_example",
      "field": "monthly_net_income_krw",
      "value": 3500000,
      "status": "needs_confirmation",
      "expected_version": 3
    }
  ]
}
```

위 JSON은 설명용이다. 실제 저장 가능 필드와 승인 여부는 기존 인증 서비스의 계약을 따른다. 승인 API는 서버의 실제 후보와 기준 버전을 검사하고 사용자 동의에 따라 저장한다. 자연어 답변을 승인된 DB 쓰기로 임의 해석하지 않는다. 승인 이후 버전이 변하면 기존 충돌 정책으로 처리한다. 이번 교체본은 Profile 본체·DB 스키마·승인 API를 변경하지 않는다.

### 9.3 재개·재계획·결과 재사용

- 기존 계획, 이전 검증된 상담 결과, 승인 대기, 실제 실행 실패·검수 반려는 기존 보호 경로가 담당한다.
- 동일 계획·동일 입력에 대한 허용된 `retry_task_ids` 또는 검수 반려는 해당 작업과 직·간접 후속 작업만 초기화한다. 독립 완료 결과는 기존 계약상 재사용 가능 여부를 검사한다.
- 실제 조건, 시나리오, 검색 명령 또는 실행계획이 변경되면 기존 revision 정책을 적용한다. 변경 계획 사이에 임의로 오래된 결과를 재사용하지 않는다.
- 상위 Dispatcher가 새 run ID를 발급하고 Collector가 task/run/revision/scenario 일치 여부를 확인한다. 만료된 결과나 다른 분기 결과는 다음 작업에 전달하지 않는다.
- 검색 미발견·미확인 조건·일부 실패의 의미를 구분한다. 검증된 일부 결과가 있으면 상위 부분 답변 정책에 따라 처리하고, 결과가 없는 실패를 성공으로 표시하지 않는다.

## 10. 호출 한도 및 운영 관측

기존 `agent/graph/execution_policy.py`를 그대로 사용한다. 기본 설정은 다음과 같다(기존 환경변수로 변경 가능).

| 환경변수 | 기본값 | 역할 |
|---|---:|---|
| `SUPERVISOR_ADAPTIVE_ENABLED` | `true` | 적응형·템플릿 경로 활성화 정책 |
| `SUPERVISOR_MAX_REASON_CALLS` | 6 | Supervisor 판단 반복 상한 |
| `SUPERVISOR_MAX_TOOL_CALLS` | 4 | 동적 도구 호출 상한 |
| `CONSULTATION_SOFT_DEADLINE_SECONDS` | 120 | 요청 전체 시간 예산 |
| `CONSULTATION_MAX_LLM_CALLS` | 18 | 요청 전체 모델 호출 예산 |
| `CONSULTATION_TERMINAL_RESERVE_SECONDS` | 15 | 최종 처리용 시간 확보 |
| `CONSULTATION_TERMINAL_RESERVE_CALLS` | 1 | 최종 처리용 모델 호출 확보 |
| `CONSULTATION_REVIEW_RESERVE_SECONDS` | 20 | Reflection 의미 검수용 시간 확보 |
| `CONSULTATION_REVIEW_RESERVE_CALLS` | 1 | Reflection 의미 검수용 모델 호출 확보 |
| `CONSULTATION_MAX_CONCURRENCY` | 4 | 상위 작업 그래프 동시 실행 제한 |

예비분은 단계 순서(작업 → Reflection → 최종 답변)대로 계층화된다. 작업 단계는 검수·최종 예비분을, Reflection은 최종 예비분을 쓸 수 없다. 예비분은 작업 단계에 최소 1회 호출이 남도록 자동으로 줄어든다. 실제 모드는 요청별 예산과 경로 선택을 보존한다. 초기 읽기는 별도의 통제된 사전 조회이며 동적 도구 호출 횟수와 동일하게 해석하지 않는다. 직접 계산·공개 조회의 계획용 LLM 호출이 생략돼도 전문 Agent 및 최종 답변 생성에 모델이 사용될 수 있다. `reason_calls`는 제어 노드 횟수와 관련되므로 실제 API 호출 수(`llm_calls`)와 구분한다. 기존 Langfuse 연결 및 운영 예산 보고서를 사용한다.

| 관측 출력 | 확인할 내용 |
|---|---|
| 미리보기 `template_id`, `selection`, `status`, `direct_template_match` | 템플릿 및 직접 경로 일치 여부 |
| `requirements`, `facts`, `pending_input`, `context_calls`, `memory_status` | 입력 출처, 누락, 조회 계획 |
| `scenario_state`, `node_commands`, `node_connections`, `control_flow` | 비교 분기 및 명령 연결 |
| `execution_plan`, `waves`, `repo_validation` | 작업 DAG 초안, 정적 순서, 기존 계약 검사 |
| 실제 CLI `node_trace`, `supervisor_return.next_node`, `state_patch` | 실제 제어 경로 및 반환 |
| `main_state_after_supervisor`, `execution_waves`, `scenario_execution` | 합성 State 및 계획의 구조 |
| `llm_calls`, `llm_usage`, `llm_usage_totals`, `llm_input_sizes` | 실제 API 사용량 및 입력 바이트(토큰과 다름) |

Trace나 JSON에는 금융·프로필 정보가 포함될 수 있다. 인증정보, 실사용자 기록 및 내부 원시 State를 GitHub에 올리지 않는다. 개발 기록과 실제 운영 관측의 범위를 구분한다.

## 11. 템플릿 확장·유지보수

하나의 새로운 상담 유형을 추가할 때 상담 의도 분류, 시나리오 분리, 작업 명령을 한 파일에 뒤섞지 않는다.

| 수정할 위치 | 변경 목적 |
|---|---|
| `node_planning/registry.py` | 상담 ID, 필요 입력, Profile 필드, Memory 여부, 기본 모드 정의 |
| `node_planning/router.py` | 신규 상담과 기존 유형의 구별, 모호한 경우 보수적 fallback |
| `scenario_planning/registry.py` | 경제적 대안이 있는 경우에만 분기·비교 조건 정의 |
| `node_planning/recipes/` | 기존 작업 빌더·검색 명령·계산 힌트·직접 선행 연결 재사용 |
| `calculation_catalog.py` / `lookup_catalog.py` | 검색 생략 계산 또는 명시적 사실 조회의 엄격한 문법/입력 |
| `flows.py` | 직접 발행 후보 또는 기존 보호 경로의 제어 명세 |
| `nodes/*_gate.py` | 실제 신뢰된 입력·질문 재개·계약 검증에 따른 운영 발행 조건 |
| `catalog_view.py` | 해당 예시 및 상세 카탈로그 갱신 |
| 두 폴더의 `TEMPLATES.md` | 코드 변경에 맞춰 개발자용 참고표 갱신. Markdown 편집만으로 실행 동작은 바뀌지 않음 |
| `tests/` | 신규·변형·충돌·실패·기존 회귀 사례 |

먼저 보조 템플릿으로 준비한 뒤, 안전한 실제 입력 경계를 증명할 수 있을 때만 직접 발행을 허용한다. 명시한 사용자 원문/승인된 답변/근거를 사용하며 금액이나 상품 ID를 하드코딩하지 않는다. 미리보기 fixture를 운영 데이터로 승격하지 않는다. 현재 원래의 Plan/Finalize 및 상위 검증 계약을 우회하는 새 실행기를 만들지 않는다.

## 12. 테스트 및 출시 기준

### 12.1 실행 명령

```powershell
# 프로젝트 루트, 기존 backend 가상환경
$env:PYTHONPATH = (Resolve-Path .\backend).Path
python -m unittest agent.supervisor.tests.test_template_planner -v
python -m unittest agent.supervisor.tests.test_split_flows -v
python -m unittest agent.supervisor.tests.test_template_runtime -v
python backend/agent/supervisor/supervisor_main.py --regression
```

첫 두 테스트는 계획·분기·노드 연결의 오프라인 검증, 세 번째는 실제 기존 Supervisor 계약 및 상위 입력과의 연결을 확인한다. `--regression`은 기존 계약 테스트를 실행한다. 기존 v17~v29 평가 fixture 일부는 현행 SearchSpec, 승인 버전, 상위 실행 계약과 차이가 있을 수 있으므로 실패한 사례의 원인을 확인한다. 테스트를 무조건 건너뛰거나 예상값을 낮춰 통과 처리하지 않는다. 기존 `supervisor_test.py`는 실제 모델 평가 진입점을 유지한다. 단독 계획 테스트나 평가기는 실제 전문 Agent 전체를 실행하는 서비스 E2E가 아니다.

### 12.2 핵심 회귀 사례

| 확인 대상 | 예시 및 기대 |
|---|---|
| 단순 계산 | `5만원씩 3%에 1년 적금하면 얼마야?` → Fund 1개, Product/Policy 및 개인화 조회 없음(직접 문장 일치 시) |
| 추가 질문 재개 | `5만원씩 3%에 적금하면` → 기간만 확인 → 단일 Fund 계획 |
| 명시 금리 비교 | `매달 20만원씩 2년 적금 연 3%와 4% 만기금 비교해줘` → 서로 독립 Fund 2개, 동일 조건 |
| 공개 사실 | 명시 상품/정책 이름의 조건 조회 → Product 또는 Policy 단독 |
| Q1~Q4 | 맞춤 적금, 예금 배분, 대출 필요액·자격, 정책 요건 |
| Q5~Q6 | 상품·정책 병행 및 이전 검증 답변의 오해 정정 |
| Q7 | 목표별 배정 합계가 총 월 예산을 초과하지 않음 |
| Q8 | 기존 계약 보호, 추가 월 예산 독립 |
| Q9 | 유지/해지 후 재운용, 동일 비교 기준 및 미확인 해지조건 처리 |
| 정보 조회 오류 | 실제 미등록, 0원, 빈 목록, 실패, 권한 거부 구분 |
| 승인·재계획 | `expected_version` 유효성, 구 run 및 다른 분기 결과 차단, 승인 우회 방지 |
| 실행 예산 | 모델 호출·도구 반복 억제, 한도 도달 시 상위 부분 응답/실패 정책 |

### 12.3 확인된 검증 결과 및 남은 사항

| 항목 | 상태 |
|---|---|
| 기존 계획 회귀 및 신규 경량 경로 테스트 | 37/37 독립 테스트 통과(교체 키트 제작 기록) |
| 완전 교체 빌더 테스트 | 5/5 통과(합성 Git 저장소, 기존 폴더 없이 조립·누락·해시·출력 충돌 검사) |
| 기존 실제 저장소 계약 연결 | 빌더의 스테이징 테스트에서 수행. `test_template_runtime` 13개 사례 포함 |
| 원본 45개 Git blob SHA 및 payload SHA | 실제 조립할 때 전수 검사 |
| 운영 DB 및 실제 LLM·전문 Agent 실행 | 미검증 |
| 웹 추가 입력·상담 재개·승인·최종 답변 | 실제 서비스에서 E2E 확인 필요 |
| 응답 속도·토큰·호출량 절감 | 설계 목표. 실제 동일 조건 비교 실측 필요 |

빌더는 검사에 실패하면 최종 ZIP을 만들지 않는다. 생성 성공 후에도 현재 프로젝트의 환경변수·의존성·팀원 변경 및 실제 서비스 상태에 따른 통합 검증이 필요하다. 단일 문서 업데이트는 코드 변경 및 운영 통합 검증을 포함하지 않는다.

## 13. 문서 관리

이 문서를 Supervisor의 유일한 현행 설명 및 연동 가이드로 사용한다. 템플릿 자체의 상세 참조표는 구현 폴더 안에 유지한다.

| 유지할 문서 | 역할 |
|---|---|
| [시나리오 분기 템플릿](../../backend/agent/supervisor/scenario_planning/TEMPLATES.md) | 전략 분기, 분기 ID, 비교 기준 및 검사 규칙 |
| [노드 연결 템플릿](../../backend/agent/supervisor/node_planning/TEMPLATES.md) | 상담별 에이전트 연결, 작업 ID, 의존성, 입력 조건 및 예시 |

두 `TEMPLATES.md`는 프로그램이 런타임에 읽는 설정이나 프롬프트가 아니다. 실제 동작의 정본은 `scenario_planning/registry.py`, `node_planning/registry.py`, 각 컴파일러 및 `node_planning/recipes/`이다. `--list` / `--describe` / `--catalog`는 Markdown이 아닌 코드에서 목록·계획을 생성한다. 문서와 실행 코드가 다르면 코드를 검증한 뒤 참고표를 갱신한다. `examples/`의 JSON, 테스트 코드, 매니페스트도 실행 및 검증 자료로 유지한다.

완성 ZIP을 검증하고 적용한 이후, 중복되는 다음 일반 설명 및 이전 버전 참고 문서만 제거할 수 있다. 각 템플릿 폴더의 `TEMPLATES.md`는 삭제 대상이 아니다. 기존 배포 ZIP 및 빌더의 해시 검증을 통과하기 전에 payload의 문서를 임의 수정하지 않는다. 적용 후 문서만 제거하는 것은 원래 배포 매니페스트에서 의도적으로 변경한 상태로 관리한다.

```text
backend/agent/supervisor/README.md
backend/agent/supervisor/docs/previous_supervisor_reference.md
```

기존 루트 `docs/`의 다음 Supervisor 개정·안정화 문서는 이 문서로 현행 규칙을 통합했으므로 별도 정본으로 사용하지 않는다. 완전히 단일 문서로 운영한다면 다른 문서의 연결 링크를 이 문서로 변경한 뒤 기존 Git 이력을 통해 보존할 수 있다.

```text
docs/history/Supervisor_개정안_v30.md
docs/history/Supervisor_안정화_v31.md
docs/history/Supervisor_안정화_v32.md
docs/history/Supervisor_안정화_v33.md
docs/history/Supervisor_안정화_v34.md
```

기존 개발 이력은 [기준 커밋의 docs](https://github.com/encore-ai-campus/mle-01-final-team1/tree/803a2eb018f1c969ff0b1a59d53c1bc4c1dc258e/docs)에서 확인한다. 멀티에이전트 전체 설계, State, Profile, Memory 및 다른 Agent의 독립 개발 문서는 변경 범위가 아니다.
