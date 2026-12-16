# Supervisor 설계 및 개발 명세

| 구분 | 내용 |
|---|---|
| 프로젝트 | 청년 금융 Multi-Agent 상담 서비스 |
| 문서 버전 | v0.6.3 (시나리오 조합 경계) |
| 작성일 | 2026-12-16 |
| 적용 대상 | `backend/agent/supervisor/` |
| 기준 | main `7f7329d933bc507dc364571a34aa7fde2d3c8ec8` 기반 시나리오 조합 패치 |
| 상태 | 기존 실행 계약 유지; 조합 경계 변경. 실제 모델·Profile·Graph 통합 및 재개 평가 필요 |

이 문서는 이전 Supervisor 설계안, 폴더별 템플릿 설명 및 교체본 README를 대체하는 단일 설계 기준이다. 실행 명세의 원본은 코드의 registry/compiler이며, 이 문서는 그 역할과 연결 계약을 설명한다. 과거 버전의 카탈로그 JSON은 최신 실행 명세가 아니다. 본 버전은 v0.6.2의 구조와 공개 템플릿 ID를 유지하면서 전략 분기의 업무 조합을 분리한다.

## 1. 목적과 설계 원칙

Supervisor는 **사용자 상담을 설계하고 실행을 조정하는 에이전트**이다. 상품·정책 검색 및 금융 수치 계산, 사용자 정보 관리, 최종 답변 생성은 해당 전문 에이전트에 위임한다.

- LLM은 상담 의도, 등록 업무 템플릿, 상담 관계, 경제적 전략 비교 필요성을 의미적으로 선택한다. 서버가 제공한 선택지만 사용하며, 사용자의 원문에 근거한 제약과 지칭 대상을 전달한다.
- 템플릿은 필요한 전문 Agent, 업무별 정보 요구, 표준 요청 양식과 선후행 관계를 코드로 정의한다. LLM이 매 요청마다 필수 프로필 목록이나 전체 DAG를 자유롭게 생성하지 않는다.
- Composer는 선택된 업무의 요구사항을 scope와 단계에 따라 병합한다. Compiler는 확인된 값과 레시피를 결합한다. 실제 실행은 기존 native validator가 승인한 계획만 허용한다.
- 일반 업무 조합과 독립 전략 비교를 구분한다. 상품 후보 여러 개를 비교하거나 상품·정책을 동시에 활용한다고 해서 시나리오를 생성하지 않는다.
- 현재 상담의 정보 및 실행 상태는 공통 Session/MainState를 사용한다. Supervisor는 실행 문맥을, 통합 Profile Agent는 사용자 정보의 의미 해석·검증·갱신 및 장기 기억 관리를 담당한다.
- 전문 검색기의 검색어·검색 방법·검색 내부 도구·후보 평가 방식을 Supervisor가 임의로 대신 결정하지 않는다. 검색된 실제 조건과 Fund의 계산 결과가 금융 근거가 된다.
- 기존 승인, 질문 재개, State·Agent I/O 계약, 작업 결과 검증, 실행 예산 및 사용자별 인증 경계를 보존한다. 가정 조건으로 실제 가입·해지·대출·프로필 저장을 실행하지 않는다.

## 2. 전체 구조와 책임

```mermaid
flowchart TD
    U[사용자 질문] --> S[Chat API / 인증 Session]
    S --> E[Main Graph Entry]
    E --> D[Supervisor: 관계 판단 및 템플릿 선택]
    D --> T[Template Registry / Composer]
    T --> P[통합 Profile: prepare_context]
    P --> C[검증된 문맥 및 요구 충족 상태]
    C -->|필수 정보 부족| Q[기존 추가 질문 / 상담 재개]
    Q -. 다음 턴 .-> S
    C --> B[레시피 / 시나리오 / 실행계획 구성]
    D -->|명확한 공개 조회 및 계산| B
    D -->|보호된 기존 업무 또는 예외| R[기존 제한 Planner]
    B --> V[기존 Plan / Finalize / Plan Validator]
    R --> V
    V --> W[Dispatcher: 선행 작업에 따른 실행]
    W --> A[Product / Policy / Fund]
    A --> K[Collector / Acceptance]
    K -->|남은 작업| W
    K -->|필요한 재계획| R
    K --> F[현재 Final Advice 및 Output Guard]
    F --> O[Chat API 응답 확정]
    O -. 추후 record_memory 연결 .-> P
```

일반 Chat API는 인증된 요청 단위의 통합 Profile 포트를 바인딩한다. 실제 서비스는 필요할 때만 생성한다. 모든 상담이 Profile을 호출하는 것은 아니다. 실제 API의 장기 기억 저장, 신규 전략의 계산 전달, 분기별 Advice 후 종합 실행은 아직 별도 연동 대상이다.

| 구성 | 책임 | 책임 범위 밖 |
|---|---|---|
| Supervisor | 상담 목적 및 관계 판단, 업무/시나리오 선택, 요구 정보·작업 DAG 구성, 계획 검증·실행 상태 조정 | 사용자 정보의 의미 해석·DB 저장, 검색 알고리즘, 실제 금융 계산·거래 |
| 통합 Profile Agent | 현재 State 우선 조회, 사용자 정보 추출·정규화·검증·갱신, 필요한 추가 질문, 동의 기반 저장, 장기 기억 조회/저장 | 업무·시나리오 선택, 전문 Agent 계획 및 추천 순위 결정 |
| Product / Policy | 위임된 목적과 조건에 맞는 검색 및 근거 반환 | 사용자의 임시 조건을 실제 보유 계약으로 등록 |
| Fund | 검증된 입력과 후보 조건에 따른 금융 계산 | 미확인 금액·금리·조건 추정 및 실제 거래 |
| Main Graph / Session | 인증된 State 관리, ID와 revision, 작업 실행·수집, 질문 재개, 수명·동시성·격리 | LLM이 생성한 임의 ID·권한·클라이언트 State 신뢰 |
| Final Advice | 검증된 결과에 따른 선택·비교 및 답변 구성 | 근거 없는 수치/가입 가능성/확정 결과 생성 |

## 3. 코드 구성 및 진입점

```text
backend/agent/supervisor/
├── __init__.py                 # 공개 API 및 기존 경로 호환
├── __main__.py                 # python -m agent.supervisor
├── supervisor_main.py         # 공개 Supervisor 및 CLI 진입점
├── README.md                   # 본 문서 안내
├── engine/                     # 운영 실행 제어
│   ├── controller.py           # TemplateSupervisor
│   ├── executor.py, adaptive_support.py, contract_support.py
│   ├── contracts.py, semantic_contracts.py
│   ├── graph.py, runtime.py, state.py, state_policy.py
│   ├── adaptive_decision.py
│   ├── decision/               # 의미 기반 모델 판단·검증
│   ├── execution/              # native/prepare/recipe 실행 연결
│   └── nodes/                  # Reason / Plan / Finalize 등
├── planning/                   # 업무 템플릿과 시나리오 계획
│   ├── engine.py, adapter.py, allocation.py, candidate_budget.py
│   ├── tasks/                  # 업무 registry, 명령, compiler, recipes/
│   ├── scenarios/              # 전략 registry, compiler, advice_flow
│   └── semantic/               # 선택용 카탈로그 및 Composer
├── context/                    # 상담 문맥·정보 계약
│   ├── collector.py, intake.py, requirements.py, clarification.py
│   ├── continuity/             # 단기 실행 문맥 및 상담 관계
│   └── profile/                # 통합 Profile 요청·반환 검증
├── services/                   # 외부 서비스 어댑터와 검증 도구
│   ├── ports.py, integration.py
│   ├── profile_* / memory.py / advice.py / contract_intake.py
│   ├── scenarios.py, liability_scenarios.py
│   └── llm/                    # 기존 OpenAI 모델 계약
├── testing/                    # 평가 및 개발 지원
│   ├── cli.py, evaluator.py, semantic_judge.py
│   ├── regression/             # 기능 회귀 테스트
│   ├── console/, examples/     # 미리보기 및 가상 예제
│   ├── standalone/            # 초기 독립 구현·미연결 정책 참조
│   └── 기존 계약 테스트 및 평가 JSON
└── .compat/                    # 이전 import 경로 전용 (구현 중복 없음)
```

운영 클래스는 `agent.supervisor.supervisor_main.Supervisor` (`engine.controller.TemplateSupervisor`) 하나이다. 새 코드에서는 정리된 구현 경로를 사용한다. 상위 Graph/API/동료 Agent의 기존 import를 끊지 않기 위해 Supervisor 패키지의 검색 경로에 `.compat/`를 추가한다. 이 디렉터리의 모듈 alias는 실제 모듈 객체를 반환하므로 동일 클래스를 두 번 생성하지 않는다. 패키지 단위의 전달 모듈은 기존 하위 import를 유지한다. 별도의 전역 import hook이나 새 런타임 의존성은 사용하지 않는다. **`.compat/`를 삭제하거나 복사에서 누락하면 기존 import가 실패할 수 있다.** 이 호환 계층은 현재 프로젝트 전반의 사용처 확인 및 통합 테스트가 끝난 뒤에만 축소한다.

| 기존 경로 | 새 구현 경로 |
|---|---|
| `contracts`, `state`, `state_policy`, `runtime`, `graph`, `adaptive_decision` | `engine.*` |
| `core.*` | `engine.*` |
| `nodes.*` | `engine.nodes.*` |
| `node_planning.*` | `planning.tasks.*` |
| `scenario_planning.*` | `planning.scenarios.*` |
| `candidate_budget` | `planning.candidate_budget` |
| `clarification` | `context.clarification` |
| `orchestration.contracts` | `engine.semantic_contracts` |
| `orchestration.decision.*`, `orchestration.execution.*` | `engine.decision.*`, `engine.execution.*` (운영 모듈) |
| `orchestration.templates.*` | `planning.semantic.*` |
| `orchestration.continuity.*`, `orchestration.user_context.*` | `context.continuity.*`, `context.profile.*` (운영 모듈) |
| `tools.*`, `llm.*` | `services.*`, `services.llm.*` |
| `tests.*`, `console.*`, `supervisor_test` | `testing.regression.*`, `testing.console.*`, `testing.cli` |

`orchestration.Supervisor` 및 `orchestration.orchestrator.Supervisor`는 기존 독립 프로토타입 호환 API이며, 운영 MainState Supervisor의 대체 클래스가 아니다. 초기 `native_bridge`, `recovery`, `binding`의 실제 구현은 계속 `testing/standalone/`에 있다. 운영 의미 선택 모듈은 해당 독립 코드를 미리 import하지 않는다. `planning/engine.py`는 기존 controller가 계획 초안 생성에 사용하므로 유지한다.

이번 정리는 최상위 13개 구현/지원 디렉터리와 13개 파일을 5개 구현 영역 + 호환 디렉터리 + 4개 공개/안내 파일로 재배치한다. 기존 구현 본문은 import 및 직접 실행/환경 파일 위치에 필요한 변경을 제외하고 보존한다. 등록 템플릿, 모델 프롬프트, 업무 알고리즘, 계획 계약, 시나리오 및 실행 정책은 변경하지 않는다. 기존 `python -m` 실행 방식은 유지하지만 이동된 파일을 직접 지정하는 실행 명령과 fixture/pytest의 물리적 경로는 새 위치를 사용한다.

## 4. Decision Model과 템플릿

### 4.1 모델의 선택 계약

`engine/decision/selector.py`가 하나의 구조화 선택 응답을 검증한다. 신규 의미 기반 라우팅이 활성화되어 있고 보호 경로가 아닌 상담을 대상으로 한다.

| 출력 항목 | 의미 및 제약 |
|---|---|
| `route` | `template`, `resolve_reference`, `clarify`, `adaptive`, `out_of_scope` |
| `selections` | 최대 4개 서로 다른 등록 업무 ID; 전략 1개와 허용된 선정 업무를 함께 반환 가능; `custom`은 adaptive로 처리 |
| `scenario_branch` | 일반 업무와 상위 전략은 빈 문자열; 선정 업무만 해당 전략의 기존 분기 ID |
| `quote`, `purpose`, `constraints` | 현재 질문의 실제 원문 구간, 간략한 목적, 필수/선호/제외 제약 |
| `info` | 공개 조회 대상명·기관·상품 유형·조회 항목·개수; 원문 근거 검사 후 사용 |
| `reference`, `memory_policy`, `memory_opt_out` | 이전 상담의 지칭과 필요도, 명시적 기억 사용 금지 |
| `excluded_agents` | 전문 업무 전체의 명시적 제외만 적용; 부분 선호는 constraints |
| `continuity` | 활성 상담이 존재할 때만: 관계 유형, 현재 원문 인용, 기존 scenario_id |

모델은 숫자 계산·새 task ID·금융상품/계약 ID·실제 가입 자격·권한·저장 여부·프로필 요구 목록을 자유롭게 작성하지 않는다. 기존 정확한 단일 공개 조회·계산의 빠른 경로, 승인·대기 질문·현재 실행의 재계획 경로는 기존 우선순위를 보존한다. 새 템플릿 라우팅이 전 상담을 강제 지배하는 것은 아니다. 미지원·모호한 선택은 기존 제한된 플래너 또는 확인 질문으로 처리한다.

### 4.2 템플릿의 명세 및 컴파일

`planning/tasks/registry.py`가 업무 등록 원본이다. 의미 선택용 메타데이터는 `planning/semantic/catalog.py`가 이 등록부를 변환한다. `planning/semantic/composer.py`는 선택된 업무의 필수·부가·조건부 정보, 소비자, Memory 정책을 병합한다. `planning/tasks/recipes/`와 `compiler.py`, `commands.py`가 업무별 요청 양식과 연결을 만든다. `engine/controller.py`와 `engine/execution/recipe_runtime.py`는 실제 발행 가능 여부를 판단한다.

예: “매달 43만 원씩 21개월 동안 적금을 넣고 받을 수 있는 청년 지원 정책도 찾아줘.”

| 구성 | 결과 |
|---|---|
| 선택 | `saving_recommendation` + `policy_eligibility` |
| 필수 | 적금 월 납입액, 희망 기간 |
| 부가 | 관련 소득, 나이/생년월일, 취업상태, 지역 등 템플릿이 요청한 범위 |
| 조건부 | 검색된 정책별 가입/지원 조건, 후보 공시의 계산 조건 |
| 기본 Memory | 신규 상담이므로 `none` |
| 실행 | Product 적금 검색, Policy 지원 검색, Fund 납입원금 계산; Product 후보별 만기금 계산은 해당 검색 이후 |

```mermaid
flowchart LR
    P[Product 적금 검색] --> F2[Fund 후보별 만기금 계산]
    F1[Fund 납입원금 계산] --> C[Collector]
    Y[Policy 지원 검색] --> C
    P --> C
    F2 --> C
    C --> A[Final Advice]
```

실제 의존성과 계산 가능 여부는 확보된 사실 및 기존 validator의 결과에 따른다. 조건이 다르거나 아직 확정되지 않은 상품을 억지로 동일 범위로 병합하지 않는다. 복합 템플릿의 직접 실행 승격은 지원되는 명확한 범위에서만 허용한다.

### 4.3 현재 등록된 업무 템플릿 (47개)

다음 표는 기존 v0.6.2 등록 목록에 4개 업무를 통합한 `REGISTRY` 및 `flow_for()` 기준 명세이다. **경로는 등록된 승격 후보/가이드 정책이며, 실제 요청이 모두 추가 LLM 없이 실행됨을 보장하지 않는다.** 담당 Agent는 레시피에 따른 기본 구성으로, 실제 선택된 목표/조건 및 검증 결과에 따라 달라질 수 있다. 동적 필수 정보와 조건부 필드는 컴파일 시점에 확인한다. 전체 필드 및 노드 연결은 `--describe`/`--catalog`를 사용한다.

| ID | 목적 | 기본 Agent | 경로 정책 |
|---|---|---|---|
| `general` | 금융 개념 설명 | 제어/답변 | 검증 후 직접 제출 가능 |
| `public_rate` | 공개 금융상품 금리 조회 | Product | 검증 후 직접 제출 가능 |
| `saving_recommendation` | 맞춤 적금 추천 | Product, Fund | 검증 후 직접 제출 가능 |
| `savings_capacity_planning` | 저축 여력 및 납입 계획 | Fund → Product (요청 시) | 레시피 기반 제한 플래너 |
| `deposit_allocation` | 목돈·비상금 분리 예금 | Product, Fund | 검증 후 직접 제출 가능 |
| `product_eligibility` | 특정 금융상품 개인 자격 검토 | Product | 레시피 기반 제한 플래너 |
| `loan_eligibility` | 전세/기타 대출 자격 검토 | Product, Fund | 레시피 기반 제한 플래너 |
| `policy_eligibility` | 정책 검색·자격 판단 | Policy | 검증 후 직접 제출 가능 |
| `product_policy_combination` | 상품·정책 병행 활용 | Product, Policy, Fund | 검증 후 직접 제출 가능 |
| `context_correction` | 이전 상담 설명·오해 정정 | 제어/답변 | 보호된 기존 경로 |
| `multi_goal_planning` | 다중 목표 저축 | Product, Fund | 검증 후 직접 제출 가능 |
| `maintain_and_add` | 기존 계약 유지 및 추가 가입 | Product, Fund | 검증 후 직접 제출 가능 |
| `contract_switch` | 적금 유지 vs 해지 후 전환 | Product, Fund | 검증 후 직접 제출 가능 |
| `deposit_switch` | 예금 유지 vs 해지 후 재예치 | Product, Fund | 레시피 기반 제한 플래너 |
| `policy_switch` | 기존 계약 vs 정책금융 전환 | Product, Policy, Fund | 레시피 기반 제한 플래너 |
| `loan_repayment` | 대출 유지 vs 조기 상환 | Fund | 레시피 기반 제한 플래너 |
| `loan_refinance` | 대출 유지 vs 대환 | Product, Fund | 레시피 기반 제한 플래너 |
| `debt_vs_savings` | 부채 상환 vs 저축 | Product, Fund | 레시피 기반 제한 플래너 |
| `financial_goal` | 단일 금융 목표 계획 | Fund | 레시피 기반 제한 플래너 |
| `goal_debt_allocation` | 목표 저축·기존 대출 추가상환 배분 | Product, Fund | 분기 초안만 허용 |
| `goal_funding_comparison` | 실제 지출 목표 자기자금·대출 조달 비교 | Product, Fund | 분기 초안만 허용 |
| `liquidity_crisis` | 긴급 유동자금 마련 | Fund | 레시피 기반 제한 플래너 |
| `contract_maturity` | 만기 후 재운용 | Product, Fund | 레시피 기반 제한 플래너 |
| `budget_reallocation` | 소득·지출 변화와 재배분 | Fund | 레시피 기반 제한 플래너 |
| `policy_portfolio` | 복수 정책 활용 | Policy | 레시피 기반 제한 플래너 |
| `profile_update` | 프로필 변경 요청 | 제어/답변 | 보호된 기존 경로 |
| `custom` | 비정형·혼합 상담 | 제어/답변 | 보호된 기존 경로 |
| `simple_calculation` | 입력 조건으로 적금·예금 이자 계산 | Fund | Fund 직접 경로 후보 |
| `product_based_calculation` | 실제 상품 조건 기반 계산 | Product → Fund | 레시피 기반 제한 플래너 |
| `policy_benefit_projection` | 정책 혜택 반영 재무 계산 | Policy, 필요 시 Product → Fund | 레시피 기반 제한 플래너 |
| `savings_principal` | 적금 원금 계산 | Fund | Fund 직접 경로 후보 |
| `deposit_allocation_calculation` | 보유금과 비상금 분리 계산 | Fund | Fund 직접 경로 후보 |
| `loan_payment_calculation` | 가정 대출의 상환액 계산 | Fund | Fund 직접 경로 후보 |
| `cashflow_calculation` | 월 현금흐름 계산 | Fund | Fund 직접 경로 후보 |
| `net_worth_calculation` | 순자산 계산 | Fund | Fund 직접 경로 후보 |
| `debt_burden_calculation` | 월 부채 상환 부담률 계산 | Fund | Fund 직접 경로 후보 |
| `housing_gap_calculation` | 전세보증금 부족액 산술 계산 | Fund | Fund 직접 경로 후보 |
| `goal_gap_calculation` | 목표자금 부족액 계산 | Fund | Fund 직접 경로 후보 |
| `fixed_rate_comparison` | 지정 금리 두 가지의 만기금 비교 | Fund | Fund 직접 경로 후보 |
| `product_facts_lookup` | 특정 금융상품 공개 조건 조회 | Product | Product 직접 경로 후보 |
| `policy_facts_lookup` | 특정 정책 공개 내용 조회 | Policy | Policy 직접 경로 후보 |
| `product_lookup` | 특정 상품 조회 | Product | Product 직접 경로 후보 |
| `product_search` | 일반 상품 검색 | Product | Product 직접 경로 후보 |
| `institution_products` | 금융기관별 상품 조회 | Product | Product 직접 경로 후보 |
| `policy_lookup` | 특정 정책 조회 | Policy | Policy 직접 경로 후보 |
| `policy_search` | 일반 정책 검색 | Policy | Policy 직접 경로 후보 |
| `info_compare` | 상품·정책 정보 비교 | Product, Policy | 검색 전용 직접 경로 후보 |

기존 업무와 동일한 수평적 선택 및 Registry/Compiler를 사용한다. 자격·저축 여력 레시피는 `recipes/savings.py`, 실제 상품 및 정책 효과 계산은 `recipes/calculations.py`에 위치한다. 대상 식별은 `context/continuity/session.py`, 공통 명령은 `planning/tasks/commands.py`, 실행 계획 검사는 `engine/execution/recipe_runtime.py`에서 처리한다. 직전 인증 상담의 단일 후보 식별자는 참조할 수 있으나 과거 금리·지원금을 현재 확인값으로 승계하지 않는다. 표시 순번의 계약이 검증되지 않으면 "두 번째 상품" 등을 임의 매핑하지 않는다. 신규 업무는 기존 제한 Planner를 거치며 직접 승격하지 않는다. 기존 평가기 및 골든셋은 유지한다.

## 5. 시나리오와 복합 업무

시나리오는 같은 목표에 대해 **서로 대체되는 경제적 전략**을 비교할 때만 사용한다. 분류는 기존 47개 공개 의도 ID와 단일 Decision 호출을 유지한다. 별도 분기별 분류 호출은 없다. 일반 35개와 전략 비교 12개의 ID를 추가하거나 삭제하지 않는다.

**조합 계약:** `planning/scenarios/composition.py`는 기존 native 계약/현금흐름 전략 9종의 분기별 필수 업무, 조건부 업무와 선정 가능 업무를 관리한다. `planning/tasks/work_units.py`는 일반 레시피와 시나리오가 공유하는 검색·계산 요청 조각이다. 공개 상담 전체를 다른 금액 범위에 억지로 재호출하지 않고, 재사용 가능한 작업 단위를 조합한다. 기존 계약의 만기·환급금 계산은 신규 적금 계산과 의미가 다르므로 전용 목적을 보존한다.

| 업무 종류 | 결정 및 실행 |
|---|---|
| 필수 | 서버 등록부가 분기·업무·의존성을 고정한다. 기존 task ID와 지시문, native 승인 경로 유지. |
| 조건부 | 계약명 확인 시 기존 약정의 공개 조건 조회. 해당 작업 생략 시 관련 의존성도 제거. |
| 선정 | 최초 Decision 응답에서 `scenario_branch`와 명시적 추가 공개 조회 업무를 선택한다. 분기별 허용 목록·인용·대상 검증 후 실제 기존 정보 템플릿을 컴파일한다. |
| 제한 | 시나리오 중첩, 임의 금융 계산 추가, 과거 대상 추측, 명시적으로 제외한 Agent, 다른 분기 결과 혼용 금지. |

`engine/execution/scenario_options.py`는 신규 의미 분류 경로에서 선정 업무를 native `submit_plan`에 서버가 결합한다. 전략의 등록 분기와 필수 업무 역할을 확인하고, 선정 업무는 같은 분기에만 배정하며 비교용 수치의 선행 계산에 연결하지 않는다. 동일 공개 대상·필드·조건이 이미 조회되는 경우 재사용한다. task ID를 서버에서 부여하고 기존 plan/후보 예산 검증을 통과해야 발행한다. 안내용 blueprint는 실행 권한이 아니다. 일반 상담·기존 단일 전략의 보호/직접/재개 경로는 유지한다.

선정 업무는 첫 안전 범위로 공개 상품·정책 사실 조회 및 일부 전략의 보조 정책 검색만 허용한다. 개인별 추가 금융 계산, 추가 전략, 임의 후보 금액 연동은 별도 검증이 필요하다. `fixed_rate_comparison`은 기존 지정 금리 산술 전용 경로를 유지하며 선정 업무는 금지한다. 신규 전략 2종의 `guidance_only`도 그대로 유지한다. 보호된 기존 계약/재개 경로 및 질문 후 선정 업무 상태 보존은 이번 패치의 확장 범위가 아니므로 후속 통합 평가 대상이다.

상담 흐름: Decision(전략 + 선정 업무) → 서버 조합/기존 Profile 요구 통합 → native 계획 검증 → 평탄화된 DAG → 검증된 결과의 Final Advice 종합. 기존 제한 Planner가 필요한 경로에서는 추가 계획 호출이 여전히 가능하다. 하나의 계획 안에서 적금과 정책을 함께 활용하거나 여러 저축 목표를 동시에 달성하는 일은 기본적으로 분기 대상이 아니다. `planning/scenarios/registry.py`가 분기 의미/라벨/검증 조건, `compiler.py`가 구조 명세, `planning/tasks`이 분기별 업무 명령을 담당한다.

| 전략 ID | 분기 | 현재 발행 정책 |
|---|---|---|
| `contract_switch` | 기존 계약 유지 / 해지 후 재운용 | 기존 native 검증 경로 |
| `deposit_switch` | 기존 계약 유지 / 해지 후 재운용 | 기존 native 검증 경로 |
| `policy_switch` | 기존 계약 유지 / 정책금융상품으로 전환 | 기존 native 검증 경로 |
| `loan_repayment` | 기존 상환 유지 / 조기상환 | 기존 native 검증 경로 |
| `loan_refinance` | 기존 대출 유지 / 대환 대출 | 기존 native 검증 경로 |
| `debt_vs_savings` | 저축 우선 / 부채 상환 우선 | 기존 native 검증 경로 |
| `goal_debt_allocation` | 저축 우선 / 저축·추가상환 병행 / 추가상환 우선 | 초안만 허용 (guidance_only) |
| `goal_funding_comparison` | 자기자금·저축으로 마련 / 자기자금 + 부족분 조달 | 초안만 허용 (guidance_only) |
| `liquidity_crisis` | 가용 현금 사용 / 기존 계약 해지 등 자금 마련 | 기존 native 검증 경로 |
| `contract_maturity` | 만기 후 유동자금 보관 / 만기 후 재예치 | 기존 native 검증 경로 |
| `budget_reallocation` | 기존 계약 유지 / 허용 범위 내 납입·예산 조정 | 기존 native 검증 경로 |
| `fixed_rate_comparison` | 금리 A / 금리 B | 기존 native 검증 경로 |

- 한 상담 최대 3개 시나리오, 각 시나리오 고유 `scenario_id`; 서로 다른 분기의 계산·검색 결과를 교차 전달하지 않는다.
- 같은 기간/비용/금리·과세 기준, 실제 계약과 가정, 현재 원금과 해지 환급금, 기존 의무 상환 및 수수료를 구분한다. 공유 작업은 기존 validator가 허용한 공통 공개 사실 조회에 한한다.
- `goal_debt_allocation`: 동일 월 여유예산을 저축과 기존 대출 **추가상환**에 배분한다. 100:0, 50:50, 0:100은 비교용 가상 표본이며 최적 비중이 아니다.
- `goal_funding_comparison`: 실제 지출 목적의 자금을 자기자금/저축과 확인된 부족액 조달로 비교한다. 순저축 목표에 신규 대출금을 합산하지 않는다. 실제 대출 실행이나 승인 보장은 하지 않는다.
- 위 신규 전략 두 개는 `guidance_only`이다. Dispatcher/Fund의 분기별 수치 전달 및 조건부 검색 검증이 끝나기 전 자동 실행하지 않는다. 사용자 지정 70:30/30:70과 같은 분기·비율 우선 적용은 현재 미완성이다.
- `multi_goal_planning`과 `financial_goal`은 로드맵, `product_policy_combination`과 `maintain_and_add`는 상호 보완 업무로 정의한다. 상품 후보 비교는 기존 candidate fan-out을 사용한다.

### 5.1 Final Advice 연결 및 검증 경계

```mermaid
flowchart TD
    K[Collector: 검증된 결과] --> D{실제 대안이 2개 이상인가}
    D -->|아니오| A[단일 Final Advice]
    D -->|예| B1[전략 A 독립 Advice]
    D -->|예| B2[전략 B 독립 Advice]
    D -->|필요시| B3[전략 C 독립 Advice]
    B1 --> S[종합 Final Advice]
    B2 --> S
    B3 --> S
    A --> O[응답 검증 및 제공]
    S --> O
```

`planning/scenarios/advice_flow.py`는 `describe_advice_flow`, `build_advice_handoff`, `prepare_synthesis`로 단계/입력/종합 식별자 계약을 제공한다. 단일 상담 또는 한 개 선택된 전략은 한 Advice만 사용한다. 실제 대안이 2개 이상이면 각각의 현재 승인 결과로 독립 Advice를 생성하고 그 결과를 종합하는 것이 목표이다.

- 현재 `describe_advice_flow`의 `execution_authorized`는 false이다. `build_advice_handoff`는 기존 Final Advice resolver를 재사용하도록 작성했으나 실제 resolver/Graph 통합 실행은 미검증이다.
- 결과는 `consultation_id`, `turn_id`, plan revision, task/run/scenario ID와 승인 상태를 일치시켜 분리한다. 공통 공개 사실만 검증된 직접/간접 의존성을 통해 공유한다. 실패·제외·누락을 유지한다.
- `prepare_synthesis`는 분기 Advice의 현재 실행 식별자와 누락 여부를 검사한다. `ranking_authorized=false`; 분기별 문장만으로 수치 순위를 정하지 않는다. 동일 기준 및 근거의 비교 가능성은 기존 비교 알고리즘과 실제 출력 검증을 통과해야 한다.
- 현재 Final Advice는 기존 단일 Graph 진입점에서 개별 평가 후 시나리오를 종합한다. 이번 조합 패치는 기존 task/run/scenario ID 계약을 유지한다. 선정 업무의 하위 템플릿별 명시적 Advice binding은 별도 연동 검증 대상이며, 이 문서의 변경만으로 실제 통합 실행 검증이 완료된 것은 아니다.

## 6. 통합 Profile·Memory 계약

### 6.1 책임과 정보 범위

Supervisor는 템플릿에서 요구하는 정보의 종류 및 scope를 정의한다. Profile은 현재 State와 검증된 답변을 우선 확인하고, 필요한 실제 사용자 정보를 조회/추출/정규화한다. 부족한 부가 정보 때문에 전체 상담을 중단하지 않으며, 관련 없는 정보 및 동일 질문의 반복을 방지한다. 상담 전용 값, 가상 시나리오 가정, 실제 영속 Profile을 구분한다. 영속 저장은 사전 동의와 인증·검증·트랜잭션을 담당하는 Profile 서비스의 권한이며 Supervisor가 수행하지 않는다.

요구 항목의 식별자는 `(scope, field)`이다. 동일한 `term_months`라도 신규 적금과 예금의 기간을 하나로 합치지 않는다. `authenticated_profile` 범위에서 같은 필드는 필요한 소비자에게만 공유한다. `stage`는 언제 필요한지, `kind`는 검증 유형, `source`는 사용자/카탈로그 등 확인 근거, `consumers`는 사용하는 업무를 나타낸다. 필수와 부가가 같은 scope의 동일 필드로 충돌하면 필수 요구가 우선한다. 카탈로그 누락이나 조회 실패를 사용자의 미답변으로 바꾸지 않는다.

### 6.2 `prepare_context` 입출력

`api/chat.py`는 기존 `bind_authenticated_ports` 호출 후 `services/chat_context.py`의 `bind_chat_context`로 인증된 사용자·상담·turn·현재 발화를 고정한다. 필요 시 Profile의 `create_unified_profile_agent`와 팀원이 구현한 `bind_supervisor_context_port`를 사용한다. `context/profile/profile_contract.py`의 `VERSION = 'profile.prepare_context.v1'`은 기존대로 유지한다. 요청/응답 변환을 Supervisor에서 중복 구현하지 않는다. 기존 `resolve_context` 및 분리된 Profile/Memory 포트는 보호된 상담·기존 실행계획·개발용 호환 경로로 유지한다. 호출 오류는 기존 분리형 저장/조회로 자동 재시도하지 않는다.

요청 필드:

| 항목 | 용도 |
|---|---|
| `contract_version`, `operation` | 버전, `prepare_context` |
| `request_id`, `consultation_id`, `turn_id` | 인증된 서버에서 부여하는 식별자 |
| `template_ids`, `consultation_purpose`, `objectives` | 업무 및 상담 목적 |
| `user_query`, `latest_user_message` | 원문 및 현재 입력 |
| `required_fields`, `optional_fields`, `conditional_fields` | scope/field/stage/kind/source/label/consumers를 포함하는 요청 항목 |
| `known_information`, `validated_answers` | 이미 확보한 정보와 검증된 답변; 이전 값은 이전 출처를 보존 |
| `memory_policy`, `memory_required`, `memory_purpose`, `memory_scopes` | 기억의 필요성 및 활용 범위 |
| `allow_long_term_memory`, `allow_user_question` | 기억 활용 및 추가 질문 범위 |

응답 필드:

| 항목 | 용도 |
|---|---|
| `contract_version`, `request_id`, `consultation_id`, `turn_id` | 요청과 정확히 일치해야 함 |
| `status` | `ready`, `ready_with_gaps`, `waiting_for_user`, `failed` |
| `resolved_information` | scope, field, value, source, source_ref 및 필요한 경우 현재 원문 quote |
| `missing_information` | scope, field, status; 실제 누락/무효/모호/충돌/거부/실패/권한 거부/사용 불가 구분 |
| `memory_context` | scope, retrieval_status, reference_status, items, reference_summary |
| `pending_questions` | 필요한 필드 및 범위, 질문 초안. 실제 질문 ID와 답변 검증은 서버가 관리 |
| `profile_updates` | field, value, status, source_ref; DB 성공 여부를 실제 반환값과 일치시킴 |

현재 입력 출처는 `current_message`, `user_confirmation`, `authenticated_profile`, `validated_session`, `derived` 등으로 구분된다. 현재 구조화 답변은 임의 덮어쓰지 않는다. 이전 값과 출처를 임의로 바꾸지 않으며, 현재 발화의 신규 값은 현재 turn 및 실제 인용과 연결한다. DB 저장 성공은 `saved/updated` 영수증 및 일치하는 인증 Profile 반환으로 확인해야 한다. 조회 실패나 동의 거부를 저장 성공으로 표시하지 않는다.

요청·응답의 전체 필드와 형식은 해당 모듈 및 `testing/regression/test_profile_prepare_contract.py`가 기준이다. 다음은 현재 상담 내 이전 값 확인의 관련 항목만 나타낸 예시이다.

```json
{
  "operation": "prepare_context",
  "template_ids": ["saving_recommendation"],
  "latest_user_message": "그럼 70만원으로?",
  "memory_policy": "none",
  "known_information": [
    {"scope":"template:saving_recommendation","field":"monthly_contribution_krw","value":500000,"source":"validated_session","source_ref":"turn_previous"},
    {"scope":"template:saving_recommendation","field":"term_months","value":24,"source":"validated_session","source_ref":"turn_previous"}
  ]
}
```

Profile은 월 70만 원을 현재 사용자 입력으로 확인하고, 24개월은 변경되지 않은 이전 값임을 확인한 뒤 반환할 수 있다. 이때 70만 원에는 현재 turn과 원문 인용, 24개월에는 원래 이전 source_ref를 유지한다. 위 JSON은 전체 wire payload가 아니다. 실제 식별자는 서버가 생성한다.

### 6.3 운영 그래프 연결 및 추가 질문 재개

인증된 Chat API → `bind_chat_context` → Supervisor 템플릿 선택/Composer → `prepared_runtime.prepare` → Profile `bind_supervisor_context_port` → `decode_response` → 검증된 MainState 패치 → `plan_validator`/`ask_user` → Dispatcher → 전문 Agent → Collector → Final Advice. 공개 조회, 이미 충족된 순수 계산, 기존 승인·실행계획 보호 경로는 보존한다.

- Profile의 필수 질문은 재판단 LLM 없이 기존 `pending_input`으로 발행한다. 안전하게 표현 가능한 신규 질문에 한해 기존 `consultation_context.profile_preparation`에 서버 검증된 템플릿 경로를 보관하고, `consultation_followup_final.prepare_turn`이 같은 원래 상담에서 복원한다. 답변이 모두 해결된 경우 재분류 없이 원래 요구 정보와 검증된 답변을 새 turn의 통합 포트에 전달한다. 기존 작업계획, 분기 질문 및 승인 경로는 기존 로직 유지.
- `memory.scoped_context`는 검증된 업무별 과거 참조로만 저장한다. 기존 `retrieved` 추천/검색 입력으로 평탄화하지 않는다. 기존 최상위 MainState 스키마에 Key를 추가하지 않는다.
- 복수 업무의 동일 필드 충돌은 독립 scope를 보존하며 공통 입력으로 합치지 않는다. 현행 Profile 필드 별칭과 순수 계산의 동명 입력 충돌은 기존 계산 질문 경로로 제한한다.
- 통합 `prepare_context`는 Profile 쪽 `allow_save=False` 계약을 유지한다. 명시적 프로필 등록·수정의 기존 인증/동의/승인 경로는 계속 작동한다. `record_memory`의 실제 검증된 이벤트 발행과 임베딩 후처리는 이 입력 전달 패치에서 활성화하지 않는다.

### 6.4 Memory 조회/저장

| 정책 | 적용 |
|---|---|
| `none` | 신규 일반 추천·조회·계산 및 동일 활성 상담의 조건 변경에서는 기본 미사용 |
| `if_relevant` | 과거 참조가 도움이 되지만 조회되지 않아도 독립 상담이 가능할 때 |
| `required` | 이전 상담의 지칭 대상 확인 없이는 요청을 해결할 수 없을 때 |

`required`는 지칭 대상 해결의 필요성을 의미하며, 매번 DB 검색을 강제하는 의미가 아니다. 검증된 현재 세션/스냅샷으로 충분할 수 있다. 과거 기록을 현재 금융 조건·실제 보유 계약·현재 금리/정책 자격으로 자동 승계하지 않는다. 장기 기억은 상담 연속성 목적에만 사용하며 신규 상품 검색 필터·리랭킹에 과거 선호를 자동 적용하지 않는다. 명시적 기억 사용 금지, 인증 및 조회 상태를 존중한다. 과거 추천을 현재와 비교할 때는 현재 검색 근거를 다시 확인한다.

통합 Profile 계획은 `consultation_summary`, `recommendation`, `user_decision` 세 종류의 기억을 관리한다. 메타데이터·벡터 검색, 저장 정책, DB 마이그레이션, 이벤트 중복 방지는 Profile 내부 개발 범위이다. `record_memory`는 Supervisor 포트 등록만 제공하며 실제 Chat API 응답 확정 이후의 호출은 연동이 필요하다. 가상 비교 조건이나 추론된 선호를 실제 Profile/결정으로 저장하지 않는다. 기억 조회·저장 실패는 독립 상담이 가능한 경우 전체 응답 실패로 확대하지 않는다.

### 6.5 장기 기억 저장 메타데이터

Supervisor의 검증된 반환 경계에서 기존 `MainState.memory_candidates`에 최대 한 개의 저장 판단용 메타데이터를 게시한다. 새 MainState 최상위 Key 및 추가 LLM 호출은 없다. Profile Agent에 저장 명령이나 동의 여부를 전달하는 계약이 아니다.

```json
{"memory_candidates": [{"consultation_kind": "recommendation", "consultation_purpose": "월 납입 적금 추천", "is_hypothetical": false}]}
```

- `consultation_kind`: 등록 템플릿 기반 매핑. 금융 전략/로드맵이 포함된 경우 금융 계획이 우선하며 단순 공개 조회/산술은 개인화 추천으로 확대하지 않는다.
- `consultation_purpose`: 검증된 `intent.purpose` 재사용.
- `is_hypothetical`: 기존 Decision 응답에 실제/가상/불명확 판단과 원문 근거를 추가한다. 기존 응답 형식은 불명확으로 호환된다. 저장 금지 또는 기억 사용 금지, 불명확, 근거 없음은 후보를 생성하지 않는다. 실제 사용자의 미래 계획 및 전략 비교 자체는 가상 상담이 아니다.
- 별도 분류를 생략하는 기존 직접/보호 경로는 실제 여부를 확정할 수 없으면 저장 후보를 만들지 않는다. 검증된 통합 Profile 질문 재개는 구조화 답변에 한해 원래 판단을 복원하고, 자유 서술 답변은 가상/저장 의사가 달라질 수 있으므로 안전하게 생략한다. 동일 turn의 실행 재계획은 후보를 유지하되 신규 turn에서는 기존 초기화 계약을 적용한다.
- 호출자는 상담 완료/부분 완료 및 Final Advice 검증, 인증된 owner와 현재 turn, 안정적인 event ID를 확인한 뒤 기존 Profile·Memory의 `record_memory` 정책에 위 세 값을 전달한다. 후보가 없으면 저장을 생략한다. 사용자 의사결정 이벤트, PostgreSQL 쓰기 및 임베딩은 별도 Profile 운영 연동이다.

## 7. 단기 기억과 연속 상담 (v0.6)

공통 Session/MainState 안에서 책임을 구분하며, 신규 DB 또는 사용자별 전역 캐시를 추가하지 않는다. `context/continuity/session.py`의 `capture_active`는 검증된 Advice와 실행계획이 있는 완료 상담의 등록 업무 ID, 목적, 이전 turn ID, 시나리오 라벨/ID, 허용된 사용자 보고값 참조를 보존한다. 실패/대기/미검증 결과는 신규 활성 스냅샷으로 확정하지 않는다. `attach_active`는 기존 인증 세션, 새 turn, 계획 전 상태인지 확인하고 `consultation_context.active_consultation_v1`에 참조를 전달한다. 기존 facts를 직접 복사하지 않는다.

| 관계 | 선택 동작 |
|---|---|
| `new` | 독립 상담. 이전 상담 전용 입력 자동 승계 금지 |
| `continue` | 동일 템플릿 유지, 필요한 진행/설명 |
| `revise` | 동일 템플릿 유지, 현재 조건 변경 해석은 Profile |
| `extend` | 기존 템플릿 전체 + 추가 업무 선택 |
| `select_scenario` | 서버가 제시한 기존 분기 ID 확인 후 인증된 advice snapshot 경로 사용 |
| `clarify` | 대상·목적이 모호하여 확인 필요 |

활성 상담이 있을 때만 Decision Model schema에 `continuity`를 추가한다. 모델에는 요약 목적, 등록 업무 ID, 시나리오 라벨, 확보 필드 이름 및 제한된 최근 대화가 전달되며 이전 숫자 전체/DB 스냅샷/Agent 결과 본문을 활성 스냅샷에서 그대로 제공하지 않는다. 최신 질문이 “그럼 70만원으로?”처럼 명확한 동일 업무 변경이라면 기존 템플릿을 유지하고 Profile이 기존 기간 및 변경 금액을 확인하도록 한다. “정부 지원도 찾아줘”는 기존 업무에 정책 업무를 추가할 수 있다. “다른 질문인데 신용대출 알려줘”는 새 업무로 판단한다.

**현재 값 승계 지원 범위:** 단일 적금 또는 예금과 선택적인 정책 업무의 명확한 동일 범위만 지원한다. 이전 값은 `known_information`으로 전달하고 Profile이 정확한 값과 이전 출처를 확인한 경우에만 반영한다. 복수 계약·서로 다른 금액/기간 scope·분기별 가정·파생값·영속 Profile·보유 계약은 자동 승계하지 않는다. 현재 값, 실제 사용자 변경, 거부 및 실패는 원래 출처와 상태를 존중한다. 통합 Profile 포트가 없으면 새 승계 경로를 강제 적용하지 않는다.

기존 질문 ID와 실행 중 재계획, pending search 재사용 경로는 유지한다. 완료된 상담의 과거 결과를 새 turn의 현재 결과로 재사용하거나 시나리오별 실행 결과를 자동 병합·재계산 범위 최적화하는 기능은 아직 구현하지 않았다. 기존 분기 선택은 재계획/스냅샷 검증 경로를 활용한다. 세션의 기존 만료 및 인증 범위를 벗어나는 기억은 통합 Profile의 장기 기억 담당이다.

### 7.1 Session 최소 연결

완료 상담을 다음 턴에 연결하려면 기준 원본 `backend/api/consultation_sessions.py`에 기존 v0.6의 6줄 연결이 필요하다. 이미 연결했다면 다시 적용할 필요가 없다. 기존 `orchestration.continuity.session` import도 호환 경로로 동작하며, 새로 연결할 때는 다음 정리된 경로를 사용한다. 이 ZIP은 Supervisor 폴더만 제공하므로 상위 API를 덮어쓰지 않는다. 기준 원본 Git blob은 `06fb6755234523dc39546e1cd7e1fe8b74598add`이다.

`_Session` 데이터 클래스에서 `continuation` 필드 다음에 추가한다.

```python
    active_consultation: dict | None = field(default=None, init=False)
```

`prepare_turn`에서 기존 pending/역사적 답변 처리 이후, `state['consultation_context'] = context` 직전에 추가한다.

```python
        if not continuation:
            from agent.supervisor.context.continuity.session import attach_active
            context = attach_active(context, self.active_consultation, state)
```

`commit`에서 대기가 아닌 분기 내부의 기존 `_verified_snapshot` 저장 처리 뒤에 추가한다.

```python
            from agent.supervisor.context.continuity.session import capture_active
            self.active_consultation = capture_active(result)
```

위 코드는 기존 세션 패치의 동일 동작을 새 import 경로로 표현한 것이다. 실제 팀원 API가 변경되었으면 해당 위치와 기존 상태 계약을 확인하여 합친다. 인증된 owner scope, checkout, TTL, 동시성, pending continuation은 변경하지 않는다. 이번 격리 환경에서는 실제 API/Session 전체 연동을 검증하지 못했다.

## 8. 실행 검증과 안전한 복구

실제 작업은 `MainState.execution_plan`의 등록 task와 `depends_on`을 기준으로 실행한다. Product/Policy/Fund만 전문 작업 Agent로 등록하며, 제어·Advice·검수 노드를 가짜 전문 Agent task로 삽입하지 않는다. 기존 contract·plan validator와 candidate validator가 ID, DAG, 분기 범위, 의존성 및 후보 한도를 검사한다. 기본 추천 후보는 검색별 최대 3개를 목표로 하고, 기존 전체 후보 제한을 준수한다. 실제 상위 제한/예산이 우선하며 후보를 임의로 만들어 채우지 않는다.

결과는 task/run/revision/scenario 및 acceptance 검증을 통과해야 현재 결과로 사용할 수 있다. 유효한 부분 결과는 유지하되, 누락을 성공으로 바꾸지 않는다. 미등록 Agent, 권한 오류, 검증 오류, 실제 사용자 입력 부족과 카탈로그 근거 부족을 구별한다. 기존 Collector/Recovery와 예산 제한을 재사용한다. `testing/standalone/recovery.py`는 분류 정책 참조 구현이며 운영 Collector 자동 재시도와 새 연결이 완료된 것이 아니다. 기존 동작을 강제로 대체하지 않는다.

## 9. 사용 및 개발 환경

ZIP에는 `supervisor/` 한 폴더만 들어 있다. 기존 `backend/agent/supervisor/`를 백업 후 삭제하고 압축 내부 `supervisor/`를 그 위치에 그대로 옮긴다. `.compat/`를 포함해 전체 폴더를 복사해야 한다. 별도 조립기나 적용 스크립트는 필요 없다. 제공하는 `SUPERVISOR.md`는 저장소 `docs/SUPERVISOR.md`에 배치하고 이전 Supervisor 설계 문서를 대체한다. 기존 `.env`, 가상환경, 상위 Graph/API, DB 및 다른 에이전트는 그대로 둔다. 완료 상담의 단기 문맥 기능에 필요한 기존 세션 연결은 7.1절을 참고한다. GitHub 원격 브랜치와 CI/CD를 변경하지 않았다.

기존 backend 가상환경에서 다음을 실행한다.

```powershell
cd backend
# 등록부에서 현재 명세를 직접 확인 (고정 카탈로그와 혼용 금지)
python -m agent.supervisor --list
python -m agent.supervisor --describe saving_recommendation
python -m agent.supervisor --catalog
# 기존 미리보기 및 실제 평가/회귀
python -m agent.supervisor --preview --question "월 37만원씩 18개월 적금 추천해줘" --json
python -m pytest -q agent/supervisor/testing/test_contracts.py agent/supervisor/testing/regression
# 기존 및 정리된 평가 CLI (둘 다 모듈 실행 지원)
python -m agent.supervisor.testing.cli --list
# python -m agent.supervisor.supervisor_test --list
```

기존 `supervisor_test.py`를 직접 실행하는 대신 `testing/cli.py`를 직접 실행하거나 위 모듈 명령을 사용한다. 예제의 실제 파일 위치도 `testing/examples/`로 이동했다. 기존 물리적 테스트 디렉터리를 지정하는 스크립트가 있다면 `testing/regression/`로 바꾼다.

### 9.1 최소 환경 설정과 모델 역할

실제 웹과 Supervisor 실호출 CLI는 `Supervisor.from_env()`를 사용한다. 기존 `OPENAI_API_KEY`, `OPENAI_MODEL`만으로 템플릿 우선 경로를 구성하며 모델 ID는 코드에 고정하지 않는다. `services/llm/model_settings.py`가 두 역할의 모델 상속을 관리한다. 빈 값도 미설정으로 처리한다.

| 역할 | 모델 결정 순서 |
|---|---|
| Decision (등록 템플릿·상담 관계·시나리오 선택) | `SUPERVISOR_DECISION_MODEL` → `OPENAI_MODEL` → 기존 planning-only 배포의 `SUPERVISOR_PLANNING_MODEL` |
| Planner (복잡한 계획·예외·기존 추가질문 해석) | `SUPERVISOR_PLANNING_MODEL` → `OPENAI_MODEL` |

두 `SUPERVISOR_*_MODEL`은 선택적 override이다. Decision override는 `supervisor_route` 계약 전용이다. 기존 정보 분류, 미리보기 분류, 추가질문 해석 및 명시 주입하는 `ContextDecisionModel`의 다른 스키마에는 Planning 모델을 사용한다. 기존 추가 context preflight 모델은 코드에서 `context_model`을 명시 주입하는 경우만 실행한다. 기본 fallback Planner 및 정보 조회 기능은 보존한다. 실제 파인튜닝된 로컬 모델을 연결할 때에는 모델명과 함께 Decision 호출 어댑터를 구현해야 하며, 이 패치는 로컬 추론 서버를 자동 연결하지 않는다.

`SUPERVISOR_SEMANTIC_ROUTING_ENABLED`를 설정할 필요는 없다. 기존 명시적 `false`는 롤백 용도로 계속 지원한다. `SUPERVISOR_ADAPTIVE_ENABLED=false` 역시 기존 전체 adaptive 경로 opt-out으로 지원한다. 모의 Planner 주입은 환경변수 `true`만으로 실제 API 호출을 발생시키지 않는다. 실호출 CLI와 웹이 동일 factory를 사용하되, 기존 `testing/cli.py`의 평가기는 별도의 legacy Planner 평가(모의/명시 주입)를 유지한다.

| 기존 선택적 튜닝 변수 | 코드 기본값 |
|---|---:|
| `CONSULTATION_SOFT_DEADLINE_SECONDS` | 120 |
| `CONSULTATION_TERMINAL_RESERVE_SECONDS` | 15 |
| `CONSULTATION_TERMINAL_RESERVE_CALLS` | 1 |
| `CONSULTATION_MAX_LLM_CALLS` | 18 |
| `SUPERVISOR_MAX_REASON_CALLS` | 6 |
| `SUPERVISOR_MAX_TOOL_CALLS` | 4 |

위 값은 기존 `ExecutionBudget.from_env()`와 `AdaptiveSupervisor`에 정의된 기본값을 사용한다. `.env.example`에서는 중복 기본값을 제거하되 기존 환경의 개별 override는 계속 적용한다. DB, 인증, Neo4j, Langfuse와 타 Agent 설정은 이 패치의 범위 밖이다.

CLI의 `semantic_routing_enabled`, `decision_model`, `decision_llm_calls`, `planner_llm_calls`, `execution_budget.diagnostics`로 경로를 확인한다. `llm_calls`는 공용 budget에 예약된 HTTP 호출 수이다. `llm_usage`와 `llm_usage_totals`는 기존 Planner 토큰 기록만 포함하며 `llm_usage_scope=planner_only`로 구분한다. 분류 자체의 토큰량까지 기록하지 않으므로 전체 토큰을 의미하지 않는다. fast/보호/실패 fallback 경로에서는 Decision 호출이 생략될 수 있다. 실제 API 결과 및 전체 회귀는 별도 검증한다. 미리보기/fixture 테스트는 실제 검색, 금융 계산, Profile 저장 또는 운영 상담 성공을 뜻하지 않는다.

## 10. 구현 현황 및 검증

| 항목 | v0.6.2 현재 상태 |
|---|---|
| 의미 기반 업무 템플릿 선택 및 상담 관계 | native 선택 경로 연결; 실제 Luna 호출 미검증 |
| 47개 업무 registry / 12개 비교 유형 | 기존 43개 보존, 4개 업무 통합; 실제 연동 검증 필요 |
| 일반 조합과 독립 전략 분리 | 등록 레시피 및 검증 경계 구현 |
| 통합 `prepare_context` | Chat API의 인증 포트와 Profile v1 Adapter 연결, 전체 로컬/실서비스 검증 필요 |
| 단기 기억 | 공통 State용 참조 구현, API 6줄 연동 필요; 동일 범위의 제한적 값 승계 |
| 사용자 지정 전략 비율 및 다양한 표현 | 일부 파서 누락 및 기본 비율 우선 문제 남음 |
| 신규 목표 배분/조달 | guidance_only, 실제 수치·검색 연결 검증 필요 |
| 분기별 Advice → 종합 Advice | 단계/입출력 계약 제공, 실제 Final Advice/Graph 실행 미연결 |
| 장기 기억 저장 | `memory_candidates` 메타데이터 전달 구현, 검증된 완료 이벤트의 `record_memory` API 호출은 Profile 연동 범위 |
| 기존 실행/검증/승인/질문·재계획 | 보존; 부모 프로젝트 전체 회귀 미검증 |

이번 정리판에서 기존 v0.6 기능·연동 경계 테스트 74개와 구조/호환 검사 9개를 다시 실행해 **83개 통과**를 확인했다. 독립 프로토타입 fixture 테스트 52개도 별도로 통과했다. 기존 구현 본문을 import 및 직접 실행/환경 파일 위치 변경과 구분해 AST로 비교했고, 이동된 대표 모듈의 기존·새 import가 동일 객체를 반환하는지, 공개 계약 export, 등록 수(43/12), 프로토타입의 비선행 import 및 Python 3.12 문법 기준을 검사했다. 검증에 실제 기준 금액 파서와 부모 프로젝트 import용 제한 stub, 모의 선택·반환을 사용했다. 부모 프로젝트의 검색 schema 및 LangGraph 의존성이 없는 환경이므로 전체 운영 Supervisor/LLM 초기화, 실제 API·Profile·DB·Frontend와 E2E는 검증하지 못했다. 따라서 구조 정리판의 검증 범위를 실제 금융 상담 성공으로 확대해 해석하지 않는다.

참고로 이전 v0.5의 독립 변형 질의 평가(40개)는 정답 템플릿을 주입한 검사로, 39개 템플릿 사례에서 전문 Agent/요구정보 구성 39/39, 분기 수 38/39, 모든 명시 정보 추출 28/39, 개별 값 90/121이었다. 사용자 지정 배분 비율 0/1이 실패했다. 이것은 실제 Luna 분류 정확도가 아니며, v0.6.2의 신규 개선 실측 결과도 아니다. 자연어 표현 다양성과 사용자 지정 비율은 후속 개발 시 검증해야 한다.

## 11. 남은 연동 및 완료 기준

1. 통합 Profile 호출·반환 및 추가 질문 재개를 실제 DB/Session/Graph 환경에서 검증한다. `record_memory`의 검증된 완료/사용자 결정 이벤트는 별도 연결한다.
2. Session 최소 연결 적용 후 단일 세션 내 `신규 → 조건 수정 → 업무 확장 → 새 상담 → 기존 시나리오 선택`을 확인한다. 다른 사용자/다른 상담의 값이 섞이지 않으며 실패·거부·미확정 값이 승계되지 않는지 검증한다.
3. Luna/선택 모델의 금액·표현 변형, 복합 의도·부정 조건·참조의 모호성에 대해 골든 라벨 및 실제 분류 오류를 측정한다. 템플릿 선택이 기존 보호 및 fast path와 충돌하는지도 확인한다.
4. 실제 Dispatcher/Fund의 분기별 금액/조건 전달, 사용자 명시 배분 비율의 우선 적용, 공통 예산 중복 방지, 저축/부채/순자산/비용 비교 기준을 검증한다. 신규 전략의 실행 차단은 검증 후에만 해제한다.
5. Final Advice의 분기별 독립 실행과 조건부 종합을 연결한다. 단일 상담에 불필요한 종합 호출이 없고, 승인된 현재 결과만 사용하며, 일부 실패 시 누락을 명시하는지 확인한다.
6. 실제 서비스에서 전체 기존 테스트 및 E2E, 자원 사용/요청 시간/모델 호출 수, 기존 기능의 회귀 여부를 검증한다. 외부 import와 호환 경로는 통합 테스트 및 사용처 확인 후에만 삭제한다.

최종 목표는 **LLM의 의미 기반 선택, 템플릿의 정형 실행 명세, Profile의 사용자 정보 관리, 전문 Agent의 독립 실행, 검증 가능한 결과의 Final Advice**를 구분하면서 연속 상담과 전략 비교를 안전하게 지원하는 것이다.
