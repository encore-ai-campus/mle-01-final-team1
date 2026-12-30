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

검색이 질문에서 요청한 금리 기준으로 정렬한 경우(후보 `rank_basis`)에는 그 서버 순위를 그대로 말할 수 있다. 1위 후보와 정렬 기준을 밝히고, 최고금리 기준이면 우대조건을 모두 채웠을 때 기준임과 기본금리를 함께 쓴다. 비교 섹션 문구도 정렬 기준을 밝힌다(`text_display.candidate_comparison_body`). `rank_basis`가 없으면 순위를 만들지 않는다.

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

`summary`는 선언된 C/M/F/D 결과 참조와 별도 I 입력 조건 참조를 `summary_refs`와 함께 사용할 수 있다. I는 결과 수치나 확정 정보의 근거가 아니다. `warnings`는 정성 설명으로 제한하며 모든 모델 텍스트에서 검증되지 않은 직접 숫자·금액·URL을 차단한다. `summary_refs`는 내부 초안에서만 사용하고 기존 최종 응답 스키마에는 추가하지 않는다. 기존 정성 summary 형식의 replay 및 결정론적 조회 초안도 허용한다. 섹션에서 실제 토큰을 사용할 경우 `refs`에도 선언해야 한다. 후보/원문 참조에 안전하지 않은 텍스트를 넣지 않는다. 원본 시계열·대시보드 데이터는 구조화 참조로 전달한다.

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

## 12. 2차 출력 개선: 입력 조건, 문장 단위 복구와 의미 보존

- `input_conditions.py`는 현재 질문의 유형화된 입력 구절, 검증된 실행 레이아웃의 시나리오 라벨·기간, 살아남은 검증 M 참조와 동일 원본에 결합된 계산 입력만 별도 I 참조로 구성한다. I는 사용자 진술 또는 계산 조건이며 금융 결과 증거가 아니다. 모델 context의 `input_conditions`는 기존 `references`와 분리하며 내부 초안의 summary_refs/section refs에서 사용할 수 있다. 최종 섹션의 metrics/fact_refs/evidence_refs와 후보/비교 판정에는 추가하지 않는다. Output Guard는 동일한 상태에서 입력 카탈로그를 재생성한다.
- `draft_recovery.py`는 오류 필드를 문장 단위로 처리한다. 일치하는 출처와 역할이 명확한 입력 표현만 I 참조로 변환하고, 임의 결과 숫자를 같은 수치의 M으로 추정 연결하지 않는다. 안전한 문장을 보존하고 손상된 문장에 실제 사용된 참조에서만 대상·시나리오·기간을 연결해 재구성한다. 그 방법으로 복구할 수 없는 경우에만 기존 승인된 범위의 fallback을 사용한다. 미등록 본문 참조, 링크, 권한 위반, 입력을 확정 결과로 승격하는 명시적 표현은 차단한다. 진단은 복구 방식/개수/필드만 기록하며 원문 개인정보를 추가 기록하지 않는다. 한 번의 모델 호출과 기존 정본 재검증을 유지한다.
- `metric_display.py`/`text_display.py`는 같은 지표명, 조사, 검증된 F 참조 대상명, 원본 상품 옵션과 가정 계산의 표현을 정리한다. 자료상 상품 금리·기간을 계산 예측이라고 표현하지 않되 공식 공시나 실제 적용으로 승격하지 않는다. 정책 추정·지급 미확정 상태 및 실행 가능성·세전세후·순자산 등의 계산 의미는 보존한다. 자격과 모집 상태의 안내를 분리한다. 같은 결과의 순수 반복 목록과 동일 경고를 줄이고, 자동 비교 경고는 실제 상품/정책 비교 그룹에 맞춘다. 기존에 필요한 구조화 근거와 명시적 하위 템플릿 근거 그룹 및 개별 금리 옵션의 근거 경계는 유지한다.
- 개별 strategy의 해석 지침을 강화하되 템플릿 ID, 선택·연결 및 계산 엔진은 변경하지 않는다. 평가 프로그램·골든셋·metrics, MainState, 외부 Graph, Output Guard, 프런트엔드 계약, 환경변수, CI는 변경하지 않는다. 두 기존 단위 테스트의 통합 상태 문구 기대값은 상태 분리 계약에 맞게 더 엄격하게 갱신했다. 신규 회귀는 `testing/test_input_and_meaning.py`에 추가했다. 실제 품질 개선 수치는 다음 동일 조건 Live 평가에서 확인한다.
## 3차 개선 — 참조 표현 및 전송 복구

내부 초안에서 `[[M0001]]`은 맥락 포함 참조, `[[M0001:v]]`는 간결한 값 표현 요청이다. `I/C/D`도 같은 구문을 사용할 수 있다. `refs` 및 `summary_refs`에는 항상 원래 ID만 선언한다. `:v`는 새 근거가 아니며, 지표·입력 출처·시나리오·방향·단위가 빠지는 경우 맥락 포함 형태로 안전하게 표시한다. 기존 초안과 replay 형식은 그대로 유효하다. 의미 검사와 입력 스코프 검사는 동일한 원본 ID로 실행한다.

통신 실패는 URL/본문/토큰을 기록하지 않고 오류 유형, 단계, 가능한 HTTP 상태와 errno만 진단에 보존한다. 일시적 전송 실패에서 기존 승인 원본만으로 `fallback_draft`와 `build_advice`가 통과하는 경우 `partial`로 반환하고 정본을 Output Guard에 전달한다. 재호출하지 않는다. 인증·설정·잘못된 모델 반환은 정상 답변으로 숨기지 않는다. 기존 `run_safe_fallback` 경로도 유지한다.

동률은 검증된 비교 행에 한해 한 번만 설명하며, 동일 조건 비교표 및 모든 D/M 근거는 그대로 남긴다. 비교 불가 사유는 지표 부재와 공통 지표의 비교 계약·조건 불일치를 구분한다. 상품의 가입/판매와 정책의 지원/모집 표현은 구분한다. 기존 계산, 후보 순서, 비교 자격, 프런트엔드 스키마는 변경하지 않는다. Judge 개선은 독립적으로 적용하며 이전 점수와 평가 계약 버전을 구분한다.

## 의미 계약 기반 최종 해석 (4차)

### 책임 경계

검증된 원본과 Supervisor 템플릿·업무 연결을 유지한다. Final Advice는 금융 계산이나 검색을 다시 하지 않는다. `tools/semantic_rules.py`는 승인된 Fund 도구의 결과 역할과 필수 해석을 선언하고, `tools/semantic_contract.py`는 실제로 남은 M 원본과 해당 `calculation_evidence` 및 명시적 템플릿 binding만 사용하여 요청 단위 의미 계약을 컴파일한다. 템플릿 추측이나 골든셋 ID 분기, 새로운 전략 점수화는 없다. 정량 비교와 순위 허용 여부는 기존 비교 계약의 권한이다.

계약은 결론(핵심 결과), 보충 결과(필수 해석에 필요한 수치), 계산 조건(실제 bound input), 해석(지표와 금융적 의미), 제한(실행·승인·실제 계약과의 구분)을 분리한다. 선택적 설명은 기존 참조 및 모델 표현에 남긴다. 명시적인 템플릿별 규칙은 해당 업무의 direct/explicit binding이 유일할 때만 적용한다. 알 수 없는 tool/template는 기존 중립 경로로 처리한다. 정확한 단순 facts 조회는 실제 계획의 요청 필드와 승인된 스칼라 F만 선택한다. 금리 옵션은 기존 조회 범위 선택을 보존한다.

### 실행 순서

1. 기존 Resolver가 승인된 결과·출처·조건을 확정한다.
2. 기존 개별 평가와 시나리오 비교를 수행한다. 차이와 동률은 기존 허용 비교 결과에서만 가져온다.
3. 의미 계약을 컴파일한다. 동일한 검증 행의 동률 수치는 공통 결과로 정리하고 모든 M/D 원본은 보존한다. 실제 계산 입력의 공통 조건만 공유한다.
4. 계약의 역할 및 참조를 모델에 전달한다. 최대 한 번의 LLM 호출은 자연스러운 맥락과 선택 행동을 보충한다. 필수 결론이나 조건을 새로 선정할 권한은 없다.
5. 기존 초안 형식/권한/숫자 검증을 통과시킨다. 잘못된 URL·미등록 본문 토큰·미승인 실행 주장은 실패로 유지한다. 선언된 유일한 동일 업무/동일 지표명/동일 단위/정확한 수치의 표현만 안전한 결과 토큰으로 복구한다. 정확한 조회 요약의 빈 sections는 검증된 F 근거가 있을 때만 최소 섹션으로 복구한다.
6. 서버가 필수 의미를 합성한다. 이미 정확히 표출한 결과·문장은 중복을 줄이고, 실제 조건·해석은 기존 섹션과 동일 scope일 때만 합친다. 모든 필수 문장 전달 여부를 카운트한다. 설명 없이 나열된 동률 M은 공통 결과로 압축한다. 실제 설명 문장을 임의로 삭제하지 않는다.
7. Output Guard가 같은 입력으로 동일 계약과 최종 초안을 재구성한다. 응답 스키마 및 Frontend 참조 필드 변경은 없다.

`diagnostics.semantic_contract`는 계약 버전, 필수 문장 수, 공통 지표 수, 서버 작성/이미 표시된 항목 수를 기록한다. 이는 전달 범위의 결정론적 확인이며 LLM 자연어의 완전한 의미 정합성이나 금융 적합성 점수를 보증하지 않는다. 가정 금리는 실제 승인 금리가 아니며, 계산된 환급금은 해지 실행이 아니다. 입력 I는 질문 인용, 시나리오 가정, 실제 계산 입력의 출처를 구분한다. 비교 제한이 개별 결과의 세전·세후 기준 미확인을 의미하지 않는다.

### 5차 개선: 근거 기반 의미 계약과 완료 조건

- `tools/calculation_inputs.py`는 승인된 Fund 결과에 결합된 `calculation_evidence.inputs`만 사용한다. 허용된 금융 필드와 `project_future_assets`의 `savings/deposits/loans[].terms`를 유형 검증해 추출한다. 기존 저축 납입액과 신규 적금 계획의 납입액은 별개 필드이다. 경로, 실행, 시나리오, 계산 식별자 및 포지션 인덱스를 보존한다. 전체 원본/일정/프로필을 복사하지 않는다. I 참조는 내부 표시 전용이며 출력 근거/수치 스키마를 바꾸지 않는다.
- `semantic_rules.py`는 의미를 `definition`, `observed`, `caution`으로 구분한다. 실제 반영 사실(`observed`)은 같은 승인 계산의 필수 입력/출력 근거가 있을 때만 활성화한다. 전망 기간 하나만으로 현금흐름을 반영했다고 주장하지 않으며 환급 지표 없는 계산에 환급금 결과를 추가하지 않는다. 일반 주의사항은 실제 계약/실행을 확정하지 않는다.
- `semantic_contract.py`는 기존 계약을 유지하면서 템플릿의 목적과 질문 관련성에 따라 주요/보조 지표를 구분한다. 주거비 비교는 비용, 묶이는 자기자금, 가용 현금을 중요 결과로 포함한다. 비교 허용 여부나 순위 판단은 기존 알고리즘을 따른다.
- `semantic_delivery.py`는 검증된 문장 단위 참조와 계산 범위, 명시적인 의미 역할별 개념 규칙을 이용해 이미 전달된 결론/조건/해석을 확인한다. 선언만 있는 참조, 다른 시나리오의 설명, 부정/불확실 표현은 전달을 증명하지 않는다. 누락된 의미만 기존 범위의 섹션에 보완한다. 모호한 자연어는 완전한 의미 동치로 간주하지 않는다. 승인된 공통/동률 결과의 단순 참조 나열은 압축하되 구조화 행과 원본 참조는 유지한다. 혼합 설명을 임의로 삭제하지 않는다.
- `semantic_contract.delivery.by_role`은 서버 보완과 기존 전달을 구분해 후속 평가에서 확인할 수 있는 내부 진단이다. `evidence_bound_meanings` 및 `caution_clauses`도 기록한다. 단일 LLM 호출, 기존 Output Guard, 후보 순서, 구조화 원본, MainState 및 외부 응답 계약은 유지한다. 이 진단은 자연어 전체의 의미 정확성을 보증하는 별도 심판이 아니다.

### 6차: 이중 계층의 공통 입력 및 의미 지침 압축

상위 시나리오의 실제 `branches`와 하위 `evaluations`의 업무·의존성·승인 참조는 그대로 유지한다. `explicit` 하위 바인딩에서 같은 템플릿/계산 도구가 모든 분기에 유일하게 연결된 경우에만 공통 의미를 병합한다. 단순 분기에서는 분기당 유일한 도구의 동일 범위를 사용하며, 불완전·모호한 연결은 독립적으로 유지한다. 동일한 입력은 원본 필드, 경로, 역할, 대상 및 값이 일치할 때만 하나의 모델용 항목과 원본 I 멤버 목록으로 표현한다. 중첩 금융 계약의 동일 인덱스만으로 병합하지 않는다. `members`의 각 행은 `[ref, scenario_id, task_id, calculation_alias]`이다. 원본 run ID 및 경로 검증은 서버의 비공개 카탈로그에 보존한다.

LLM 지침은 `guidance_catalog`와 `meaning_catalog`의 짧은 연결 구조를 사용하며 하위 업무의 참조 범위를 재분류하지 않는다. 최종 답변은 공통 조건과 분기별 변경 조건을 나누고, 공통 문장이 해당 공통 의미의 근거를 실제로 포함하면 서버가 반복하지 않는다. 복구는 입력 역할·단위·값·계산 범위가 일치하는 경우에만 원본 I 참조로 변환하며, 잘못된 사용자 귀속은 실제 출처로 교정한다. 제목을 안전한 일반 표현으로 복구하는 경우에도 검증된 본문과 참조는 유지한다. 원본 비교 행·후보·수치·MainState·외부 계약은 변경하지 않는다.

### 질문 중심의 대상 연결과 표현 권한

- `goal_ref`는 내부 식별자이며 이름으로 번역하지 않는다. 승인된 `allocate_goal_budget`의 입력 목표·결과 행·근거를 일치 확인하고, 질문의 명시 목표명과 목표 금액·기간이 유일하게 일치할 때만 그 이름을 표시한다. 불명확하면 목표 순서 및 확인된 금액·기간으로 구분한다. 원본 목표별 월 배정액을 필수 결론으로 유지한다.
- 복구는 선언된 참조, 목표, 금액, 월 배정 역할을 함께 확인한다. 단순 동일 값으로 목표를 바꾸거나 임의 계산하지 않는다.
- 시나리오 비교 가능 여부·차액·순위 결정은 기존 알고리즘만 담당한다. 실행 불가 전략의 개별 계산 결과는 참고할 수 있지만 이를 허용되지 않은 비교의 근거로 승격하지 않는다. 명백한 긍정형 권한 모순은 기존 복구 경로를 이용한다. 이 검사는 자연어 전반에 대한 완전한 의미 검증은 아니다.
- 검색 추천에서도 질문의 명시 예산을 입력 참조로 사용하되 승인·실제 납입 한도로 해석하지 않는다. 압축된 `guidance_catalog`, `meaning_catalog`, 공통 I 참조 및 의미 계약 v2를 유지한다.

### 시나리오·후보 결과의 귀속과 표시

- `tools/result_owners.py`는 전략명 또는 상품명이 문장이나 제목의 주어인데 인용한 M 참조가 명백히 다른 대상의 결과이면 `RESULT_OWNER_MISMATCH`로 처리한다. 비교 표현, 이름이 없는 문장, 두 대상의 값이 같은 경우에는 판정하지 않는다. `draft_recovery.py`가 실제 소유자의 이름으로 해당 문장만 다시 구성하며 LLM을 추가로 호출하지 않는다. 토큰 없이 우열 방향만 잘못 쓴 문장은 이 검사의 대상이 아니다.
- 한 분기에서 여러 상품을 계산하면 의미 섹션과 `safe_fallback.py`의 제목을 `전략 · 상품`으로 구분한다. 상품이 하나이면 기존처럼 전략명만 쓴다.
- 비교 가능 여부는 `comparison.core_gaps()`로 판단한다. 어떤 계산도 의존하지 않는 부가 공개 조회(`resolved.optional`)의 실패나 결과 없음은 비교를 막지 않고 안내 문구로 남긴다. 기본 계산과 필수 조회의 누락은 기존처럼 비교를 보류한다.
- 지표의 한글 이름은 `tools/metric_display.py`의 `METRIC_LABELS`와 화면의 `consultationView.ts` `names`에 함께 등록한다. `backend/tests/test_scenario_result_delivery.py`가 화면 목록의 누락을 확인한다.
