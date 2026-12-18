# Final Advice Agent 설계 및 개발 명세

| 항목 | 내용 |
|---|---|
| 프로젝트 | 청년 금융 Multi-Agent 상담 서비스 |
| 문서 기준 | 2026-12-17, Supervisor·Fund 권한 분리 개편(v7) 적용본 |
| 기준 소스 | main `af648d7f1e3cf3034ad8d09a1d418261787cb27a` + Supervisor·Fund v7 로컬 적용본 |
| 코드 위치 | `backend/agent/node_agents/final_advice_agent/` |
| 내부 계층 규격 | `final_advice.hierarchy.v2` |
| 템플릿 호환 | Supervisor 등록 54개, 시나리오 정의 19개 |

> v6 호환 개편으로 추가된 템플릿 해석 지침과 비교 규칙은 이미 기준 main에 반영되어 있다. v7은 Final Advice 구현 자체를 수정하지 않고 해당 입출력 및 계층 계약을 유지했다. 이 문서는 실제 소스 기준이며 운영 상담 성공률 또는 전체 v7 CI 통과를 주장하지 않는다.

## 1. 목적과 권한

Final Advice는 이미 실행된 전문 업무의 검수 결과를 사용자에게 이해하기 쉬운 형태로 정리하는 상향식 답변 계층이다. Supervisor가 상담을 하향식으로 업무 단위와 전략 분기로 분해한다면, Final Advice는 해당 실행 범위를 보존하여 개별 업무 조언을 먼저 구성하고 필요할 때 상위 시나리오를 종합한다.

| 주체 | 권한 |
|---|---|
| Supervisor | 상담 목적·확정 템플릿·분기·실행계획 결정 |
| Product / Policy | 현재 검색 결과·후보·검증 조건·공개 근거 |
| Fund | 금융 수치 및 계산의 원본 근거 |
| Review / Collector | 실행 식별자, 원본 근거, 계산 replay 및 결과 acceptance |
| Final Advice 알고리즘 | 결과 승인 범위 해석, 개별 업무 연결, 동일 기준 비교, 후보·근거 보존 |
| Final Advice LLM | 서버가 승인한 결과의 설명, 조건부 판단, 사용자 친화적 문장 구성 |
| Output Guard / Renderer | 최종 구조·출처·표현 검증 및 응답 표시 |

Final Advice는 신규 상품 검색, 금융 수치 재계산, 프로필 저장, 상담 재분류, 후보 삭제·교체·임의 순위 확정, 실제 계약 실행을 하지 않는다. 사용자가 이해할 수 있는 조언은 제공하되 미검증 자격·금리·전략을 확정하지 않는다.

## 2. 이중 계층 구조

```mermaid
flowchart TD
    P[현재 검증된 Plan / Agent 결과 / Review] --> R[Result Resolver: 승인된 원본 참조만 생성]
    R --> N[Native advice_flow: 현재 실행 범위 확인]
    N --> S{실제 경제적 시나리오 존재?}
    S -->|없음| I[단일 단계: 업무별 Individual Advice]
    S -->|있음| B1[분기 A의 개별 업무 조언]
    S -->|있음| B2[분기 B의 개별 업무 조언]
    S -->|선택적| B3[분기 C의 개별 업무 조언]
    B1 --> SY[Scenario Synthesis: 동일 기준 지표만 종합]
    B2 --> SY
    B3 --> SY
    I --> L[LLM 표현 또는 결정론적 조회/Fallback]
    SY --> L
    L --> G[Response Builder: 원본 토큰 치환 및 후보·근거 보존]
    G --> O[Output Guard / Renderer]
```

단일 상담에도 여러 업무가 있을 수 있다. 예를 들어 상품과 정책 병행, 여러 금융 목표의 로드맵은 독립 경제적 대안 비교가 아니므로 불필요한 시나리오 종합을 생성하지 않는다. 반대로 유지/전환, 주거비 비교, 저축·부채 배분처럼 동일 자원에 대한 독립 대안은 상위 분기를 보존한다.

기본 조언은 **알고리즘 + LLM** 구조이다. Individual Advice와 Scenario Synthesis를 각각 별도의 LLM으로 호출하지 않는다. 정상적인 단일 `run_final_advice`에서 검증된 context를 구성한 뒤 한 번의 `submit_advice` 호출에 개별 설명과 종합 표현을 담는다. 일부 공개 사실 조회 및 서버 safe fallback은 모델 없이 답변한다. 상위 Output Guard의 재호출/복구 및 전체 상담 예산은 기존 정책의 별도 영역이다.

## 3. 코드 구성 및 공개 API

```text
backend/agent/node_agents/final_advice_agent/
├── agent.py                           # 실행, repair feedback, 결과 상태
├── contracts.py                       # AdviceResult / 오류 계약
├── final_advice_agent_main.py         # 공개 클래스, builder, CLI
├── structured_response.py             # 구조화 응답 처리
├── orchestration/
│   └── preparation.py                 # resolver → hierarchy → comparison
├── individual_advice/
│   ├── registry.py                    # 54개 ID와 조언 전략
│   ├── evaluator.py                   # 업무 매핑 및 coverage
│   └── candidate_authority.py         # 후보 권한/원래 순서 보존
├── scenario_synthesis/
│   ├── synthesizer.py                 # native layout, 분기 종합 계약
│   ├── metrics.py                     # 지표별 유리한 방향과 동률
│   └── conditional_comparison.py      # 제한된 조건부 비교 허용
├── tools/
│   ├── result_resolver.py             # 현재 실행·원본·근거 검증
│   ├── comparison.py                  # 동일 기준 및 차이 계산
│   ├── response_builder.py            # 참조 토큰, 섹션, structured refs
│   ├── evidence_retention.py          # 생략된 검증 근거 보존
│   ├── source_text.py                 # 안전한 공개 원문/링크 검사
│   └── safe_fallback.py               # 검수 결과의 결정론적 표시
├── llm/
│   ├── openai_api.py
│   ├── prompts.py
│   └── hierarchy_guidance.py
└── testing/                           # fixture/replay/회귀
```

```python
from agent.node_agents.final_advice_agent.agent import (
    run_final_advice, prepare_advice, run_safe_fallback,
)
from agent.node_agents.final_advice_agent.final_advice_agent_main import (
    build_final_advice_agent,
)

# 실제 운영은 인증된 현재 MainState를 사용한다.
# result = run_final_advice(state, model=injected_model)
# resolved, comparison, context = prepare_advice(state)
# result = run_safe_fallback(state)
```

`prepare_advice`는 원본 검증과 개별/종합 알고리즘을 실행하지만 실제 LLM을 호출하지 않는다. `build_final_advice_agent().invoke(state, config, general=...)`도 기존 인터페이스로 제공된다. `general=True`는 실제 상위 경로가 일반 설명으로 승인한 경우에 사용한다. 실행 결과를 가진 상담을 일반 설명으로 우회하지 않는다.

## 4. 입력 State 및 실행 결과 승인

### 4.1 주요 입력

| State 항목 | 용도 |
|---|---|
| `messages`, `intent` | 현재 사용자 질문 및 상담 목적 |
| `consultation_id`, `turn_id` | 상담/턴 식별 |
| `execution_plan` | 현재 revision의 등록 업무·Agent·분기·의존성 |
| `scenario_state` | 실제 발행된 분기와 평가 기간 |
| `agent_results`, `review_results` | 현재 task별 원본 출력 및 검수 상태 |
| `workflow_report.template_gate` | 상위 템플릿 힌트 |
| `workflow_report.advice_template_bindings` | 검증 가능한 개별 업무와 템플릿 instance 연결 |
| `pending_input`, `phase` | 추가 질문·실행 중 상태 및 조언 가능 여부 |

별도의 원본 검색 DB나 Fund Tool Manager를 다시 실행해 답을 만드는 단계가 아니다. 승인되지 않은 이전 상담 결과를 현재 금융 근거로 사용하지 않는다.

### 4.2 Result Resolver 알고리즘

`tools/result_resolver.py::resolve_state`는 다음 순서로 현재 결과를 검증한다.

1. 입력 State, 현재 질문, 유효한 계획 revision, 유효한 task/scenario ID 및 개수 제한을 확인한다. 활성 작업이나 해결되지 않은 필수 입력 상태는 조언을 보류한다.
2. 작업 의존성을 위상 순서로 검사한다. 존재하지 않는 의존성, 순환, 금지된 분기 간 의존성은 차단한다.
3. 각 업무의 계획 상태가 `completed`이며 현재 `task_id`, `run_id`, `plan_revision`, `scenario_id`가 원본 envelope와 일치하는지 확인한다. 필요한 추가 입력이 없는 결과에 한하여 현재 Review의 `acceptance.status=passed`, `target_run_id`와 의존 업무의 승인 여부를 확인한다.
4. Product/Policy와 Fund의 결과 스키마 및 원본 근거를 검증해 후보·사실·수치·시계열 참조를 만든다. 미검증 항목은 누락/차단으로 기록한다.
5. Fund에서 반환한 후보·사실·계산의 provenance가 실제 현재 승인된 upstream을 참조하는지 확인한다. 무효인 계산과 해당 계산에 의존하는 파생 참조를 제거한다.
6. 승인된 원본 범위만 `Resolved`로 유지하며, 이후 평가·표현 계층은 여기서 생성한 참조만 사용한다.

유효한 일부 결과는 보존하되 전체 완료로 둔갑시키지 않는다. 공시 조건이 특정 후보 계산을 지지하지 못하여 제외된 경우(`excluded`)와 실제 미완료(`blocked`), 원본 검증 누락(`omissions`)은 구분한다. 검색 결과가 `no_match`/`partial`인 것도 현재 요청 범위의 증거이다. 상품이나 정책이 세상에 존재하지 않는다는 뜻은 아니다.

### 4.3 Fund 결과 검증

Fund는 `data.result_schema_version= fund.v3`의 계산 근거를 제공한다. Final Advice는 `calculation_alias`, `evidence_ref`, tool, 원본 `calculations[].data`의 값, unit, as_of, value_kind, amount_basis, feasible을 대조한다. 수치가 원본과 다르거나 실행 식별자, 후보 출처, 시계열 포인트 수 등이 맞지 않으면 사용하지 않는다.

`comparison_input_fields(tool)`는 등록 비교 규칙에 필요한 **원본 계산 입력 필드**를 알려 준다. v6 호환 개편에서 resolver가 이 필드 집합을 읽도록 변경했다. 주거비·부채 배분·복수 계약의 시작 조건 및 복리 주기 등이 누락되어 정상 결과가 비교 불가로 처리되는 문제를 방지한다. 다만 입력 필드의 존재가 비교 가능한 결과의 충분조건은 아니다.

### 4.4 원본 참조 토큰

| 종류 | 토큰 예시 | 의미 |
|---|---|---|
| C | `[[C0001]]` | 검수된 상품/정책 후보 |
| M | `[[M0001]]` | 원본 수치 및 단위 |
| F | `[[F0001]]` | 공개 사실 또는 금리 옵션 |
| T | `[[T0001]]` | 검증된 원문 텍스트 |
| D | `[[D0001]]` | 비교 가능한 원본 두 지표의 차이 |
| S | `S0001` | 시계열 descriptor |
| G | `G0001` | 목표 결과 descriptor |
| A | `A0001` | 자산 snapshot descriptor |
| R | `R0001` | 로드맵 원본 행 |

C/M/F/T/D는 본문에서 원본으로 치환할 수 있는 참조이다. S/G/A/R은 구조화된 데이터의 참조로 전달하며 본문에서 숫자 대신 임의 렌더링하지 않는다. 참조는 현재 요청 내에서 유효하다. 다른 상담의 토큰을 재사용하지 않는다.

## 5. 1차 계층 — Individual Advice

### 5.1 54개 템플릿, 13개 재사용 전략

`individual_advice/registry.py`는 Supervisor 업무 ID를 조언 전략으로 매핑하며 새 분류 모델을 호출하지 않는다. 그룹은 13개이고 템플릿 ID 집합은 Supervisor registry와 정확히 일치해야 한다. v6에서 추가한 7개 ID 및 기존 확장 2개 전략은 상세 해석 지침을 오버라이드한다. 모르는 ID를 받더라도 중립 전략으로 검증된 해당 업무만 해석하고 임의 분류하지 않는다.

| 전략 | 연결된 업무 ID |
|---|---|
| `explanation` | `general`, `context_correction` |
| `lookup` | `product_facts_lookup`, `policy_facts_lookup`, `product_lookup`, `policy_lookup`, `product_search`, `institution_products`, `policy_search`, `info_compare` |
| `public_rate` | `public_rate`, `fixed_rate_comparison` |
| `product` | `saving_recommendation`, `deposit_allocation`, `product_eligibility`, `product_based_calculation` |
| `policy` | `policy_eligibility`, `policy_portfolio`, `policy_benefit_projection` |
| `loan` | `loan_eligibility` |
| `combination` | `product_policy_combination`, `maintain_and_add` |
| `calculation` | `simple_calculation`, `savings_principal`, `deposit_allocation_calculation`, `loan_payment_calculation`, `cashflow_calculation`, `net_worth_calculation`, `debt_burden_calculation`, `housing_gap_calculation`, `goal_gap_calculation`, `asset_projection`, `savings_plan_comparison`, `housing_cost_comparison` |
| `goal` | `financial_goal`, `multi_goal_planning`, `goal_debt_allocation`, `goal_funding_comparison`, `savings_capacity_planning` |
| `contract` | `contract_switch`, `deposit_switch`, `policy_switch`, `contract_maturity`, `liquidity_crisis`, `budget_reallocation`, `existing_contract_projection`, `multi_contract_reallocation` |
| `liability` | `loan_repayment`, `loan_refinance`, `debt_vs_savings`, `loan_prepayment_calculation`, `loan_capacity_calculation` |
| `control` | `profile_update` |
| `neutral` | `custom` |

### 5.2 업무와 템플릿의 연결 알고리즘

`scenario_synthesis.synthesizer`는 Supervisor의 `planning/scenarios/advice_flow.py::describe_advice_flow`에서 현재 계획의 individual stage를 얻는다. 이후 `evaluate_stage`는 현재 stage의 자기 작업 및 승인된 shared dependency만 해석한다.

- 명시 `advice_template_bindings`가 있다면 현재 plan revision, turn 및 consultation ID, template ID 등록 여부, template instance ID 유일성, task 소유 분기, 중복 및 완전한 매핑을 검증한다.
- 상위 직접 템플릿 한 개만 확인된 경우 `direct_stage`로 해석할 수 있다. 이는 해당 단계의 목적이지 개별 하위 task가 어떤 leaf template인지 확정하는 근거가 아니다.
- 복수 업무의 힌트만 있는 경우, 잘못되거나 오래된 명시 매핑의 경우 각각 `unbound` 또는 `unbound_invalid_explicit`로 남긴다. objective/task ID의 이름에서 임의의 템플릿을 추측하지 않는다.
- 각 evaluation은 자기 task와 허용된 전이적 dependency closure에서만 원본 참조를 사용할 수 있다. 분기별 자금과 다른 후보의 금리·정책·계약을 섞지 않는다.

### 5.3 개별 결과 coverage 및 출력

업무 범위별 승인 run, 누락/차단/제외 task, 사용할 수 없는 task와 참조 개수를 집계한다. 하나의 업무가 성공했다고 다른 업무의 누락이 숨겨지지 않도록 한다.

| 상태 | 의미 |
|---|---|
| `completed` | 해당 scope에 필요한 검증 결과/유효 검색 outcome이 있고 미완료로 분류할 근거가 없는 경우 |
| `partial` | 승인된 일부 근거는 있지만 누락·차단·불완전 검색 결과가 있는 경우 |
| `blocked` | 승인된 사용 가능한 결과가 없음 |

`advice_hierarchy.branches[].evaluations`에 `template_id`, `template_instance_id`, `binding`, `task_ids`, `dependency_task_ids`, `strategy`, `guidance`, `refs`, `status`, `reference_counts` 등이 기록된다. `template_hints`는 참고 목적에 불과하다. `candidate_groups`는 task별 원래 검색 후보 순서와 자격·판매 상태를 보존한다.

### 5.4 확장 업무의 해석 규칙

| 업무 | 반드시 구분할 해석 |
|---|---|
| 기존 계약 전망 | 만기 추정 vs 확인된 해지 환급, 수수료·환수·원금 대비 손익 |
| 대출 조기상환 | 즉시 지출, 잔여 원금, 상환 기간, 이자 절감, 수수료 차감 후 절감 |
| 대출 상환 가능 원금 | 상환 예산 기반 추정 및 이론 상한 vs 실제 금융기관 승인 한도 |
| 미래 자산 전망 | 총자산·순자산·가용 현금·잠긴 자산·실행 가능성·세전/세후 |
| 저축안 비교 | 각 기간·월 납입액·총원금·이자·만기액; 원금 계산에 미존재 이자 추가 금지 |
| 주거비 비교 | 월 비용·총 비용·보증금·묶인 자기자금·잔여 대출 원금; 기회비용 제외 가정 |
| 복수 계약 운용 | 계약별 유지/해지, 순환급금, 종료일 가치, 월 예산, feasible 여부; 원금 이중 합산 금지 |
| 목표 저축·부채 배분 | 동일 의무상환 이후 여유예산, 목표 부족액, 잔여부채, 순포지션, 비용; 표본 비율을 최적값으로 단정 금지 |
| 목표 부족분 조달 | 자기자금 vs 가정 대출, 상환 예산·선납 수수료 부족액; 대출을 저축 성과로 합산 금지 |

v7은 이전 3분기 중간 배분 값을 사용자 명시 비율로 변경할 수 있고, 부족액 없는 분기는 대출 없음으로 처리하며, 자산 전망에 별도 추가 월 지출을 전달한다. Final Advice는 기존 반환 지표 및 실제 실행 분기 라벨을 사용한다. 사용자가 지정한 비율을 무조건 50%로 해석하지 않고 가정 대출이나 신규 이벤트의 결과를 만들지 않는다. 새로운 계산 도구나 외부 반환 스키마는 v7에서 추가되지 않았다.

## 6. 2차 계층 — Scenario Synthesis

### 6.1 실행 범위 검증

`describe_advice_flow`로 얻은 레이아웃, 현재 consultation/turn/revision, 각 분기의 accepted source runs로 `prepare_synthesis`를 호출할 수 있다. 이 결과를 통해 분기별 존재 여부 및 coverage를 확인한다. 필수 native 레이아웃을 읽지 못하거나 거부된 경우 임의 분기 종합을 하지 않는다. `guidance_only`로 등록된 미승인 실행은 확정 조언으로 승격하지 않는다.

`synthesis`의 주요 필드는 `mode`(`single` / `scenario_then_synthesis`), `coverage`, `native_contract`, `metric_comparison`, `ranking_authorized`, `incomplete_stages`, `missing_stages`, `metric_assessments`이다. 과거 세션 식별자가 없는 호출에서는 제한된 원본 수치를 유지할 수 있으나 인증된 세션 증명을 주장하지 않는다. 전체 전략 순위는 `ranking_authorized=false`이다.

### 6.2 정량 비교 알고리즘

`tools/comparison.py::_RULES`는 도구별 `(period_key, common_base_fields, allowed_metrics)`를 정의한다.

```text
for each (calculation_tool, metric_name):
    각 실제 시나리오에서 고유한 검증 metric을 하나씩 찾는다
    기준일, 단위, value_kind, 세전/세후 기준이 같은지 확인한다
    계산 입력의 기간이 실제 시나리오 horizon과 일치하는지 확인한다
    공통 시작 입력과 도구별 가정이 같은지 확인한다
    feasible=false, 원본 누락, 기준 불일치 또는 미완료를 검사한다
    승인된 경우에만 원본 지표 차이(대안 − 첫 번째 기준 분기)를 기록한다
```

차이 계산은 원본 Decimal 값의 차감이며 금융 원리금을 다시 산정하는 작업이 아니다. % 차이는 퍼센트포인트로 표시한다. 비교 규칙에 없는 지표는 독립 결과로 남긴다. 공통 기간만 맞는다고 모든 지표를 비교할 수 있는 것은 아니다.

| 등록 비교 도구 | 필수 공통 입력 예시 | 지표 예시 |
|---|---|---|
| `project_future_assets` | 기간·총자산·가용자산·총부채 | 예상 총/순자산, 현금, 부채, 비용/효과 |
| `calculate_deposit_maturity` | 기간·원금·이자 및 세금 규약 | 세전/세후 이자·만기액 |
| `calculate_savings_maturity` | 기간·월 납입액·납입시점·복리/세금 규약 | 세전/세후 이자·만기액 |
| `calculate_strategy_assets` | 기간·총투입 원금 | 예상 총자산·상품이자 |
| `calculate_goal_amount` | 기간·목표 금액·초기 목표자금 | 예상 목표액·부족액·필요 월 납입액·달성률 |
| `solve_savings_goal` | 기간·목표 금액·초기 목표자금, 금액 기준 | 목표액·부족액·필요 월 납입액·달성률 |
| `calculate_scoped_housing_cost` | 비교 기간·가용 현금 | 총/월 주거비, 묶인 자기자금, 잔여대출 |
| `calculate_scoped_reallocation` | 비교 기간·가용 현금·월 예산·두 계약의 확인된 가치/환급/납입액 | 비교 자산·현금·유지 가치·월 필요액 |
| `calculate_scoped_goal_debt` | 목표·초기자금·월 예산·기존 대출 조건 및 추가상환 수수료/허용 | 목표액·부족액·잔여부채·순포지션·이자·수수료 |

위 표는 실제 등록 규칙의 요약이다. 원금만 계산하는 `calculate_savings_principal`, 자기자금과 가정 대출처럼 서로 다른 도구의 결과는 자동 정량 비교 규칙으로 일반화하지 않는다. 저축안 A/B의 실제 기간 또는 월 납입액이 서로 다르면 독립 결과를 유지하고 같은 수익 기준이라고 단정하지 않는다. 자산 전망에서는 명시적 세전/세후 기준 및 `feasible=true`가 요구된다. 복수 계약 운용도 `feasible=true`가 필수다. 누락/미완료 분기의 종합은 보류하는 것이 원칙이다.

`conditional_comparison.py`는 특정 기존 계약 전환의 검증된 보수적 가정 등 제한된 예외를 판단한다. 조건부 수치 비교를 보존할 수 있지만, 부분 coverage 및 전체 전략 순위 금지는 유지한다. 이 예외가 임의의 누락 결과 보충 권한을 주지 않는다.

### 6.3 지표별 우열과 동률

`metrics.py`의 MAXIMIZE/MINIMIZE 집합은 의미가 명확한 **개별 지표에만** 비교 방향을 부여한다.

| 방향 | 대표 지표 |
|---|---|
| 큰 값이 유리한 지표 | 동일 기준 예상 순자산/총자산, 세후 만기액, 목표 달성액, 비교 자산, 순포지션 |
| 작은 값이 유리한 지표 | 동일 기준 주거비, 잔여부채, 목표 부족액, 이자, 추가상환 수수료 |
| 별도 해석 | 보증금에 묶인 자기자금, 확인된 계약 가치, 월 납입액 등 비교가 가능하더라도 선호의 방향을 자동 결정하지 않은 지표 |

모든 값이 같은 경우 동률이다. `metric_assessments.leading_scenario_ids`는 해당 지표의 유리한 분기 목록이며 전체 전략 승자가 아니다. 이 결과는 `append_metric_summary`로 서버가 요약 섹션을 만들 수 있다. 사용자 우선순위나 유동성, 조건부 자격, 불확실성이 다른데 단일 점수로 전체 순위를 매기지 않는다.

## 7. 후보 비교·보존 및 LLM 권한

검색의 후보 수와 경제적 전략 수는 서로 다르다. 후보 비교는 같은 분기·Agent·카테고리의 공개 조건을 나란히 표시한다. 동일 공시 기준일·금리 기준·기간·금리/상품/상환 방식이 확인되는 경우에만 동일 기준의 금리를 비교할 수 있다. 정책과 금융상품은 서로 다른 유형의 경제 효과이므로 단일 금액 순위로 섞지 않는다.

`candidate_authority.py`와 `response_builder.py`는 검수된 추천 후보의 원래 순서를 유지한다. LLM이 후보를 본문에서 누락하면 승인된 후보 roster와 원본 근거를 서버에서 보존·복원한다. 정보 조회의 후보를 개인화 추천으로 승격하지 않는다. 검색 원래 순서를 전체 금융 우열/최우선 개인 추천으로 단정하지 않는다. 자격 `eligible`과 판매 상태 `active`는 별도이다. `needs_check`/`unknown`은 추가 확인 또는 조건부로 안내한다.

모델은 사용자 목표와 현재 검증 결과에 근거한 조건부 해석을 제공할 수 있으나 새 후보 추가, 기존 후보 제거·교체, 검증 없는 순위, 전체 전략 승자·최적 비율을 생성할 수 없다. 특히 과거 추천을 현재 재조회할 때 과거 금리/자격과 현재 공시를 분리한다. 조회 실패를 판매 종료나 가입 불가로 단정하지 않는다. 장기 기억 자체의 조회·저장 판단은 통합 Profile과 Supervisor의 역할이다.

## 8. LLM 응답 구성 및 최종 검증

### 8.1 모델 context

`prepare_advice`는 `Resolved`의 참조 카탈로그, 원본 공개 필드 및 수치, branch/evaluation, 비교·coverage·조건 판정 정보를 모델 context로 구성한다. 원본 전체 프로필·비공개 raw memory·대규모 schedule을 무분별하게 전달하지 않는다. `MAX_CONTEXT_BYTES=180000` 등 기존 제한을 적용하며 필요한 근거가 한도를 넘어가면 임의 누락 대신 안전한 실패로 처리한다. 모델 API는 기존 Responses API 기반 설정을 사용한다.

### 8.2 초안 계약

모델이 반환하는 초안은 아래와 같은 형식이다. 예시 토큰은 실제 해당 실행의 참조가 있어야 유효하다.

```json
{
  "summary": "계산 결과: [[M0001]].",
  "summary_refs": ["M0001"],
  "sections": [
    {
      "title": "확인된 계산 결과",
      "body": "확인된 조건을 기준으로 해석한 계산 결과입니다.",
      "refs": ["M0001"]
    }
  ],
  "warnings": []
}
```

`summary`는 선언된 C/M/F/D 참조를 `summary_refs`와 함께 사용할 수 있다. `warnings`는 정성 설명으로 제한하며 모든 모델 텍스트에서 검증되지 않은 직접 숫자·금액·URL을 차단한다. `summary_refs`는 내부 초안에서만 사용하고 기존 최종 응답 스키마에는 추가하지 않는다. 기존 정성 summary 형식의 replay 및 결정론적 조회 초안도 허용한다. 섹션에서 실제 토큰을 사용할 경우 `refs`에도 선언해야 한다. 후보/원문 참조에 안전하지 않은 텍스트를 넣지 않는다. 원본 시계열·대시보드 데이터는 구조화 참조로 전달한다.

### 8.3 Response Builder와 반환

1차 개선: `tools/metric_display.py`가 검증된 지표명·수치·단위·가정·출처·기준·실행 상태를 함께 표현한다. 후보 자료가 있다고 실제 공시·지급을 확정하지 않으며, 실행 불가의 사유는 원본 계산에 확인된 경우에만 전달한다. `tools/draft_recovery.py`는 요약의 숫자/참조 오류 및 한정된 본문 표시 오류만 결정론적으로 복구한다. 수정 초안은 기존 `build_advice`와 Output Guard로 재검증하며 추가 모델 호출은 없다. 임의 후보 제외, URL, 미등록 본문 참조, 미승인 저장 주장은 계속 실패로 처리한다. 진단에는 수정 필드와 코드만 기록한다.

1. 초안의 키, 타입, 섹션/참조 개수 및 길이를 검사한다. 권한을 벗어난 순위·후보 선택 주장을 거부한다.
2. 원본 토큰을 정확한 승인 값/텍스트로 치환하고 단위·가정·출처를 붙인다. 참조 없는 숫자, 원문이 아닌 링크, 미허용 저장 주장을 차단한다.
3. 모델이 생략한 검증된 추천 후보 및 업무 근거를 서버에서 보존한다. 단일 업무의 같은 원본 범위는 기존 섹션에 구조화 참조를 합치고, 복수의 명시적 하위 템플릿과 시나리오별 근거 그룹은 유지한다. 필요한 누락 핵심 지표만 본문에 보충한다.
4. 기존 비교 허용 기준과 차액 계산은 유지한다. 확인된 기간·원금·기준·가정·실행 제한 사유를 설명하고 개별 결과와 전체 전략 우열을 구분한다. 지표별 요약은 질문 관련 방향 중심으로 작성하고 비교표/차이 참조를 모두 보존한다.
5. `advice_id`, `summary`, `sections`, `warnings`, `validation='pending'`인 최종 초안과 별도 `diagnostics`를 반환한다. 최종 통과 판정은 상위 Output Guard가 담당한다.

섹션은 `candidate_refs`, `metrics`, `fact_refs`, `source_text_refs`, `series_refs`, `goal_result_refs`, `asset_snapshot_refs`, `roadmap_refs`, `difference_refs`, `evidence_refs` 등 기존 필드를 참조한다. 표현과 원본 데이터가 같은 응답에서 연결되며 새로운 금융 근거를 생성하지 않는다.

| `AdviceResult.status` | 의미 |
|---|---|
| `draft_ready` | 검증된 결과로 정상 초안 구성 완료. Guard 통과와는 구분 |
| `partial` | 승인된 부분 결과 또는 비교 한계/fallback 존재 |
| `needs_input` | 필요한 입력 상태 해결 필요 |
| `blocked` | 검증된 원본 또는 유효 계약이 부족하여 답변 생성 보류 |
| `failed` | 모델·입력·초안·실행 계약의 실패 |

`diagnostics`에는 승인 task, blocked/omissions, 비교 상태, 모델 호출 수, hierarchy의 각 분기 상태 및 binding, 오류 코드가 담긴다. `run_safe_fallback`은 검수된 원본을 결정론적으로 표시할 수 있는 경우에만 부분 답변을 만든다. 검증 실패 결과를 정상 답변으로 대체하지 않는다.

## 9. 상담 흐름 예시

아래는 템플릿 적용과 책임 분리의 예시이며 실제 상담 테스트 결과가 아니다.

| 요청 | Individual Advice | Scenario Synthesis |
|---|---|---|
| 특정 적금 가입조건 조회 | 현재 검색된 공개 가입조건과 요청 항목 | 없음 |
| 적금과 청년 지원정책 병행 | 상품 만기 계산, 정책 자격 및 지원 조건을 각각 설명 | 상호보완 조언; 분기 생성 없음, 혜택 중복 합산 금지 |
| 기존 적금 유지 vs 전환 | 각 분기의 유지/해지/신규 운용 근거 | 동일 기간·투입금·과세·검증 조건만 비교 |
| 월세 vs 전세 | 월 비용, 반환 가정 보증금, 잔여 대출 및 유동성 | 공통 기간·현금 기준 비용 비교, 전체 최적 전략 확정 금지 |
| 목표 저축 vs 추가상환 | 각 비율의 달성액, 잔여부채, 비용, 순포지션 | 검증된 개별 지표의 유불리; 명시 중간안은 실제 라벨대로 표시 |
| 지출 목표 부족액 조달 | 자기자금과 가정 대출의 결과, 월 상환 및 선납비용 | 서로 다른 도구 결과의 독립 해석; 승인/전체 우열 보장 없음 |
| 지난번 추천 상품의 현재 금리 | 현재 재조회한 공개 원본과 과거 참조의 의미 | 신규 조건이 확인된 비교만 허용 |

## 10. 실행, 검증 및 평가

기존 `backend/.env`와 모델 설정을 사용한다. 1차 출력 계층 개선에서도 MainState, 외부 Graph, Output Guard, 평가기와 골든셋, 환경변수 및 CI/CD는 변경하지 않는다. 새 출력 회귀는 `testing/test_output_recovery.py`에서 검사한다. v7에서 Final Advice의 코드, 모델 호출 방식, Output Guard/Renderer, 환경변수 또는 CI/CD를 변경하지 않았다. 새 템플릿은 Supervisor registry와 Final Advice registry가 일치하고, 실제 task binding 및 원본 결과가 전달되며, 필요한 비교 입력 필드가 보존되는지 확인한다.

PowerShell, backend 폴더:

```powershell
uv run python -m pytest -q agent/node_agents/final_advice_agent/testing
uv run python -m pytest -q agent/node_agents/final_advice_agent/testing/test_v6_templates.py
uv run python -m agent_test.run --check
# 비용이 발생할 수 있는 실제 모델 답변 품질 평가
uv run python -m agent_test.run --agent final_advice_agent --mode live --judge
```

독립 회귀는 다른 Agent의 실제 DB나 LLM 호출 없이 고정된 검수 결과와 replay draft를 사용하여 다음 사항을 검사한다: registry 일치, 명시 task binding 및 stale/duplicate 거부, 자기 분기 근거의 격리, 동일 기준 및 세율/복리 차이 차단, 수치 참조 위변조, 후보 보존, 부분 결과 처리, 안전 fallback. 실제 문장 품질·상황에 맞는 조건부 조언·설명 충실도는 live Judge와 사람 검토가 필요하다. 기존 `backend/agent_test/final_advice_agent/golden_set/{questions,answers}.json`의 정답을 자동으로 현재 모델 결과에 맞춰 수정하지 않는다.

| 최신 검증 기록 | 상태 |
|---|---|
| v7 관련 로컬 회귀 (Supervisor, Final Advice, Fund 및 adaptive 정책 합계) | **569 passed, 466 subtests passed (4.65s)**, 실패 없음 |
| Ruff 0.17.7 | 통과 |
| v7 전체 백엔드 CI | 최신 전체 결과 미제공 |
| 실제 상담 자연어 품질·DB·LLM 통합 | 별도 검증 필요 |

위 수치는 사용자가 제공한 `붙여넣은 텍스트(1)(20261217-021839).txt`의 합산 회귀 기록이며 Final Advice 단독 정확도가 아니다. 이전 설계안의 과거 테스트 건수와 골든셋 점수를 현재 결과로 표기하지 않는다.

## 11. 유지보수 시 주의 및 향후 범위

- 템플릿 증가 시 `strategy_for`와 상세 guidance를 먼저 검토한다. 매 업무마다 별도 LLM, 새 계산 엔진, 새 전체 전략 랭킹을 추가하지 않는다.
- 정량 비교를 추가하려면 해당 Fund 원본의 실제 입력·unit·period·basis·feasible·기준일을 검증하고 `comparison_input_fields`로 원본 필요 필드를 보존한다. 범주가 다른 지표를 단일 금액으로 합치지 않는다.
- v7의 다양한 입력 모드를 기존 반환 규격으로 해석하도록 설계했으나, 모든 자연어 조건의 정량 비교 및 최적화가 구현된 것은 아니다. 예를 들어 서로 다른 저축 원금/기간의 투자효율 자동 정규화, 다중 부채 최적화, 주거비 기회비용, 서로 다른 도구의 목표 대출 비교는 별도 검증된 계산 계약이 필요하다.
- 실제 과거 추천 조회 성공 여부 및 새로운 비교에 필요한 원본 데이터는 Profile·검색·Dispatcher에서 결정된다. Final Advice는 조회 실패를 임의 답변으로 보완하지 않는다.

관련 명세: [Supervisor](SUPERVISOR.md), [Fund Agent](Fund_Agent_설계안.md), [통합 평가기](../../backend/agent_test/README.md).
