# Fund Agent 설계 및 개발 명세

| 항목 | 내용 |
|---|---|
| 프로젝트 | 청년 금융 Multi-Agent 상담 서비스 |
| 문서 기준 | 2026-12-17, Supervisor·Fund 권한 분리 개편(v7) 적용본 |
| 기준 소스 | main `af648d7f1e3cf3034ad8d09a1d418261787cb27a` + `supervisor_fund_authority_v7_main_patch.zip` |
| 코드 위치 / Agent ID | `backend/agent/node_agents/fund_agent/` / `fund` |
| 결과 계약 | `fund.v3` (유지) |
| 등록 도구 | 일반 25개, 서버 전용 4개, 총 29개 |

> v7은 Supervisor와 Fund의 연동 개편 식별자이다. Fund 결과 스키마나 외부 API 버전이 v7으로 변경된 것은 아니다. 이 문서는 원격 main과 로컬 적용된 v7 소스를 함께 기준으로 작성한다. 등록된 도구의 계산 기능과 Supervisor가 현재 운영에서 전달할 수 있는 입력 범위를 구분한다.

## 1. 설계 목적 및 역할

Fund Agent는 금융상품·정책의 검증 근거와 사용자가 제공한 금융 정보를 정해진 금융 함수로 계산하는 전문 에이전트이다. LLM은 일반 작업에서 적절한 도구와 입력 참조를 선택할 수 있지만, 수치 계산과 근거 검증은 Python으로 수행한다. 확정된 순수 연산과 검증된 scoped 시나리오는 모델 선택 없이 직접 실행한다.

| 계층 | 책임 |
|---|---|
| Supervisor | 계산 목적, 사용할 입력 범위, 선후행 관계, 비교 분기의 공통 조건 및 고정 계산 명세 |
| Profile | 사용자 정보 추출·검증·저장 및 이전 정보의 재확인 |
| Product / Policy | 상품·정책의 공개 조건 및 후보, 자격 및 근거 확인 |
| Fund | 계산 입력 해석·검증, 도구 선택 또는 서버 명세 해석, 결정론적 계산, 결과 근거·단위·가정 반환 |
| Final Advice | 이미 검증된 계산의 해석과 비교 가능한 지표 종합 |

Fund는 자체 상품/정책 검색, 실제 대출 승인, 계약 체결·해지, 사용자 정보 영속 변경, 최종 추천 순위 생성, UI 렌더링을 수행하지 않는다. 미확인 값은 자동으로 0으로 바꾸지 않으며, 실제 약정과 공개 자료 및 가정값을 구분한다.

## 2. 운영 구조 및 공개 인터페이스

```mermaid
flowchart TD
    S[Supervisor / Dispatcher] --> I[AgentInput: 해당 업무의 범위와 근거]
    I --> G{서버 전용 scoped job?}
    G -->|예| M[공통 scoped_fund 계약 검증]
    G -->|아니오| D{기존 deterministic / 후보 확정 계산?}
    D -->|예| P[등록된 직접 호출]
    D -->|아니오| L[Fund LLM: 1회 도구 선택]
    M --> T[ToolManager: 참조 해석 및 스키마 검증]
    P --> T
    L --> T
    T -->|확인 부족| B[needs_input]
    T -->|입력 충족| C[Python 금융 계산]
    C --> R[결과 / evidence / fund.v3]
    R --> V[Collector / Review: 원본 대조 및 replay]
    V --> A[Final Advice]
```

정상적인 단일 Fund 호출의 선택 모델은 최대 1회이다. 하나의 모델 응답에서 복수 도구를 선택하고 Python이 순서대로 실행할 수 있다(유효 호출 1~32개). 직접 실행은 모델 호출이 0회이다. 이 상한은 개별 Fund 실행에 대한 것이며 여러 후보·분기·검수 복구의 전체 상담 호출 수는 별도 Graph 예산에 따른다.

### 2.1 공개 진입점

```python
from agent.node_agents.fund_agent import (
    build_fund_agent, build_fund_binding,
    run_fund_agent, run_calculations, discover_tools, resolve_series,
)

# 운영 바인딩: 상위 Graph에 fund 키로 연결
binding = build_fund_binding()

# 기존 공통 AgentInput payload에 대한 호출
# result = build_fund_agent().invoke(payload, config=None)
# result = run_fund_agent(payload, model=injected_model)

# 테스트/서버 재현 진입점
# result = run_calculations(payload, calls, expected_tools=(...), trusted=False)
```

`FundAgent.invoke(payload, config)`와 `AgentBinding`의 공개 연결 방식을 유지한다. `trusted=True`는 인증된 서버 경계 또는 개발 검증용이며 외부 사용자나 LLM에게 부여하는 권한이 아니다. 테스트에서 injected model을 쓰더라도 실제 운영 입력 계약을 건너뛰어서는 안 된다.

### 2.2 폴더 구성

```text
backend/agent/node_agents/fund_agent/
├── __init__.py / __main__.py
├── fund_agent_main.py             # 공개 Agent, binding, CLI
├── fund_test.py / guided.py
├── runtime/
│   ├── agent.py                   # 직접 실행 / Tool Calling / envelope
│   ├── core.py                    # 타입, Decimal, ToolSpec, fund_tool
│   ├── tool_manager.py            # 입력 해석, 검증, provenance
│   ├── arithmetic.py              # 계산 보조
│   └── result_view.py             # fund.v3 참조 메타데이터
├── inputs/
│   ├── adapters.py                # scoped profile, 입력 및 후보 해석
│   └── search_adapter.py          # 검색 원본 참조 검증
├── llm/openai_api.py              # Responses API 모델 어댑터
├── tools/
│   ├── diagnosis.py
│   ├── deposits.py
│   ├── loans.py
│   ├── benefits.py
│   ├── goals.py
│   ├── projection.py
│   ├── consultation.py
│   ├── scoped_finance.py          # 서버 전용 4개 도구와 스키마
│   └── scoped_math.py             # 범위별 순수 산술
└── testing/                      # 독립 콘솔 및 replay 평가

backend/agent/contracts/scoped_fund.py  # v7 공통 dispatch 계약
```

## 3. 입력, 근거 및 도구 실행

### 3.1 AgentInput 주요 그룹

| 그룹 | 필드 및 의미 |
|---|---|
| 실행 ID | `task_id`, `run_id`, `plan_revision`, `scenario_id`: 현재 실행과 분기 일치 |
| 업무 요청 | `objective`, `user_query`: 수행 목적과 범위 |
| 상담 입력 | `consultation_inputs`, `source_quotes`, `extra_answers`: 검증된 값, 원문(공통 추가 질문에 숫자로 답한 값은 같은 값의 서버 표현), 승인된 구조화 답변 |
| 사용자 정보 | `profile_view`: Dispatcher가 허용한 프로필·보유 계약·부채 등 |
| 선행 근거 | `upstream_results`, `candidate_scope`: 현재 계획의 검수된 검색/계산 결과 및 해당 후보 범위 |
| 기존 실행 문맥 | `revision_feedback`, `prior_advice`: 기존 계약이 허용하는 범위에서만 활용 |

정확한 필드 형태는 공통 Graph 계약을 따른다. Fund 자체에서 DB나 외부 검색을 통해 누락값을 임의 보충하지 않는다. 일반 실행 시 확인된 입력을 우선하고, 없는 필드에만 허용된 동일 의미 상담 값과 프로필을 채운다. 명시적 `null`은 자동 보충하지 않는다. 단일 계약 계산에 다른 계약의 사실을 혼합하지 않는다.

### 3.2 입력 출처 해석

`ToolManager`는 사용자 원문 quote, 검증된 상담/답변/프로필 참조, 현재 후보·facts·선행 계산 참조 등을 허용된 범위에서 해석한다. 모델이 작성한 숫자 자체는 원문 또는 검증 근거가 아니다. `candidate_ref`는 source task/run과 후보 ID를 연결하고, 실제 `rate_option_id`와 계산 기간·상품 유형·금리 기준을 확인한다.

- 공시 기본금리, 최고금리, 실제 약정금리는 다른 값이다. 우대조건 미확인은 가정 또는 조건부 계산으로 처리한다.
- 약정금리를 중도해지율로 대체하지 않는다. 약관이 없으면 실제 정산금을 확정하지 않는다.
- 정책 효과는 실제 지급 유형·기간·중복 여부를 확인한다. LLM이 만든 지원금은 실제 지급 확정으로 승격하지 않는다.
- 후보별 만기 계산에서는 배정된 후보의 원본 옵션을 사용하고 다른 후보 조건을 섞지 않는다. 불충분한 공시로 일부 후보만 계산되지 않으면 원인과 범위를 별도로 남긴다.
- 검색이 최고금리 순으로 고른 후보(후보 투영본 `search_meta.rank_basis`가 `max_rate desc`)는 기본금리 기준(`maturity`)과 우대조건 충족 기준(`maturity_max_rate`, `rate_basis: max_rate`)으로 두 번 계산한다. 두 금리가 같거나, 사용자가 금리 기준을 직접 정했거나, 요청된 정렬이 최고금리가 아니면 한 번만 계산한다(`consultation/recovery.py` `candidate_maturity_call`).

대출 계산에 필요한 상환 방식(`repayment_method`), 금리 방식(`rate_kind`), 조기상환 금액·수수료, 조기상환 뒤 기간이 없으면 임의로 정하지 않고 사용자에게 묻는다. 상환 방식과 금리 방식은 선택형 질문이며, 답변은 도구의 등록 코드로 바꾸어 `extra_answers`로 전달한다. 질문할 수 있는 항목은 `candidates/partial_fund.py`의 `FUND_USER_FIELDS`가 정한다.

### 3.3 도구 등록과 산술 정책

`@fund_tool(group)` 데코레이터가 Pydantic `Input` 하위 모델의 타입과 함수 Docstring에서 `ToolSpec`을 만든다. `discover_tools()`는 등록 모듈을 순회하여 같은 이름의 도구가 중복되면 오류를 발생시킨다. `extra='forbid'`와 typed bounds를 적용하며 누락 필드와 유효하지 않은 입력은 계산 전에 차단한다. 원 단위 계산은 `Decimal` 및 명시된 반올림을 사용한다. 원화 입력의 보통 상한은 10^15원, 기간은 1~600개월, 일반 금리 타입은 0~100%이다. 양수 원금 등의 세부 조건은 해당 schema가 더 엄격하게 제한한다.

```text
call -> resolve input refs and provenance
     -> Pydantic schema validation
     -> deterministic tool function
     -> calculation record + original evidence
     -> metrics / descriptors
     -> standard AgentOutput
```

## 4. 현재 등록 도구 29개

main의 `discover_tools()` 및 `tests/test_fund_agent.py::test_tool_discovery` 기준이다. 일반 도구 25개와 서버 전용 4개를 합한 수이다. `request_missing_inputs`는 모델에 제공하는 보조 호출 스키마이며 등록 금융 계산 도구의 개수에는 포함하지 않는다.

| 영역 | 도구 | 주요 기능 |
|---|---|---|
| 기초 진단 | `calculate_cashflow` | 월 현금흐름 |
| 기초 진단 | `calculate_net_worth` | 현재 순자산 |
| 기초 진단 | `calculate_debt_burden` | 소득 대비 상환 부담 |
| 기초 진단 | `calculate_savings_capacity` | 저축 가능 여력 |
| 예·적금 | `calculate_deposit_maturity` | 예금 만기 원리금 |
| 예·적금 | `calculate_savings_maturity` | 월 납입 적금 만기 원리금 |
| 예·적금 | `calculate_savings_principal` | 이자 제외 총 납입 원금 |
| 예·적금 | `calculate_deposit_allocation` | 비상금 제외 예치 가능액 |
| 예·적금 | `calculate_early_termination` | 확인된 해지 정산금의 순환급/손익 |
| 예·적금 | `estimate_savings_termination` | 명시한 해지율에 따른 가정 추정 |
| 예·적금 | `calculate_strategy_assets` | 확인된 운용 포지션 가치 집계 |
| 예·적금 | `calculate_switch_break_even_rate` | 가정 조건의 전환 손익분기 금리 |
| 대출 | `calculate_loan_schedule` | 원리금균등·원금균등·만기일시 상환표 |
| 대출 | `calculate_early_repayment` | 조기상환 전후 이자 및 순절감 |
| 대출 | `solve_loan_capacity` | 월 상환예산·명시 상한 내 보수적 대출 원금 |
| 대출 | `calculate_housing_funding_gap` | 전세보증금의 자기자금 부족액 |
| 정책 | `calculate_policy_benefit` | 지원 효과 및 지급 일정 |
| 목표 | `calculate_funding_gap` | 목표 필요자금과 현재 가용자금 차이 |
| 목표 | `calculate_goal_amount` | 초기자금과 월 납입으로 달성액/부족액 계산 |
| 목표 | `solve_savings_goal` | 금리·세율·납입한도 기반 필요 월 납입액 역산 |
| 목표 | `solve_goal_period` | 이자 제외 필요 기간 역산 |
| 목표 | `calculate_target_horizon` | 기준일~목표일의 완전한 달력 개월 수 |
| 목표 | `allocate_goal_budget` | 우선순위별 공통 예산 배분 |
| 목표 | `allocate_goal_schedule` | 목표별 납입 일정 구성 |
| 자산 전망 | `project_future_assets` | 월별 자산·부채·현금흐름 시뮬레이션 |
| 서버 전용 | `calculate_scoped_housing_cost` | 월세/전세 단일 대안의 비용·유동성 |
| 서버 전용 | `calculate_scoped_reallocation` | 두 계약의 유지·해지 운용안 |
| 서버 전용 | `calculate_scoped_goal_debt` | 목표 저축과 기존 대출 추가상환 배분 |
| 서버 전용 | `calculate_scoped_goal_funding` | 지출 목표의 가정 부족분 대출 비용 및 부담 |

## 5. 주요 계산 알고리즘

### 5.1 예금·적금·해지

예금은 원금, 명목 연이율, 기간, 단리/복리 방식 및 복리 주기, 세율을 입력으로 한다. 단리의 세전 이자는 원금 × 연이율(소수) × 기간(연)이며, 복리는 해당 주기에 따라 평가한다. 적금은 각 납입액이 실제로 이자를 얻는 기간이 다르므로 납입 시점(월초/월말)을 구분하여 누적한다. 결과는 원금·세전 이자·세후 이자·만기액을 구분하며 세율이 없으면 세후 수령액을 확정하지 않는다. 실제 구현의 반올림 및 불완전 기간 처리 규칙은 `tools/deposits.py`가 원본이다.

`calculate_early_termination`은 실제 확정 정산금에서 별도의 수수료와 환수금을 차감하고 원금 대비 순손익을 계산한다. 이미 비용이 차감된 정산금을 다시 차감하지 않도록 입력 의미를 확인한다. `estimate_savings_termination`은 가정한 해지율 및 납입시점에 대한 추정치이며 은행 확정 수령액이 아니다.

### 5.2 대출 및 조기상환

`tools/loans.py`의 월 이율은 명목 연이율/12이다. 매월 잔액에 원 단위 이자를 계산한다. 원리금균등은 이론 월 상환액을 바탕으로 원금분을 분리하고, 원금균등은 월별 원금 배정을 계산하며, 만기일시는 마지막 달에 잔여 원금을 정산한다. 모든 방식은 마지막 달 잔액을 정산한다. 변동금리 가정(`variable_assumed`)은 명시 금리가 일정하다는 조건부 계산이며 실제 미래 금리 경로가 아니다.

- 조기상환: 현재 원금, 즉시 상환액, 수수료, 기존·변경 잔여기간으로 기존 상환표와 조기상환 후 상환표를 비교한다. `interest_saved_krw` 및 `net_saving_krw`(수수료 차감), 잔여 원금 및 즉시 현금 유출을 구분한다.
- 대출 원금 역산: 이론적 상환 가능 원금 상한을 계산한 뒤 실제 원 단위 스케줄의 모든 월 납입액이 예산 이내인지 검사한다. 반올림 때문에 비단조적인 경우 보수적으로 하향 조정한다. 금융기관 승인 한도 또는 정확한 최대 대출 원금을 보장하지 않는다.
- 대출 비용에 수수료가 미확인이라면 이자와 확인된 비용을 구분한다. 가정 비용을 실제 적용금리로 제시하지 않는다.

### 5.3 목표·현금흐름·자산 전망

`calculate_goal_amount`는 확인된 초기자금, 기간, 월 납입액 및 검증된 사용 가능 지원금을 바탕으로 목표금액/부족액 등을 계산한다. `solve_savings_goal`은 순방향 만기함수에 대한 정수 이분 탐색을 사용하여 최소 필요 월 납입액과 현재 예산/상품 한도를 비교한다. 세후 목표에는 세율이 필요하다. `solve_goal_period`는 이자 미반영의 부족금액/월 납입액 역산이며 상품 만기 후 금리를 임의 연장하지 않는다.

`allocate_goal_budget` / `allocate_goal_schedule`은 공통 예산과 목표별 초기자금이 중복 사용되지 않도록 한다. 모든 가능한 조합의 수익 최적화 또는 실제 금융상품 선택을 담당하지 않는다.

`project_future_assets`는 `ProjectionInput`의 자산/가용자산/부채, 월 소득·필수 지출·기존 상환/납입, 신규 예금/적금/대출, 정책 효과, 일회성 이벤트 및 평가 기간을 사용한다. 월별 자산 이동, 현금 유출입, 상환, 만기 정산을 추적하고 총자산과 순자산·현금·미만기 원금을 분리한다. 동일 정책효과 및 거래 ID 중복, 범위를 벗어난 이벤트, 현금 부족 및 기존 부채 일정 불명확 등을 확인한다. `feasible=false`인 전망은 실현 가능한 결과로 확정하지 않는다.

**도구 능력과 연결 범위 구분:** 현재 확장된 Supervisor의 `asset_projection` scoped 레시피는 명시한 단일 스칼라 현금흐름 및 v7의 별도 추가 월 지출을 지원한다. 기존 Fund의 `project_future_assets`는 더 넓은 구조화 입력을 받지만, 해당 레시피는 부채 일정, 신규 계약·정책 효과·일회성 이벤트의 전체 연결을 구현하지 않았다. 부채가 0이 아닌 scoped 입력 등은 검증에서 보류한다.

## 6. 신규/확장 템플릿과 도구 매핑

| Supervisor 업무 | Fund 실행 |
|---|---|
| `existing_contract_projection` | `calculate_early_termination` 또는 `calculate_deposit_maturity` / `calculate_savings_maturity` |
| `loan_prepayment_calculation` | `calculate_early_repayment` |
| `loan_capacity_calculation` | `solve_loan_capacity` |
| `asset_projection` | `project_future_assets` |
| `savings_plan_comparison` | A/B 각각 `calculate_savings_principal` 또는 `calculate_savings_maturity` |
| `housing_cost_comparison` | 월세/전세 각각 `calculate_scoped_housing_cost` |
| `multi_contract_reallocation` | 운용안 A/B 각각 `calculate_scoped_reallocation` |
| `goal_debt_allocation` | 3개 배분안 각각 `calculate_scoped_goal_debt` |
| `goal_funding_comparison` | 자기자금 `calculate_goal_amount` + 부족액 가정 `calculate_scoped_goal_funding` |

템플릿은 상담 업무의 단위이고 도구는 재사용 가능한 계산의 단위이다. 54개 업무 각각에 전용 도구를 추가하지 않는다. 기존 금융 함수를 재사용하고, 정확한 분기별 입력이 필요한 4개 산술만 별도 등록했다. 원금 비교는 금리·세율이 필요 없고, 이자 비교는 명시한 이자방식과 각 금리·납입시점에 따라 처리한다. 서로 다른 기간/원금을 같은 수익률 비교로 해석하는 것은 Fund 및 Final Advice의 권한이 아니다.

## 7. 서버 전용 4개 도구의 계산 명세

`scoped_finance.py`는 타입·스키마·등록 및 공통 loan schedule 사용을 담당하고, `scoped_math.py`는 I/O 없는 순수 계산을 담당한다. 다음 식은 구현 범위를 이해하기 위한 개념식이며 실제 단위·반올림은 코드가 우선한다.

### 7.1 주거비 — `calculate_scoped_housing_cost`

- 공통 기간 H, 가용 현금 C, 대안별 보증금 D, 비환급 비용 F, 월세 R, 명목 연금리 r을 사용한다.
- 비용 차감 현금 = C−F. 자기자금으로 충당한 보증금 = min(D, C−F). 부족액 = D−자기자금 보증금.
- 전세 월 이자 = 부족액 × 연이율(%) / 1,200의 원 단위 반올림. 비교 주거비 = F + H × (월세 + 월 이자).
- 보증금과 대출 원금은 비용과 별도로 반환한다. `locked_own_deposit_krw`, `refundable_deposit_krw`, `remaining_cash_krw`, `remaining_loan_principal_krw` 등을 제공한다.
- 월세 보증금의 대출 조달 및 혼합 월세·전세는 지원하지 않는다. 비용이 가용 현금을 초과하면 차단한다. 전세 부족액이 없으면 대출 금리를 요구하지 않는다. 보증금 전액 반환·고정금리 만기일시·기회비용 제외 가정이다.

### 7.2 복수 계약 — `calculate_scoped_reallocation`

각 계약 A/B의 비교 종료일 확인된 순수령액, 지금 해지할 때의 순환급금, 유지 월 납입액 및 운용안별 `keep` / `terminate`를 받는다. 공통 월 여유예산보다 유지 납입액 합계가 크면 `feasible=false`와 부족액을 반환하고 미래 잔액을 억지로 계산하지 않는다.

실행 가능한 경우:

```text
즉시 순환급금 = 해지 계약의 순환급 합계
월 잔여 예산 = 공통 월 가용예산 − 유지 계약 월 납입 합계
종료일 현금 = 계약 밖 가용 현금 + 즉시 순환급금 + 월 잔여 예산 × 기간
비교 종료일 자산 = 종료일 현금 + 유지 계약 확인 순수령액의 합계
```

유지 순수령액은 평가일까지의 납입분을 포함하므로 다시 원금을 합산하지 않는다. 잔여 예산 및 환급금은 이자 없이 현금으로 보관한다. 계약 수 2개와 비교안 2개를 지원하는 제한된 경로이며 자동 상품 재투자나 실제 계약 실행은 하지 않는다.

### 7.3 목표 저축·부채 배분 — `calculate_scoped_goal_debt`

기존 대출의 잔여 원금·고정 연이율·남은 기간·상환 방식·월별 추가상환 수수료 및 허용 여부를 확인한다. `calculate_loan_schedule`로 기존 의무상환표를 얻는다. 각 월에 기존 의무상환을 적용하고 같은 월 여유예산을 저축과 추가상환에 배분한다. 추가상환액은 현재 잔액과 수수료 조건을 초과할 수 없으며, 완제 등으로 남은 의무상환 예산 및 미사용 여유예산은 목표 저축으로 이동한다.

```text
상환 배정액 = 월 여유예산 × (100 − 저축 비율) // 100
추가 원금 상환 = min(잔여부채, max(0, 상환 배정액 − 수수료))
저축 추가 = 월 여유예산 − 추가 원금 상환 − 적용 수수료
순포지션 = 목표 저축 잔액 − 잔여부채
```

목표 달성액, 부족액, 잔여부채, 총 이자, 추가상환 수수료와 순포지션을 반환한다. 저축 이자는 반영하지 않는다. v7의 중간 비율은 Supervisor의 명시·검증된 정수 비율을 사용한다. Fund 스키마 자체는 `savings_share_pct` 0~100의 정수이고, 기존 100/50/0은 전략의 표본이다. 여러 비율 탐색/자동 최적 배분과 다중 부채 상환 우선순위는 구현하지 않았다.

### 7.4 목표 부족자금 — `calculate_scoped_goal_funding`

지출 목적의 목표 금액을 자기자금과 목표일까지의 저축으로 마련하는 상황을 가정한다.

```text
예상 자기자금 = 초기 목표자금 + 월 여유예산 × 목표 기간
부족액 = max(0, 목표 금액 − 예상 자기자금)
가정 대출 원금 = 부족액
```

부족액이 양수일 때만 금리, 상환기간·방식, 별도 총수수료, 지출 후 월 상환 가능 예산을 요구한다. 대출 상환표로 최대 월 상환액, 이자 총액 및 월 예산 부족액을 계산한다. 선납 수수료는 별도 현금 부담이며 부족액 대출에 암묵적으로 더하지 않는다. 부족액이 0이면 신규 대출·이자·수수료·상환 부담은 0이다. 이 0은 필요한 정보가 없어서 대체한 값이 아니라 대출이 필요 없다는 계산의 결과이다. `projected_goal_amount_krw`는 자기자금이고 대출액을 저축 성과나 순자산 증가로 합산하지 않는다. 실제 대출 자격/상품/승인은 별도의 업무이다.

## 8. 과잉 간섭 금지와 공통 scoped 실행 계약

일반 목표 업무의 구체 도구 이름을 Supervisor가 지시하지 않도록 v7에서 조정했다. 기존 정확 문법, 후보 금리 옵션과 확정 입력, 고정 비교의 수치 안전성을 위해 검증된 직접 경로는 예외적으로 유지한다.

`agent/contracts/scoped_fund.py`는 `supervisor_scoped_execution_v1`의 wire를 변경하지 않고 공통 해석 코드를 제공한다. 기존 Supervisor `scoped_runtime.py`는 동일 함수를 재노출하므로 Dispatcher와 Review의 기존 연결이 유지된다. Fund 런타임은 공통 계약에서 `fund_calls`를 가져오며 Supervisor 내부 구현에 직접 의존하지 않는다.

- task ID의 `sv5_` 접두사, objective 표식, digest, branch, 허용 도구, 참조/상수 범위를 확인한다. digest는 무결성 검사이며 인증된 Dispatcher가 발행했다는 서버 경계가 별도로 필요하다.
- 각 입력은 `consultation.<field>.value` 참조로 실행된다. 다른 분기의 프로필·전체 사용자 입력·과거 Advice를 고정 작업에 임의 보충하지 않는다.
- 서버 전용 4개 `calculate_scoped_*`는 도구 레지스트리에 있지만 일반 LLM의 `bind_tools`에서 제외한다. 비신뢰 경로에서 해당 도구 이름을 요청해도 실행하지 않는다. 예약된 표식에 적절한 manifest가 없으면 모델로 fallback하지 않는다.
- 일반 도구 25개는 기존 schema와 모델의 도구 선택 경로를 유지한다. `request_missing_inputs`로 필요한 입력을 요청할 수 있다. 모델에게 신뢰 실행 권한이나 실제 금융 수치 생성 권한을 부여하지 않는다.

## 9. 반환 계약과 검수

`AgentOutput`은 현재 task/run/revision/scenario ID, status, summary, data, evidence_refs, warnings, needed_fields를 유지한다. 개별 도구의 결과와 실제 검증 근거는 다음과 같은 구조를 갖는다(설명용 필드 개요).

| `data` 주요 필드 | 의미 |
|---|---|
| `result_schema_version` | `fund.v3` |
| `as_of` | 계산 기준일(기존 계약 기준일과 불일치하지 않아야 함) |
| `calculations` | alias, tool, status, 실제 계산 data, evidence_ref, provenance |
| `calculation_evidence` | 근거별 도구와 실제 입력, 계산 alias, 출처 |
| `metrics` | 원본 계산의 수치, 단위, value_kind, metric ID 및 실행 식별자 |
| `series` | 원본 schedule의 참조 및 열/포인트 개수; 시계열 중복 복사 없음 |
| `goal_results`, `asset_snapshots` | 지원하는 도구의 원본 결과 참조 |

`runtime/result_view.py`는 수치 접미사와 도구의 명시된 의미에 따라 단위를 표시하며 `gross`/`net`, `feasible`, `as_of` 등을 보존한다. `actual`, `estimated`, `planned`, `assumed`의 의미를 혼동하지 않는다. `series`는 같은 AgentOutput의 alias와 schedule을 참조하며 `resolve_series`로 원본 rows를 읽는다. 신규 scoped 계산은 반환 원본·metrics를 활용하며 모든 도구가 별도의 시계열/goal descriptor를 생성하는 것은 아니다.

Collector/Review는 현재 실행 ID, 결과 스키마, 원본 근거, 재실행 가능한 도구 입력을 검증한다. scoped 작업에서는 추가로 Supervisor의 승인 manifest에 선언된 입력·상수와 실제 evidence를 대조한다. `completed`와 실제 검수 통과는 구분한다. `needs_input`은 수치 결과가 없는 필수 정보 부족이고, `failed`는 형식·실행·권한 등 실패이다. 일부 유효 결과의 취급은 상위 Graph와 Final Advice 계약을 따른다. Fund가 임의로 검수 통과 상태를 발행하지 않는다.

## 10. 환경 및 평가

기존 `backend/.env`, `OPENAI_API_KEY`, `FUND_AGENT_MODEL`(선택) 또는 `OPENAI_MODEL`을 사용한다. 모델 timeout 및 전체 상담 예산은 기존 설정을 따른다. v7에서 새 라이브러리·환경변수·CI 변경은 없다.

PowerShell, backend 폴더:

```powershell
uv run python -m pytest -q tests/test_fund_agent.py tests/test_fund_v3.py
uv run python -m pytest -q agent/supervisor/testing/regression/test_scoped_jobs.py agent/supervisor/testing/regression/test_scoped_tool_math.py agent/supervisor/testing/regression/test_scoped_integration.py
uv run python -m agent_test.run --check
# 실모델 평가는 별도 API 비용이 발생할 수 있음
uv run python -m agent_test.run --agent fund_agent --mode live --judge
```

독립 평가에서는 다른 Agent의 실제 DB를 요구하지 않는 고정 `AgentInput`, 명시 근거와 예상 도구/결과를 사용한다. 일반 Tool Calling 선택 품질, 출처/스키마 거부, 단위·반올림·경계값, 실제 수치, 부족 입력 처리, 서버 전용 도구 노출 차단을 검증한다. 통합에서는 Dispatcher에서 분기별 입력 투영 → 실제 Fund → Review replay → Final Advice 참조가 일치하는지 추가 확인한다. 테스트 fixture의 성공을 실서비스 계산 성공률로 혼동하지 않는다.

## 11. 검증 기록 및 남은 범위

| 검증 | 상태 |
|---|---|
| v7 실제 로컬 관련 회귀 | Supervisor·Final Advice·adaptive·Fund 포함 **569 passed, 466 subtests passed (4.65s)** |
| Ruff 0.17.7 | 통과 |
| 서버 전용 4개 도구 | 등록 및 비노출 원칙 유지, 신규 schema/산술·scoped 통합 회귀 포함 |
| v7 전체 Backend CI | 최신 결과는 이 문서 작성 시 미제공 |
| 실제 DB·실모델 품질 | 별도 확인 필요 |

v7은 새로운 계산 도구를 추가하지 않았다. 목표 이자 포함 기간 역산, 복수 부채 최적 배분, 임의 계약 목록, 주거비 변동금리·기회비용, 실제 부족액 기반 대출 상품 연동, 부채 일정/신규 이벤트의 완전한 scoped 연결은 향후 개선 영역이다. 실제로 지원하지 않는 계산을 문서에서 지원 완료로 표현하지 않는다.

관련 명세: [Supervisor](SUPERVISOR.md), [Final Advice](Final_Advice_Agent.md), [통합 평가기](../../backend/agent_test/README.md).
