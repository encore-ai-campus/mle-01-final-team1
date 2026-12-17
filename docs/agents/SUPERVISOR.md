# Supervisor 설계 및 개발 명세

| 항목 | 내용 |
|---|---|
| 프로젝트 | 청년 금융 Multi-Agent 상담 서비스 |
| 문서 기준 | 2026-12-17, Supervisor·Fund 권한 분리 개편(v7) 적용본 |
| 기준 소스 | main `af648d7f1e3cf3034ad8d09a1d418261787cb27a` + `supervisor_fund_authority_v7_main_patch.zip` |
| 코드 위치 | `backend/agent/supervisor/` |
| 상태 | 로컬 패치 적용 및 관련 회귀 테스트 통과; v7 전체 CI·실제 상담 품질 검증 별도 |

> 이 문서는 현재 구현과 실행 경계를 설명하는 단일 설계 명세이다. v7은 개편 패키지의 식별자이며 Python 패키지나 공개 계약의 버전 번호를 일괄 변경한 것이 아니다. 원격 main에 v7이 병합되었다고 가정하지 않는다. 실행 명세의 원본은 코드의 registry·compiler·validator이다. 구조 미리보기, 실행 승인, 실제 결과 검증을 구분한다.

## 1. 설계 목적과 권한 분리

Supervisor는 상담 목적을 선택하고 필요한 정보, 전문 업무, 실행 순서와 시나리오의 범위를 결정하는 오케스트레이터이다. 검색·계산·사용자 정보 해석·최종 문장 작성 자체를 대신하지 않는다. 템플릿 수가 늘어도 자유 Planner가 전체 DAG를 재작성하지 않도록, 등록 레시피와 검증된 입력을 기반으로 연결 계획을 컴파일한다.

| 구성 요소 | 책임 | 하지 않는 일 |
|---|---|---|
| Decision Model | 목적·템플릿·상위 전략·상담 관계·사용자 명시 범위 선택 | 수치 생성, 프로필 목록 작성, 작업 실행계획 생성 |
| Supervisor | 요구정보 구성, 확정 템플릿 잠금, DAG 컴파일, 업무 범위 및 제약 설정 | 검색어·검색 내부 전략·후보 재랭킹·금융 공식의 임의 지정 |
| 통합 Profile | 단기 정보 추출·검증·State 반영, 장기 기억 조회 및 저장 정책 | 상담 목표 임의 변경, 검색 및 계산 대행 |
| Product / Policy | 전달된 조건으로 검색·사실 확인·자격 검토, 근거 반환 | 다른 분기의 정보 사용, 미검증 조건 확정 |
| Fund | 검증된 입력과 근거를 이용한 결정론적 금융 계산 | 자체 검색, 사용자 정보 저장, 최종 전략 결정 |
| Final Advice | 검수된 개별 결과 해석 후 비교 가능한 시나리오 종합 | 재검색·재계산·새 템플릿 선택·검증 후보 임의 제외 |

### 1.1 핵심 원칙

- 무엇을 수행할지는 Supervisor가 정하고, 어떻게 처리할지는 해당 전문 Agent에 위임한다. 사용자 명시 대상·조건·제외 요청·필수 반환 근거는 유지한다.
- 명시적 순위 조회나 분기별 고정 금융 계산의 계약은 예외적으로 서버가 고정할 수 있다. 이 경우에도 금융 공식과 계산 실행은 Fund가 담당한다.
- 필수 정보만 실행을 차단한다. 부가 정보는 검증된 경우에만 해당 업무를 보강한다. 카탈로그에서 얻을 근거를 사용자의 필수 답변으로 강요하지 않는다.
- 비교 대안과 상호보완 업무는 구분한다. 적금 후보가 여러 개라고 경제적 시나리오를 추가하지 않는다. 동일 자금·지원금·부채가 여러 목표나 분기에 중복 배정되지 않도록 한다.
- 실제 가입, 해지, 대출 실행 및 영속 프로필 변경은 별도 동의와 검증 계약을 따른다. 실패·미확인을 정상 실행으로 변환하지 않는다.

## 2. 전체 실행 구조

```mermaid
flowchart TD
    U[사용자 질문 / 인증된 세션] --> E[Main Graph / Supervisor]
    E --> F{기존 계획·승인·재개 또는 정확 문법?}
    F -->|보호 경로 또는 fast path| V[기존 검증 계약]
    F -->|신규 의미 판단| D1[Decision 1차: 일반 업무 또는 상위 전략]
    D1 --> A{전략에 명시적 추가 업무?}
    A -->|없음| L[템플릿 잠금]
    A -->|있음| D2[Decision 2차: 허용된 분기별 추가 업무]
    D2 --> L
    L --> C[Composer: 필수·부가·조건부 정보]
    C --> P{검증된 정보로 충분?}
    P -->|아니오| R[통합 Profile prepare_context]
    R --> Q{필수 정보 부족?}
    Q -->|예| ASK[추가 질문 / 검증된 답변]
    ASK --> R
    Q -->|아니오| K[Locked compiler / Scoped compiler]
    P -->|예| K
    K --> V
    V --> DIS[Dispatcher: 실행 범위와 입력 투영]
    DIS --> PR[Product / Policy]
    DIS --> FU[Fund]
    PR --> COL[Collector 및 검수]
    FU --> COL
    COL -->|승인된 후속 작업| DIS
    COL -->|완료 또는 허용된 부분 결과| ADV[Final Advice: 개별 조언 → 종합]
    ADV --> OUT[Output Guard / Renderer]
```

위 그림은 주요 경로의 개념도이다. 기존 질문·승인·복구·실행 예산은 상위 Graph의 계약을 유지한다. 지원되지 않는 보호 문맥이나 불명확한 템플릿은 확인 또는 실패 처리되며, 위임을 명분으로 자유 실행계획을 생성하지 않는다.

## 3. 코드 구성

| 파일 / 디렉터리 (Supervisor 기준) | 책임 |
|---|---|
| `supervisor_main.py`, `__init__.py` | 공개 진입점, CLI |
| `engine/controller.py`, `engine/runtime.py` | 실제 Supervisor 실행, 기존 상위 Graph 연결 |
| `engine/adaptive_decision.py` | 정확 문법 공개금리·일반 설명 fast path |
| `engine/decision/selector.py`, `staged.py` | JSON Schema 기반 Decision 1·2차, 선택 계약 검증 |
| `engine/semantic_contracts.py` | Turn, Route, Selection, Template 및 의미 계약 |
| `planning/semantic/catalog.py`, `composer.py` | 모델용 선택 카탈로그, scope별 정보 요구 병합 |
| `planning/tasks/registry.py`, `compiler.py`, `recipes/` | 업무 ID·요구사항·등록 레시피·작업 DAG |
| `planning/tasks/command_policy.py`, `commands.py`, `work_units.py` | 목적 중심 명령, 명시 조건 처리, 재사용 가능한 업무 단위와 DAG 검증 |
| `planning/tasks/calculation_catalog.py`, `info_catalog.py`, `lookup_catalog.py`, `coverage.py` | 독립 계산, 공개정보, 확장 입력 및 미리보기 |
| `planning/scenarios/registry.py`, `composition.py`, `advice_flow.py` | 경제적 분기·고정/가변 업무·Final Advice 전달 레이아웃 |
| `planning/adaptive.py` | 검증된 부가 정보 보강, 제외 업무 및 의존성 제거 |
| `planning/scoped_execution.py` | 범위별 스칼라 필드, 고정 계산 Job 컴파일 |
| `context/requirements.py`, `intake.py`, `profile/` | 입력 요구, 명시값 추출, Profile 응답 계약 검증 |
| `context/continuity/` | 현재 세션 연결, 과거 추천 지칭 대상 검증 |
| `engine/execution/strict_runtime.py`, `native_runtime.py`, `locked_runtime.py` | 엄격 운영 경로, 선택/잠금 후 실행, 예외 방어 |
| `engine/execution/prepared_runtime.py`, `prepared_resume.py` | 통합 Profile 준비 및 질문 재개 |
| `engine/execution/scoped_runtime.py`, `historical_runtime.py` | 고정 계산 발행/검증, 이전 추천의 현재 재조회 |
| `services/unified_context_adapter.py`, `ports.py` | 인증된 통합 Profile 포트 등 운영 서비스 경계 |
| `testing/` | 미리보기, 독립 회귀 및 기존 평가 도구 |
| `../contracts/scoped_fund.py` | v7 공통 Fund dispatch 계약(검증된 명세 해석) |

기존 `Supervisor` 공개 이름과 Agent ID를 유지한다. 공통 `MainState`, LangGraph workflow 및 다른 에이전트의 공개 입출력 스키마를 v7에서 변경하지 않았다. 외부 연동의 scoped dispatch/검수/Advice binding은 이미 main에 반영된 v6 경로를 재사용한다.

## 4. Decision Model과 템플릿 잠금

### 4.1 최대 두 번의 의미 판단

`Supervisor.from_env()`의 기본 운영 경로는 `strict_runtime=True`이다. 자유 Planner fallback을 기본 비활성화하고, `OpenAIDecision`의 호출당 시도 카운터를 초기화한다. 정확 문법의 독립 계산, 특정 공개정보 조회, 제한된 공시 순위 및 일반 설명은 Decision을 생략할 수 있다.

| 단계 | 판단 범위 | 서버 검증 |
|---|---|---|
| 1차 | 일반(PASS)의 업무 조합 또는 상위 전략 ID 하나, 지칭 대상·제약·관계 | 등록 ID, 원문 quote, 역할, 제외 조건, 상위 시나리오 단일 잠금 |
| 2차(조건부) | 상위 전략의 명시적인 추가 업무만 해당 분기의 허용 일반 ID 중 선택 | `additional_work_quote` 원문 일치, `allowed_by_branch`, 분기 ID, 충돌 및 개수 제한 |
| 이후 | 없음 | Composer, 레시피, Profile 준비, DAG 및 출처 검증으로 처리 |

1차 응답에는 `additional_work_quote`가 필수 키이고 해당 요청이 없으면 빈 문자열이다. 시나리오의 필수 작업은 서버가 보유하므로 1차/2차 모델이 다시 선택하거나 수정하지 않는다. 추가 분기 생성, 전체 재분류, 임의 수치나 요구 프로필 생성은 허용하지 않는다. 모델 반환이 불완전하거나 원문 근거가 맞지 않으면 안전하게 차단한다. 보호된 기존 상담·승인·재개 등은 별도 경로를 사용한다. 최대 2회는 **한 Decision selector 실행의 HTTP 시도 상한**이며 전체 상담 또는 전체 Multi-Agent의 LLM 호출 상한이 아니다.

```text
select(turn, registered_catalog)
  -> validate(primary_response, quote, lock)
  -> if valid explicit additions: validate(secondary_response, allowed_by_branch)
  -> freeze selections
  -> compose(required, optional, conditional, memory_scopes)
  -> resolve/verify information
  -> compile registered recipe
  -> validate native plan
```

`custom`은 미정형 목적을 식별하는 등록 ID이지, strict 운영에서 무제한 Planner 실행을 보장하는 ID가 아니다. 분류 가능 여부와 운영 컴파일 가능 여부를 별도로 판단한다.

### 4.2 템플릿 레지스트리 (54개)

v6에서 47개에 7개를 추가한 상태를 v7에서도 유지한다. 아래 표는 v7 `planning/tasks/registry.py` 및 시나리오 레지스트리에서 직접 생성한 목록이다. 구성은 문서의 요약 분류이며, 지원 범위·필수 필드·실행 가능성은 실제 compiler 및 검증 조건이 우선한다.

| ID | 업무 | 구성 |
|---|---|---|
| `general` | 금융 개념 설명 | control |
| `public_rate` | 공개 금융상품 금리 조회 | single |
| `saving_recommendation` | 맞춤 적금 추천 | single |
| `savings_capacity_planning` | 저축 여력 및 납입 계획 | single |
| `deposit_allocation` | 목돈·비상금 분리 예금 | single |
| `product_eligibility` | 특정 금융상품 개인 자격 검토 | single |
| `loan_eligibility` | 전세/기타 대출 자격 검토 | single |
| `product_based_calculation` | 실제 상품 조건 기반 금융 계산 | single |
| `policy_eligibility` | 정책 검색·자격 판단 | single |
| `policy_benefit_projection` | 정책 혜택 반영 재무 계산 | single |
| `product_policy_combination` | 상품·정책 병행 활용 | complementary |
| `context_correction` | 이전 상담 설명·오해 정정 | control |
| `multi_goal_planning` | 다중 목표 저축 | roadmap |
| `maintain_and_add` | 기존 계약 유지 및 추가 가입 | complementary |
| `contract_switch` | 적금 유지 vs 해지 후 전환 | strategy_compare |
| `deposit_switch` | 예금 유지 vs 해지 후 재예치 | strategy_compare |
| `policy_switch` | 기존 계약 vs 정책금융 전환 | strategy_compare |
| `loan_repayment` | 대출 유지 vs 조기 상환 | strategy_compare |
| `loan_refinance` | 대출 유지 vs 대환 | strategy_compare |
| `debt_vs_savings` | 부채 상환 vs 저축 | strategy_compare |
| `financial_goal` | 단일 금융 목표 계획 | roadmap |
| `goal_debt_allocation` | 목표 저축·기존 대출 추가상환 배분 | strategy_compare / scoped |
| `goal_funding_comparison` | 실제 지출 목표 자기자금·대출 조달 비교 | strategy_compare / scoped |
| `liquidity_crisis` | 긴급 유동자금 마련 | strategy_compare |
| `contract_maturity` | 만기 후 재운용 | strategy_compare |
| `budget_reallocation` | 소득·지출 변화와 재배분 | strategy_compare |
| `policy_portfolio` | 복수 정책 활용 | single |
| `profile_update` | 프로필 변경 요청 | control |
| `custom` | 비정형·혼합 상담 | control |
| `simple_calculation` | 입력 조건으로 적금·예금 이자 계산 | single |
| `savings_principal` | 적금 원금 계산 | single |
| `deposit_allocation_calculation` | 보유금과 비상금 분리 계산 | single |
| `loan_payment_calculation` | 가정 대출의 상환액 계산 | single |
| `cashflow_calculation` | 월 현금흐름 계산 | single |
| `net_worth_calculation` | 순자산 계산 | single |
| `debt_burden_calculation` | 월 부채 상환 부담률 계산 | single |
| `housing_gap_calculation` | 전세보증금 부족액 산술 계산 | single |
| `goal_gap_calculation` | 목표자금 부족액 계산 | single |
| `fixed_rate_comparison` | 지정 금리 두 가지의 만기금 비교 | strategy_compare |
| `product_facts_lookup` | 특정 금융상품 공개 조건 조회 | single |
| `policy_facts_lookup` | 특정 정책 공개 내용 조회 | single |
| `product_lookup` | 특정 상품 조회 | single |
| `product_search` | 일반 상품 검색 | single |
| `institution_products` | 금융기관별 상품 조회 | single |
| `policy_lookup` | 특정 정책 조회 | single |
| `policy_search` | 일반 정책 검색 | single |
| `info_compare` | 상품·정책 정보 비교 | single |
| `existing_contract_projection` | 기존 단일 계약 유지 수령액 또는 해지 정산 | single / scoped |
| `loan_prepayment_calculation` | 기존 대출 단독 조기상환 후 이자·잔액·비용 계산 | single / scoped |
| `loan_capacity_calculation` | 사용자 지정 금리·기간·월상환 예산·계산 상한의 대출 원금 역산 | single / scoped |
| `asset_projection` | 사용자가 명시한 현재 자산·부채·월 현금흐름의 미래 전망 | single / scoped |
| `savings_plan_comparison` | 납입액·기간·저축 방식 대안 비교 | strategy_compare / scoped |
| `housing_cost_comparison` | 월세 유지와 전세 전환 비용 비교 | strategy_compare / scoped |
| `multi_contract_reallocation` | 복수 계약 운용안 비교 | strategy_compare / scoped |

## 5. 시나리오와 이중 계층

시나리오 등록부는 총 19개이며, 그중 실제 경제적 전략 비교(`strategy_compare`)는 15개이다. 로드맵 2개와 상호보완 2개는 등록된 구성 정의이지만 경제적 대안 분기를 만들지 않는다. 여러 일반 업무는 독립된 단일 상담 작업으로 조합할 수 있다. 한 요청에서 여러 상위 전략을 임의로 곱하여 Cartesian product를 만들지 않는다.

| 상위 ID | 방식 | 분기 ID | 정책 |
|---|---|---|---|
| `contract_switch` | `strategy_compare` | `keep`, `switch` | `native_validated` |
| `deposit_switch` | `strategy_compare` | `keep`, `switch` | `native_validated` |
| `policy_switch` | `strategy_compare` | `keep`, `switch` | `native_validated` |
| `loan_repayment` | `strategy_compare` | `baseline`, `alternative` | `native_validated` |
| `loan_refinance` | `strategy_compare` | `baseline`, `alternative` | `native_validated` |
| `debt_vs_savings` | `strategy_compare` | `baseline`, `alternative` | `native_validated` |
| `liquidity_crisis` | `strategy_compare` | `baseline`, `alternative` | `native_validated` |
| `contract_maturity` | `strategy_compare` | `baseline`, `alternative` | `native_validated` |
| `budget_reallocation` | `strategy_compare` | `baseline`, `alternative` | `native_validated` |
| `fixed_rate_comparison` | `strategy_compare` | `rate_a`, `rate_b` | `native_validated` |
| `multi_goal_planning` | `roadmap` | 없음 | `native_validated` |
| `financial_goal` | `roadmap` | 없음 | `native_validated` |
| `product_policy_combination` | `complementary` | 없음 | `native_validated` |
| `maintain_and_add` | `complementary` | 없음 | `native_validated` |
| `goal_debt_allocation` | `strategy_compare` | `saving_first`, `balanced`, `repay_first` | `scoped_validated` |
| `goal_funding_comparison` | `strategy_compare` | `self_funded`, `loan_gap` | `scoped_validated` |
| `savings_plan_comparison` | `strategy_compare` | `plan_a`, `plan_b` | `scoped_validated` |
| `housing_cost_comparison` | `strategy_compare` | `rent`, `jeonse` | `scoped_validated` |
| `multi_contract_reallocation` | `strategy_compare` | `allocation_a`, `allocation_b` | `scoped_validated` |

- `native_validated`: 기존 레시피 및 상위 실행 검증을 따르는 방식. 등록 정책 자체가 모든 입력/시나리오 조합의 실행 허가를 의미하지 않는다. 실제 계약·이전 상담 식별 및 공통 horizon 검증에 따라 차단될 수 있다.
- `scoped_validated`: 5개 확장 전략의 범위별 고정 계산. 명시 입력과 manifest가 없으면 정상 계획을 발행하지 않는다.
- 고정 업무는 registry/composition 또는 scoped compiler가 정의한다. 조건부 업무는 확인된 입력과 분기 규칙에 따라서만 추가한다. 허용 가변 업무는 2차 Decision의 검증된 선택에 한정하며, 서버 검증을 통과할 때만 게시한다.
- 기본 상한은 작업 12개, 경제적 분기 3개, 추천 검색당 최대 후보 3개, 해당 Agent별 후보 합계 최대 6개를 적용하는 레시피 validator이다. 후보별 Fund fan-out까지 작업 예산에 포함한다. 실제 상위 Graph/예산의 더 엄격한 제한이 우선한다.

Final Advice는 같은 계획의 개별 업무와 분기 결과를 역순으로 닫는다. 시나리오가 없다면 단일 단계로 해석한다. 시나리오가 있다면 각 분기 업무를 독립 해석하고 검증된 지표만 종합한다. 상위 `template_gate`는 조언의 목적 힌트이고, 실제 개별 업무 매핑은 `workflow_report.advice_template_bindings` 또는 검증된 native layout에 의존한다.

## 6. 통합 Profile·Memory 및 입력 요구

### 6.1 정보 요구의 세 종류

`Requirement(field, label, kind, stage, required, source)`와 템플릿 `reads`가 정보 계약의 원본이다. `planning/semantic/composer.py`는 `(scope, field)`를 기준으로 요구를 병합하며 `consumers`를 기록한다. 영속 프로필은 `authenticated_profile` 범위로, 상담 전용 값은 선택별 scope로 관리한다. 이름이 같은 값이 다른 분기에서 충돌해도 공통값으로 평탄화하지 않는다.

| 유형 | 실행 시 의미 | 예시 |
|---|---|---|
| 필수 | 해당 업무의 계산·실행에 반드시 필요한 정보 | 적금 월 납입액·기간, 계산에 필요한 금리 |
| 부가 | 있으면 적합성 또는 설명 보강 | 관련 지역·소득·고용 정보, 선택적 예산 |
| 조건부 / 근거 단계 | 선택된 작업에 실제 조건이 생겼을 때 확인 | 대출 부족액이 양수일 때 대출 조건, 실제 금리 옵션, 해지 약관 |

v7에서는 전세대출의 **자격 문의**에 보증금·자기자금을 필수로 요구하지 않는다. 부족액 계산이 명시되면 필요한 값이 필수가 된다. `derive()`는 확인된 두 값으로 필요액을 도출할 수 있다. 자기자금이 충분한 범위별 전세 비교 및 지출 목표 비교는 대출 금리·상환 조건을 불필요하게 요구하지 않는다. 정해진 예치 원금이 명시된 경우 전체 보유금·비상금 질문을 강제하지 않는다. `0`과 `false`는 확인된 값이고, 미확인/거부/조회 실패는 별도 상태이다.

### 6.2 `prepare_context` 공개 계약

서버에서 인증한 통합 Profile 포트를 호출한다. 아래는 실제 필드 그룹 요약이며 독립적인 새 JSON 계약이 아니다.

| 방향 | 필드 |
|---|---|
| 요청 ID | `contract_version=profile.prepare_context.v1`, `operation`, `request_id`, `consultation_id`, `turn_id` |
| 업무 | `template_ids`, `consultation_purpose`, `objectives`, `user_query`, `latest_user_message` |
| 정보 | `required_fields`, `optional_fields`, `conditional_fields`, `known_information`, `validated_answers`, `allow_user_question` |
| 기억 | `memory_required`, `memory_policy`, `memory_purpose`, `memory_scopes`, `allow_long_term_memory` |
| 반환 | 버전 및 ID, `status`, `resolved_information`, `missing_information`, `memory_context`, `pending_questions`, `profile_updates` |

`resolved_information`의 scope/field/value/source/source_ref 및 선택적 quote를 검증한다. `ready`, `ready_with_gaps`, `waiting_for_user`, `failed`를 구분한다. 현재 메시지의 정확한 원문, 검증된 구조화 답변, 인증된 프로필, 검증된 이전 세션 참조 등 허용된 출처만 받아들인다. 저장 확인 영수증 없이 로딩된 영속 프로필을 덮어쓰지 않는다. 상담 임시 overlay와 실제 저장은 구분한다. Profile이 제공한 질문 초안은 서버가 native `pending_input`으로 검증·발행하며, 부가 정보만 없다고 필수 질문을 반복하지 않는다.

### 6.3 단기·장기 기억

| 담당 | 역할 |
|---|---|
| Supervisor | 상담 목적, 선택·실행 진행·결과의 제어 문맥, 완료 Advice의 활성 스냅샷 |
| Profile | 실제 사용자 정보 추출·검증·의미 해석·State 갱신, 이전 정보의 정확한 재확인, 장기 기억 조회 및 저장 정책 |

`capture_active` / `attach_active`는 완료된 검증 상담의 허용 정보를 인증된 세션에 연결한다. `active_consultation_v1`의 목적·등록 ID·출처는 다음 턴 판단에 활용하지만 이전 금융 조건을 그대로 확정하지 않는다. 관계는 `new`, `continue`, `revise`, `extend`, `select_scenario`, `clarify`로 구분한다. 기존 세션에서 같은 단일 적금/예금 및 일부 정책 조합의 조건을 변경할 때에도 Profile이 확인한 값만 승계한다. 새 상담에서는 이전 상담 전용 입력을 자동 재사용하지 않는다.

장기 기억 정책은 `none` / `if_relevant` / `required`이다. `required`는 대상 확인이 필요하다는 뜻이지 무조건 DB 검색을 하라는 뜻이 아니다. 명시적인 과거 추천 지칭에는 요구 scope에 `include_reference_targets`를 요청하고, 반환된 `reference_targets`의 출처·추천 유형·식별자·범위를 확인한다. 유효한 ID는 `historical_runtime.py`가 Product/Policy의 **현재** 조회 대상에만 연결한다. 이름만 유추하거나 기억의 과거 금리·자격을 현재 약정으로 쓰지 않는다. v7은 질문에 근거한 요청 항목을 중심으로 공개 사실을 조회하며, 일반 회상에는 최소 공개 요약을 사용한다.

명확한 신규 후보 비교에서는 과거 대상의 현재 사실조회와 신규 검색을 분리한다. 정확한 과거 날짜·순번·모호한 대상, 복합 시나리오 전체 승계 등은 제한된다. 기억 조회 결과가 없거나 권한이 없으면 대상 재확인 또는 안전한 실패 경로를 따른다. Profile/DB 실환경에서의 검색 성공률은 별도 평가가 필요하다.

### 6.4 영속 저장과 질문 재개

기존 `memory_candidates` 전달 계약에는 `consultation_kind`, `consultation_purpose`, `is_hypothetical` 같은 저장 판단용 메타데이터를 전달할 수 있다. 실제 저장, 동의, 저장할 이벤트·후보의 선택은 통합 Profile 및 상위 API의 인증·저장 정책이 담당한다. 신규 비교 가정이나 임의 추론을 실제 금융 정보로 저장하지 않는다. v7은 DB 마이그레이션이나 저장 경로를 변경하지 않는다.

`prepared_runtime` / `prepared_resume`은 검증된 선택과 질문 준비 상태를 `consultation_context.profile_preparation` 등 기존 문맥에 보존한다. 검증된 답변으로 같은 업무를 재개할 수 있으면 재분류하지 않는다. 명확한 새 목적 재질문과 이전 계획·승인·분기 보호 경로는 구분한다. 모든 자유 서술·분기 수정·기존 계획 재구성을 지원하는 것은 아니다.

## 7. 명령 생성과 과잉 간섭 금지(v7)

명령을 만들 때 다음 항목만 필요한 만큼 전달한다.

1. 업무 목적과 조회/추천/계산 범위.
2. 사용자가 명시했거나 검증된 대상·금액·기간·제외 조건.
3. 필요한 반환 근거와 선행 결과 의존성.
4. 금융·데이터 안전 제약(미확인값 추정 금지, 범위 혼용 금지 등).

`command_policy.py`가 구체 공시 금리 기준과 정렬이 명시된 경우에만 정렬을 고정한다. `금리 높은 적금`은 `sort` 없이 위임하고 `기본금리가 가장 높은 적금`은 `base_rate desc`를 사용한다. 기존 명확한 전세대출 최저 공시금리 경로는 유지한다. 범위·최소/최대·복수 기간·미래 사용 시점을 단일 `term_months eq`로 고정하지 않는다. `grounded_aspects`와 용도별 fact fields는 요청된 공개 정보 및 계산에 필요한 근거를 우선한다. 공시 조회가 실패해도 가입 불가 또는 조건 없음으로 확정하지 않는다.

`append_scope`는 레시피에 이미 있는 원문·제약을 반복하지 않는다. `adapt_draft`는 부가 정보에 근거해 기존 작업을 보강하고, 제외한 작업의 후속 의존 작업도 제거한다. 기존 분기·목표·의존성을 임의 수정하지 않으며 전략의 필수 작업이 제외되면 비교를 보류한다.

`agent/contracts/search_spec.py::delegate_spec`은 기존 검색 위임 경계다. Supervisor의 검색 방법 관련 필드는 전문 Agent에 위임하고, 사용자가 명시한 조건과 검증된 ID를 보존한다. 명령 전달은 기존 `AgentInput`/`search_spec` 형식을 사용한다. v7에서 Product/Policy/Profile의 구현 파일은 수정하지 않았다. 일반 목표 계산의 도구명 직접 지시는 제거했으나, 기존 좁은 순수 계산 계약의 단리·월말·세전 등의 명시 가정은 일부 유지된다. 모든 명령이 완전히 무제약이라는 뜻은 아니다.

## 8. Scoped Fund 실행 계약

5개 전략과 4개 일반 계산, 총 9개 ID는 `planning/scoped_execution.py`의 `SUPPORTED` 경로로 처리한다. 값은 `scoped_<family>_<field>` 형식으로 등록하며 Profile과 기존 답변 검증에서 사용한다. 수치의 정확한 원문 또는 구조화 답변을 보존한다. 명시 정보가 모호하거나 미지원이면 값 생성 대신 질문/차단한다.

| 상위 템플릿 | 실행 및 v7 조건 |
|---|---|
| `savings_plan_comparison` | A/B 독립 원금 또는 만기 계산. 원금만 비교 시 금리·복리·세율 필수 아님. 이자 비교 시 각 금리 및 공통 이자방식·납입시점, 세후 요청 시 세율 필요. 기간·납입액 차이는 그대로 보존. |
| `housing_cost_comparison` | 공통 가용 현금/기간, 월세와 전세 보증금·비용을 독립 투영. 전세 부족액이 있을 때만 금리 필요. 고정금리 만기일시 대출 가정. |
| `multi_contract_reallocation` | 두 계약 A/B 및 두 운용안의 유지·해지, 확인된 순환급금과 종료일 순수령액, 월 가용예산 계산. |
| `goal_debt_allocation` | 저축 우선/중간/추가상환 우선 3분기. 기본 저축 비율 100/50/0, 명시적이고 합이 맞는 중간안 1~99 정수 비율만 변경. 기존 의무상환 및 동일 월 여유예산 유지. |
| `goal_funding_comparison` | 자기자금과 목표일의 양의 부족액을 가정 대출로 조달하는 분기. 부족액이 없으면 대출 조건 생략 및 신규 대출 없음 표시. 실제 상품 검색 아님. |
| `existing_contract_projection` | 기존 예·적금 만기 또는 확인된 해지 정산금 계산. |
| `loan_prepayment_calculation` | 기존 잔여 원금·금리·상환 방식·기간·수수료의 즉시 조기상환 전후 계산. |
| `loan_capacity_calculation` | 월 상환 예산과 명시한 원금 상한에 대한 보수적 역산. 승인 한도 아님. |
| `asset_projection` | 스칼라 자산·현금흐름 전망. v7에서 명시적 별도 추가 월 지출 반영. 현 scoped 경로는 부채/새 거래·정책 이벤트의 전체 범위를 지원하지 않음. |

### 8.1 발행, 분리, 검수 알고리즘

```mermaid
flowchart LR
    F[검증된 scoped facts] --> C[compile_jobs]
    C --> M[manifest + task digest]
    M --> V[Dispatcher 재컴파일 / 검증]
    V --> P[각 분기 입력만 투영]
    P --> S[공통 scoped_fund 계약]
    S --> T[Fund 스키마 + 도구 실행]
    T --> R[결과 근거 및 입력 대조 / Review]
    R --> A[Collector / Advice binding]
```

- `make_tasks`는 `(branch, leaf, tool, fields, constants)`의 Job을 task로 발행한다. 기존 `consultation_context.supervisor_scoped_execution_v1`에 manifest를 두고 `sv5_` task ID와 `[supervisor_scoped_v1:<digest>]` 목적 표식으로 연결한다. v7도 v1 wire 및 기존 이름을 유지한다.
- `_verified_entry`는 상담/원래 turn·분기·task ID·도구·원본 fact 및 재컴파일 일치를 확인한다. SHA-256 digest는 무결성 검사이지 인증 수단 자체가 아니다. 생산 경로는 인증된 서버/Dispatcher가 발행해야 한다.
- `project_input`은 전체 프로필·다른 분기 값·과거 Advice·feedback을 고정 계산에 직접 전달하지 않는다. 필요한 검증값과 참조만 Fund 입력으로 투영한다.
- 공통 `agent/contracts/scoped_fund.py::fund_calls`는 검증된 manifest를 허용 도구의 참조 기반 호출로 해석한다. v7에서 Fund가 Supervisor 내부 런타임을 직접 import하지 않게 했으며 기존 import 경로는 재노출한다.
- `verify_fund_output`은 등록 도구, `scoped_result` alias, calculation evidence의 원본 입력·상수와 manifest를 대조한다. 기존 Review의 계산 replay 및 공통 ID 검증도 유지한다. Collector는 이미 결정된 scoped 계산을 불필요하게 후보별 확장하지 않고 검증된 Advice binding을 전달한다.

## 9. 실행 상태, 검증 및 제한

기존 native `plan_validator`는 task ID, agent, dependencies, scenario scope, DAG 순환, 후보/작업 예산을 검증한다. Collector/Review는 현재 `task_id`, `run_id`, `plan_revision`, `scenario_id`와 acceptance를 대조한다. 결과 부족과 실패를 분리하며 허용된 부분 결과를 Final Advice로 전달한다. 미검증 분기의 결과를 다른 분기로 보충하지 않는다. 명시 요청 금지·인증/출처·지원 범위 실패는 재질문 또는 안전한 오류로 처리한다.

현재 제한은 다음과 같다.

- 대출 상품 카탈로그 검색은 전세자금대출 지원 범위에 한정한다. 가정 신용·주택담보대출 계산과 실제 상품 추천/승인을 구분한다.
- 임의 개수의 분기·계약/부채, 혼합 상환·변동금리 주거비 및 기회비용, 이자 포함 목표 기간 역산, 다양한 자산 이벤트의 scoped 연결은 아직 지원하지 않는다.
- `SCOPED_NATIVE`/기존 계약 전략 및 일반 계산은 검증된 원래 입력 문법과 바인딩을 요구한다. 전체 54개 분류 ID가 모든 자연어 및 실행 조합을 보장하지 않는다. 부분 분기 비교·과거 결과 복원은 제한적이다.
- 새 코드 배포 전에 진행 중인 scoped 상담을 종료하거나 새 상담을 시작하는 편이 안전하다. v7은 이전 manifest의 자동 마이그레이션을 포함하지 않는다.

## 10. 모델 설정, 실행 및 평가

기존 `OPENAI_API_KEY`, `OPENAI_MODEL`을 사용한다. `services/llm/model_settings.py`에서 Decision은 `SUPERVISOR_DECISION_MODEL` → `OPENAI_MODEL` → 기존 `SUPERVISOR_PLANNING_MODEL` 호환 fallback 순서로 해석한다. Planning 모델 override는 명시적 legacy/시험 경로의 설정이지 strict 운영에서 자유 Planner를 추가 실행하는 지시가 아니다. 전체 예산은 `agent/graph/execution_policy.py`가 담당한다. 기존 모형명·의존성·CI 설정을 변경하지 않는다. 로컬 파인튜닝 모델 전환은 별도 Decision 어댑터와 실측 평가가 필요하다.

PowerShell, 저장소 루트에서:

```powershell
Set-Location backend
uv run python -m agent.supervisor --list
uv run python -m agent.supervisor --describe saving_recommendation
uv run python -m agent.supervisor --catalog
uv run python -m agent.supervisor --preview --question "월 37만원씩 18개월 적금 추천해줘" --json
uv run python -m pytest -q agent/supervisor/testing
uv run python -m agent_test.run --check
```

실제 모델 평가(비용 발생 가능)는 `uv run python -m agent_test.run --agent supervisor --mode live --judge`로 별도 진행하며 평가기/골든셋 호환성부터 확인한다. `backend/agent_test/supervisor/golden_set/{questions,answers}.json`의 기존 정답을 임의 갱신하지 않는다. 단순 미리보기는 실제 검색·계산·DB 저장을 의미하지 않는다.

평가 항목: 1차 최종 선택 및 허용 대안, 2차 시나리오 추가 업무, 선택 잠금/등록 DAG, 필수·부가·조건부 정보, 명시 조건 및 제외 보존, Agent 위임 경계, 분기 독립, 이전 대상 확인, 불필요한 Planner/질문, Decision 호출/토큰 및 전체 응답 시간. Decision 반환과 실행된 plan은 구분하고, 직접 경로는 Decision 0회가 정상일 수 있다. 실제 정답률과 사용자 응답 품질은 골든셋 실측 없이 주장하지 않는다.

## 11. 검증 기록과 변경 범위

| 검증 | 관측 결과 |
|---|---|
| v7 patch | 로컬 24개 경로 적용 성공(기존 20개 변경, 신규 4개) |
| v7 관련 실제 로컬 회귀 | Supervisor, Final Advice, adaptive policy, Fund 두 테스트 모듈: **569 passed, 466 subtests passed (4.65s)** |
| Ruff | 0.17.7 `ruff check backend` 통과 |
| Git diff | `git diff --check`에 오류 없이 Windows LF/CRLF 경고만 기록 |
| v7 전체 CI와 운영 서비스 | 이 문서 작성 시 최신 전체 회귀 결과 및 실제 DB/LLM 상담 평가 미제공 |

최신 사용자 실행 로그는 `붙여넣은 텍스트(1)(20261217-021839).txt`이다. 이전 버전의 회귀나 골든셋 점수는 v7 품질 수치로 재사용하지 않는다. 전체 CI는 저장소 루트에서 `uv sync --project backend --locked`, backend에서 `uv run --no-sync python -m pytest -q -ra`, 루트에서 `uvx --from ruff==0.17.7 ruff check backend`로 확인한다. 실제 저장소 CI는 Ubuntu 환경이며 로컬 Windows 테스트와 차이가 있을 수 있다.

## 12. 관련 문서

- [Fund Agent 설계 및 개발 명세](Fund_Agent_설계안.md): 등록 도구, 계산 입력/근거 및 결과 규격.
- [Final Advice Agent 설계 및 개발 명세](Final_Advice_Agent.md): 개별 업무 해석·시나리오 비교·근거 및 후보 보존.
- [통합 평가기](../../backend/agent_test/README.md): 기존 평가 CLI 및 골든셋 계약.

이 문서는 소스와 일치하도록 갱신한 문서 교체본이다. 새 업무를 추가할 때 등록 ID, 정보 요구, 실행 레시피, 실제 Dispatcher/Review 바인딩, Final Advice 레지스트리 및 회귀 테스트를 함께 확인해야 한다. 문서만 변경했다고 실행 지원이 확장되는 것은 아니다.


### Decision 판단 계약 안정화 (2026-12-17)

- 최초 모델 wire schema는 `first_schema`이며 `scenario_branch`와 합성 ID(`@`)를 허용하지 않는다. 등록된 템플릿 ID, 근거 인용, 사용자의 명시적 제약, 조회 정보, 기억 관련 정책만 판단한다. 내부 `Selection`의 기본 분기 값은 빈 문자열이다. 분기/실행계획/필수 프로필은 서버 레지스트리와 기존 템플릿 알고리즘의 소유이다. 금지 필드를 임의 삭제하거나 보정하여 통과시키지 않는다.
- 상위 전략이 하나 확정되고 사용자 원문에 별도 분기별 조회 요청이 있을 때만 2차 호출을 허용한다. `second_schema`의 등록 템플릿별 분기 enum 및 `merge_second`의 서버 검증을 통해 허용 조합을 제한한다. 1차가 유효하지 않으면 2차를 호출하지 않는다. Planner/Reason 추가 호출, 실행 DAG 변경 및 자동 재시도는 도입하지 않는다.
- 공개 정보 슬롯의 대상 종류·조회 항목은 `INFO`, `ASPECTS`를 기준으로 제한한다. 일반 목록 검색은 특정 상품/정책 대상 이름 배열을 비워 둔다. 단일 비참조 공개 업무는 현재 사용자 질문 전체를 근거로 검사하여 과도하게 좁은 선택 인용에서 발생하던 오류를 방지한다. 복합 업무/분기/과거 참조는 기존 범위와 검증을 유지한다. 실제 상품/정책의 존재·상세 조건은 검색 에이전트 책임이다.
- 다중 목표 원금 계획에서 현재 원문으로 검증된 목표·월 예산·초기자금을 Profile 준비 계약에 request-local known information으로 제공할 수 있다. 양수 초기저축도 기존 `allocate_goal_schedule` 계산 도구에 전달한다. 만기 순서(동일 만기 시 안정적인 goal_ref)로 각 목표액 한도까지만 초기자금을 배정한다. 초과분은 다른 목표에 이중 사용하지 않는다. Fund 실행 경계는 원문 재파싱과 정확한 서버 생성 호출 일치를 확인한 파생 초기자금만 신뢰한다. 기존 0원 경로, 다른 Fund 도구 및 실제 금융 계산은 변경하지 않는다. 모호한 초기금액·변조 입력은 차단한다.
- 동일 정책의 효과와 자격 확인 요청은 단일 `policy_benefit_projection`의 의미로 안내한다. 명시적 프로필 영구 변경 요청은 `profile_update`로 분류하되 가상 정보 저장은 기존 안전 계약으로 거부한다. 분류 지침은 계약 오류를 예외 처리하여 통과시키는 것이 아니며 저장 승인 기준을 완화하지 않는다.
- 평가 관측기는 최초 응답에 분기 키가 없는 경우를 이미 처리하므로 71개 기존 골든셋·평가 분모·지표를 수정하지 않는다. 라이브 재평가와 전체 회귀 테스트로 개선 효과를 별도 확인한다.


## 2026-12-17 — 2차 안정화: 선택, 계획 확정, 실행의 경계

### 운영 책임

- `engine/decision/selector.py` / `staged.py`: 최초 목적/상위 시나리오/일반 템플릿 선택, 원문 정보 보존, 필요한 경우에만 허용된 추가 업무 선택. 이 단계는 TaskDraft, AgentInput, 실행 명령 및 저장 권한을 작성하지 않는다.
- `engine/decision/selection_support.py`: 원문 범위 확인, 명시된 단일 상품 기반 계산의 제한적인 슬롯 복구, 등록 시나리오 기본 검색의 포함 관계 증명. 질문별 ID나 특정 상품명을 하드코딩하지 않으며 불확실한 대상은 만들지 않는다.
- `planning/scenarios/composition.py`의 CORE/OPTIONS: 기본·조건부·추가 업무의 단일 정의. 독립 요청을 기존 목적이라는 이유로 삭제하지 않는다.
- `prepared_runtime.py`: 기존 Profile/Memory 요청 및 반환 계약을 통해 필요한 정보를 확보한다. 따라서 Profile의 정보 확보 호출은 최종 전문 에이전트 계획의 게시보다 먼저 발생할 수 있다.
- `locked_runtime.py`와 `scenario_options.py`: 템플릿으로부터 실행계획을 컴파일하고 등록된 분기, 의존성, 대상, 입력 근거, 권한을 검증한다. `native_runtime._bind_locked`가 검증된 native Decision을 게시 경로에 전달한다.
- `agent/graph/workflow.py`: Supervisor 노드가 반환한 계획을 `plan_validator`에서 검증하고, `dispatcher`가 실행 가능한 wave별 `AgentInput`을 조립하여 `task_runner`에 전달한다. 실제 전문 에이전트 호출 시점이며, 내부 선택과 구별된다. 기존 그래프 구조 및 Final Advice 경계는 변경하지 않는다.

선택과 계획 컴파일은 코드 책임상 분리되어 있으나 현재 동일 Supervisor 노드 안에서 실행된다. 별도의 LangGraph 선택 노드를 새로 도입하지 않는다. 추가 Decision은 현재 최초 선택 직후 및 Profile 정보 확보 전에 필요한 경우만 실행한다. 데이터 결과에 따라 기존의 검증된 의존성과 후보 fanout을 수행하는 Dispatcher는 최초 의도 재분류를 수행하지 않는다.

### Guardrail과 실행 계약

서비스 정책/입력 공격/최종 표현 검증은 그래프 차원의 Guardrail 책임이다. 이번 변경은 신규 Guardrail 구현이나 모델 호출을 추가하지 않는다. 기존 output_guard와 서비스의 미지원 요청 처리도 변경하지 않는다. Guardrail 통합 전에도 Supervisor의 잘못된 템플릿·원문 근거·분기·금융계약 바인딩·프로필 저장 권한 검증은 유지한다.

`LOCKED_*`는 정책상 거부와 구별되는 실행 계약 중단이다. `STRICT_PROFILE_CHANGE_NOT_AUTHORIZED`는 저장 권한 검증이다. 기존 외부 오류 코드와 골든셋의 기대 거부 판정을 변경하지 않되, 관측에 failure_category와 안전한 검증 위치를 추가한다. 정상 목적에 필요한 대상이 없으면 가능한 경우 `ask_user`로 전환하며, 인증된 과거 후보가 없거나 미검증 실행 계약을 임의로 승인하지 않는다.

### 원문 및 효율

- 의미 요약(purpose)은 인용으로 판단하지 않는다. quote/대상/기관/제약은 원문에서 확인하며, 공백 구간 차이만 유일한 원문 부분 문자열로 복원한다. 금액/기간/부정 표현/문자 자체의 변경과 다른 분기에서의 슬롯 차용은 허용하지 않는다.
- 분기 조건과 `상품/정책 "정확한 이름"의 항목도 알려줘` 형태의 원문은 시나리오 옵션 경로에서만 처리한다. standalone fast lookup 규칙은 유지한다.
- 상품명 누락의 제한적 복구는 단일 `product_based_calculation`과 명시적으로 적힌 이름·금액 형식에 한정한다. 실제 이름의 존재 여부와 금융기관 식별은 검색 Agent가 확인한다. 모호한 표현·순번·일반 유형을 실제 대상 ID로 만들지 않는다.
- 정보 미확정은 전문 템플릿 선택을 일반 설명으로 바꿀 근거가 아니다. 기존 Profile 요구 정보 및 질문 경로를 사용한다.
- 동일 JSON Schema 부분만 `$defs/$ref`로 공유한다. 47개 등록 업무 정의, 1차 내부 분기 금지, 2차 허용 조합, 슬롯의 cardinality/enum을 유지한다. 빈 카탈로그 필드와 중복 현재 질문을 제거하고, 추가 Decision은 확정 시나리오와 추가 원문 중심으로 전달한다.
- 모델 HTTP 호출 시 논리적 입력/스키마/프롬프트 직렬화 바이트 크기 및 제공된 사용량의 reasoning/cache 토큰을 기록한다. 바이트 수는 청구 토큰 추정치가 아니다. 평가 시작/종료에 평가 코드 및 backend Agent 코드의 작업 트리 SHA256과 현재 HEAD tree/dirty 상태를 별도로 기록한다. 기존 기준 트리, 골든셋/지표 해시와 점수 의미는 유지한다.

### 검증 범위

회귀 테스트 `test_phase2_contract.py`는 정보 보존, 원문 범위, 실제 등록 레시피, 추가 호출 제외, 전문 템플릿 의도와 요구 정보 분리 및 스키마의 동치성을 검사한다. 실제 모델 분류 정확도, 통합 실행 결과, 토큰·시간 개선 수치는 동일 71건 재실행으로 확인해야 한다.


## 3차 안정화: 의미 선택 재사용과 실행 권한 분리

### 책임 경계

- 최초 Decision은 47개 등록 업무의 의미·상위 시나리오·일반 목적을 한 번에 판단한다. 시나리오의 명시적인 추가 공개 조회 목적도 `selections`로 반환할 수 있다. 최초 wire에는 여전히 `scenario_branch`, 실행계획, 에이전트 ID가 없다.
- `selection.quote`는 사용자 원문이다. 추가 목적의 quote에는 적용 조건과 조회 내용을 포함한다. `additional_work_quote`는 아직 의미 템플릿이 선택되지 않은 독립 목적의 실제 연속 원문에만 사용한다. 이미 선택된 목적 또는 기존 교체 목적을 반복하지 않는다.
- `semantic_reuse`는 기존 `CORE`, `OPTIONS`, 시나리오 레지스트리의 분기와 label을 이용한다. 등록 분기 역할의 자연어 표현을 근거로 정확한 단일 조건을 바인딩하며, 필요한 경우 바로 앞의 원문 조건을 유일하게 복구한다. 허용 분기라는 이유만으로 사용자의 의도를 추측하지 않는다. 원문 및 허용 조합 검증에 실패하면 기존 실행 차단 또는 명확화 경로를 사용한다.
- 기본 교체 후보 검색과 동일한 것으로 증명된 목적만 제외한다. 독립적인 공개 목록/정보 조회, 다른 조건·대상은 보존한다. 이미 확보된 템플릿의 원문을 반복한 추가 힌트는 제거하고, 미확정 목적만 제한된 추가 Decision에 전달한다. 중복 ID/다른 전략 가족/실행계획 및 분기 직접 생성은 금지한다. 동일 템플릿의 복수 분기 중복 실행은 기존 ID 유일성 계약 범위 밖이다.
- 추가 호출도 최대 2회 제한 안에 있으며, 이미 선택된 목적을 재선택하지 못한다. 추가 호출의 분기 ID는 기존 enum에 맞고 동시에 원문에서 서버가 확인할 수 있어야 한다. 명확한 분기 근거가 없으면 확인 질문 또는 기존 보호 경로를 사용한다. 임의 재시도/Planner는 없다.
- `info_contract`는 목록 크기 및 요청 개수의 공통 상한을 공유한다. 기존 scoped/numeric 계산의 계약 별칭, 숫자 및 금융 조건은 카탈로그 ID가 아니며 원문/기존 scoped 입력으로 전달한다. 실제 상품 기반 계산의 명시 상품 추출과 이전 공개 조회 바인딩은 유지한다.

### 실행 단계

최초 의미 판단 → 기본 업무 포함 관계 및 추가 목적의 분기 바인딩 → (필요할 때만 미해결 목적 추가 판단) → 확정 Route → 기존 Composer/Profile 정보 요구 → locked/scoped compiler의 DAG/명령 생성 및 검증 → LangGraph `plan_validator` / `dispatcher` → Agent → Final Advice. 외부 State, Agent 계약, Profile/Memory 내부 및 Guardrail은 변경하지 않는다. 서비스 정책과 실행 계약 검증은 분리하며, 저장·계약 권한 제한을 유지한다.

### 평가 버전

`agent_eval.v7_3_semantic_reuse`는 이전 `v7_2_template_calls` 골든셋 및 지표 파일을 그대로 사용하되, 선택된 원문 근거를 검증하고 서버가 바인딩한 첫 단계의 실제 템플릿 키를 관측한다. 독립적인 최종 골드와 비교하여 이미 충족된 경우 1회, 미해결 추가 목적이 남은 경우 2회를 요구한다. 단순히 1~2회 모두를 정답으로 인정하지 않는다. 최종 적용 템플릿/분기와 기존 거부 oracle은 변경하지 않는다. 원래 grading 함수의 기본 호출은 v7.2 로직을 유지한다. 새 live evaluator는 v7.3으로 명시한다. 과거 점수와 새 점수를 직접 비교하지 않는다.

이전 상담 근거 설명은 `context_correction`의 의도에 포함되지만 보호된 실행 경로 자체는 확대하지 않는다. SUP-FULL-V8-61의 기존 rejection oracle은 유지한다. 확인된 이전 상담 설명을 일반화하여 제공하는 기능과 해당 oracle 변경은 별도의 설계 검토가 필요하다.

현재 분기 표현 지원은 보수적이다. 복합·다중 분기 조건이나 유일한 원문 참조를 증명할 수 없는 경우 질문/차단 경로를 유지한다. 이는 추측에 의한 분기 배치보다 우선한다.
