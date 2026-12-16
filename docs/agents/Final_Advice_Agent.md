# Final Advice Agent 설계안

> **대상 버전:** Final Advice Agent v0.2 전체 교체본  
> **연동 기준:** Supervisor v0.6  
> **대상 경로:** `backend/agent/node_agents/final_advice_agent/`  
> **권장 문서 위치:** `docs/agents/Final_Advice_Agent_설계안.md`  
> **작성일:** 2026-12-15

이 문서는 `final_advice_agent_complete_v02.zip`과 `supervisor_complete_v06(1).zip`의 실제 소스 및 동봉 QA 기록을 기준으로 작성했다. 구현된 동작과 향후 개선 사항을 구분한다. 상위 그래프, Output Guard, Renderer 등은 기존 저장소의 연결 계약을 전제로 하며, 전체 통합 실행을 완료했다는 의미는 아니다.

## 목차

- [1. 설계 목적과 원칙](#1-설계-목적과-원칙)
- [2. 전체 처리 구조](#2-전체-처리-구조)
- [3. 입력과 반환 계약](#3-입력과-반환-계약)
- [4. 원본 실행 결과 검증 알고리즘](#4-원본-실행-결과-검증-알고리즘)
- [5. 1차 계층 — Individual Advice](#5-1차-계층--individual-advice)
- [6. 2차 계층 — Scenario Synthesis](#6-2차-계층--scenario-synthesis)
- [7. 후보 비교·보존 알고리즘](#7-후보-비교보존-알고리즘)
- [8. LLM 조언 생성과 응답 검증](#8-llm-조언-생성과-응답-검증)
- [9. 예외 처리 및 실행 효율](#9-예외-처리-및-실행-효율)
- [10. 상담 흐름 예시](#10-상담-흐름-예시)
- [11. 폴더 구성 및 개발 가이드](#11-폴더-구성-및-개발-가이드)
- [12. 테스트 및 검증 범위](#12-테스트-및-검증-범위)
- [13. 현재 제한과 확장 방향](#13-현재-제한과-확장-방향)

---

## 1. 설계 목적과 원칙

Final Advice Agent는 전문 에이전트가 검색하거나 계산한 결과를 검증된 참조 단위로 정리하고, 사용자 질문에 대응하는 개별 조언과 필요한 시나리오 종합 조언을 생성한다. 검색과 금융 계산을 반복하는 에이전트가 아니라, **이미 수행된 상담 결과를 평가·해석·조합하여 최종 답변 초안을 작성하는 계층**이다.

Supervisor가 상담을 하향식으로 분해한다면 Final Advice는 동일한 실행 구조를 상향식으로 종합한다.

| 구분 | Supervisor | Final Advice |
|---|---|---|
| 처리 방향 | 시나리오 → 업무 템플릿 → 실행 | 업무 템플릿 → 개별 전략 조언 → 시나리오 종합 |
| 핵심 책임 | 의도, 템플릿 선택, 분기, 정보 요구, 실행 계획 | 검증 결과 선별, 범위별 평가, 비교 가능한 지표의 해석 |
| 전문 에이전트 | 필요한 작업과 의존성 결정 | 반환된 결과 및 근거 활용 |
| LLM | 템플릿 선택 및 요청 작성 등 | 결과의 맥락적 해석 및 자연어 조언 |
| 최종 판단 | 무엇을 실행할 것인가 | 확인된 결과에서 무엇을 설명할 것인가 |

### 1.1 책임 분리

| 담당 계층 | 책임 |
|---|---|
| Product / Policy Agent | 상품·정책 조회 및 검색 조건에 따른 후보 선정 |
| Fund Agent | 금리, 만기액, 현금흐름, 부채, 목표 달성 등 금융 계산 |
| Final Advice 알고리즘 | 승인된 실행·근거 검증, 참조 정규화, 평가 범위 결정, 후보 보존, 동일 기준 수치 비교 |
| Final Advice LLM | 개별 결과의 장단점·조건·한계·활용 방향을 자연어로 작성 |
| Output Guard | 현재 원본과 초안을 재구성하여 출력 무결성 판정 |
| Renderer | 사용자 답변, 상품·정책 카드, 비교표, 대시보드 구성 |

### 1.2 주요 설계 원칙

- 기존 검색 및 계산 결과의 식별자, 출처, 값, 상태를 보존한다. 검증에 실패한 결과는 사용하지 않는다.
- LLM에게 신규 후보 생성, 임의 후보 탈락, 기존 후보 순서 변경, 재검색, 금융 재계산, 전체 전략 순위 확정 권한을 주지 않는다.
- 검색기의 반환 순서와 개인별 최적 추천 순위를 동일하게 취급하지 않는다.
- 조건 미확인과 실제 조건 미충족을 구분한다. 공시자료 기준의 자격 판정을 실제 금융기관의 승인으로 표현하지 않는다.
- 시나리오의 수치 비교는 확인된 공통 기준에 한정한다. 임의 가중치나 전역 최적화 점수를 도입하지 않는다.
- 정상적인 단일 상담과 복합 상담에 모두 기존 공개 API 및 상위 LangGraph 경계를 유지한다.

## 2. 전체 처리 구조

```mermaid
flowchart TD
    U[사용자 질문] --> S[Supervisor: Scenario Planning]
    S --> N[Node Planning: 업무 템플릿 및 실행 DAG]
    N --> E[Product / Policy / Fund 실행]
    E --> C[Collector 및 실행 결과 승인]
    subgraph FA[Final Advice Agent v0.2]
        R[Result Resolver: 현재 실행 및 근거 검증]
        I[Individual Advice: 업무별 평가와 분기 내부 통합]
        Q{실제 전략 분기가 둘 이상인가?}
        Y[Scenario Synthesis: 분기별 결과 및 비교 기준 확인]
        K[Context Builder: 참조와 조언 규칙 구성]
        L[LLM 초안 또는 서버 구조화 초안]
        B[Response Builder: 참조 치환 및 후보 보존]
        R --> I --> Q
        Q -->|예| Y --> K
        Q -->|아니오| K
        K --> L --> B
    end
    C --> R
    B --> G[Output Guard]
    G -->|통과| V[Renderer: 답변 및 대시보드]
    G -->|실패| F[상위 정책에 따른 제한적 재작성 또는 Fallback]
    F --> G
```

위 흐름은 논리적인 역할 구분이다. 실제 구현에서는 별도의 Final Advice LangGraph 노드를 여러 개 추가하지 않고 기존 `final_advice_stage` 안에서 Python 함수 및 내부 모듈을 호출한다. 단일 전략에서도 `synthesizer.evaluate()`가 계층 정보를 구성하지만, 전략 간 종합 비교는 요구되지 않는다. 일반 후보 비교는 별도로 실행될 수 있다.

### 2.1 주요 실행 순서

| 순서 | 함수 / 모듈 | 처리 내용 |
|---:|---|---|
| 1 | `agent.run_final_advice()` | 공개 실행 진입점, 예외 및 반환 상태 관리 |
| 2 | `orchestration.preparation.prepare_advice()` | 검증·개별 평가·비교·Context 생성 |
| 3 | `tools.result_resolver.resolve_state()` | 최신 실행, 승인, 출처, 수치 검증 및 참조 등록 |
| 4 | `scenario_synthesis.synthesizer.evaluate()` | 실제 계획에서 Advice stage 구성, `evaluate_stage()` 호출, 분기 식별 검증 |
| 5 | `tools.comparison.compare_if_needed()` | 후보 비교 또는 시나리오 공통 지표 비교 |
| 6 | `add_difference_refs()` / `assess_metrics()` | 차이 참조 등록 및 비교 가능한 지표별 유리한 방향 판정 |
| 7 | `make_context()` / `context_view()` | LLM에 제공할 검증 정보 및 계층별 조언 지시 구성 |
| 8 | `OpenAIAdviceModel.invoke()` 또는 구조화 초안 | `submit_advice` 계약에 따른 응답 초안 작성 |
| 9 | `tools.response_builder.build_advice()` | 초안 검증, 원본 치환, 후보 목록 및 지표 비교 요약 추가 |
| 10 | 상위 `Output Guard` / `Renderer` | 동일 초안 재구성 검증, UI 반환 |

### 2.2 단일 전략과 복수 전략

`scenario_state.scenarios`의 실제 분기 수를 기준으로 처리한다. 후보 상품의 수가 많다는 이유만으로 새 시나리오를 생성하지 않는다.

| 실제 분기 | Advice stage | 종합 방식 |
|---|---|---|
| 없음 | `advice_single` | 한 전략의 개별 업무 결과를 통합 |
| 하나 | `advice:<scenario_id>` | 해당 전략의 결과만 평가 |
| 둘 이상 | 분기별 `advice:<scenario_id>` + `advice_synthesis` | 개별 전략 평가 후 비교 가능 지표 종합 |

예를 들어 상품과 정책을 함께 추천하는 상담은 `product_policy_combination`과 같이 하나의 전략으로 처리할 수 있다. 적금 유지와 해지 후 전환은 서로 다른 전략으로 분리된 경우에만 전략 간 종합 비교를 수행한다.

## 3. 입력과 반환 계약

### 3.1 입력 State

Final Advice는 기존 State를 읽으며, 새로운 작업을 실행하거나 원본 State를 갱신하지 않는다.

| 필드 | 용도 |
|---|---|
| `messages` | 가장 최근 사용자 질문 및 보충 질의 결합 |
| `consultation_context` | 기존 clarification 모듈의 질문 결합에 사용 |
| `intent` | 목적, 연산 유형, 분석 모드, 전략 선호 |
| `execution_plan` | 현재 revision, Task ID, Agent, run ID, scenario ID, 상태, 의존성 |
| `scenario_state` | 실제 전략 ID, 표시 이름, 비교 기간 및 baseline 참조 |
| `agent_results` | 전문 에이전트별 실행 결과와 근거 |
| `review_results` | 현재 실행의 `acceptance` 승인 기록 |
| `pending_input`, `phase` | 사용자 입력 대기 여부 |
| 프로필 변경 상태 | 저장·변경 승인 대기 여부 |
| `workflow_report.template_gate` | 직접 선택 템플릿 또는 상담 연속성 힌트 |
| `workflow_report.advice_template_bindings` | 선택적 Task–템플릿 연결 정보 |
| `turn_id`, `consultation_id` | 템플릿 및 시나리오 계약의 실행 문맥 검증 |

`review_results`라는 필드명은 기존 실행 승인 계약이다. 삭제된 Reflection/Evidence Agent를 복원하거나 해당 에이전트의 별도 승인 결과를 요구하는 것은 아니다. 현재 resolver는 `acceptance.status == 'passed'` 및 현재 run의 일치를 확인한다.

### 3.2 공개 호출 인터페이스

```python
from agent.node_agents.final_advice_agent import (
    run_final_advice, prepare_advice, run_safe_fallback,
    build_final_advice_agent, build_final_advice_node,
)

# 정상 실행: model 인자를 생략하면 기존 OpenAI 환경 설정 사용
result = run_final_advice(state, config=config)

# 검증 및 비교만 실행: LLM 호출 없음
resolved, comparison, context = prepare_advice(state)
```

`run_final_advice()`의 추가 인자인 `draft_sink`, `repair_code`, `repair_details`, `general`은 기존 그래프의 초안 전달·복구·일반 설명 계약을 유지한다. `build_final_advice_node()`는 State patch 어댑터이며, 단독 호출로 Output Guard 통과를 보장하지 않는다.

### 3.3 반환 형식

```json
{
  "status": "draft_ready",
  "final_advice": {
    "advice_id": "advice_<uuid_hex>",
    "summary": "핵심 결론",
    "sections": [
      {"title": "개별 조언", "body": "검증된 원본에 근거한 설명"}
    ],
    "warnings": [],
    "validation": "pending"
  },
  "diagnostics": {
    "code": null,
    "model_calls": 1,
    "accepted_task_ids": [],
    "blocked_tasks": {},
    "omissions": [],
    "reference_count": 0,
    "comparison_status": "not_requested"
  }
}
```

위 JSON은 구조 설명용 예시이다. 실제 분석 응답에는 섹션의 `candidate_refs`, `metrics`, `fact_refs`, `source_text_refs`, `series_refs`, `goal_result_refs`, `asset_snapshot_refs`, `roadmap_refs`, `difference_refs`, `evidence_refs` 등이 필요한 경우 포함된다. 진단 정보에는 계층별 분기 상태와 synthesis 결과도 추가된다. `advice_id`는 새 UUID로 생성되며, 최종 통과 상태는 상위 Output Guard가 결정한다.

| 상태 | 의미 |
|---|---|
| `draft_ready` | 초안 생성 성공. 아직 최종 승인 전 |
| `partial` | 누락·차단·부분 상담 또는 비교 제한이 있는 초안 |
| `needs_input` | 사용자 입력 또는 프로필 변경 승인 대기 |
| `blocked` | 현재 계획/검증 결과 부족 또는 허용되지 않는 시나리오 실행 |
| `failed` | 입력·응답 계약 위반, API 실패 또는 내부 오류 |

## 4. 원본 실행 결과 검증 알고리즘

**구현 위치:** `tools/result_resolver.py`, `tools/source_text.py`

Result Resolver는 Final Advice의 신뢰 경계이다. 이후 계층은 원본 AgentOutput에서 임의로 후보를 다시 선택하거나 검증에 실패한 데이터를 복원하지 않고, resolver가 승인한 `Resolved`의 참조만 사용한다.

### 4.1 현재 계획 및 의존성 검증

1. 현재 사용자 질문을 추출한다. 입력 대기 또는 프로필 변경 승인 대기 상태이면 `AdviceBlocked`를 발생시킨다.
2. 시나리오 ID와 이름, 계획 revision, Task ID, Agent 종류, 의존성 및 소속 시나리오를 확인한다. 중복 ID와 타 분기 의존성을 거부한다.
3. 의존성이 남아 있지 않은 작업부터 위상 순서로 검사한다. 순환 의존성은 계약 오류로 처리한다.
4. 작업 상태가 `completed`인지, 반환의 `task_id`, `run_id`, `plan_revision`, `scenario_id`가 현재 작업과 일치하는지 확인한다.
5. 현재 run에 해당하는 `acceptance.status == 'passed'`와 모든 선행 작업의 승인 여부를 확인한다.
6. 통과한 결과는 `accepted`, 실패한 결과는 `blocked`에 기록한다. 실행 중인 작업이 남아 있으면 최종 조언을 차단한다.
7. 후보별 계산의 공시 조건 부족으로만 발생한 말단 작업 `needs_input`은 엄격한 요건을 충족하고 성공한 형제 계산이 있을 때 `excluded`로 구분한다. 이는 사용자 추가 정보가 필요한 일반 실패와 다르다.

의사코드:

```text
for task in topological_order(current_plan):
    if task is not completed:
        blocked[task.id] = TASK_NOT_COMPLETED
    elif output identity does not match current plan:
        blocked[task.id] = STALE_OR_INVALID_RESULT
    elif acceptance is not passed for current run:
        blocked[task.id] = REVIEW_NOT_PASSED
    elif any dependency is not accepted:
        blocked[task.id] = UNVERIFIED_DEPENDENCY
    else:
        accepted[task.id] = current_output
```

위상 처리에서 현재 v0.2는 남은 Task 목록을 반복 스캔한다. Task 수가 최대 12개로 제한되어 있으므로 추가 그래프 의존성을 도입하지 않는다.

### 4.2 상품·정책 후보 승인

`_resolve_search()`는 원본 반환 순서로 후보를 검사한다. 다음 조건을 모두 충족해야 후보 참조 `C`가 생성된다.

| 검사 항목 | 승인 조건 |
|---|---|
| 후보 식별자 | 비어 있지 않고 해당 검색 반환 안에서 유일 |
| 이름 | 안전한 원본 문자열, 400자 이하, 줄바꿈·탭 없음 |
| 근거 | 후보의 비어 있지 않은 `evidence_refs`가 작업의 승인 근거에 포함 |
| 자격 | `eligible` 또는 `needs_check` |
| 판매·모집 | `active` 또는 `unknown` |

`ineligible`, 만료·모집 예정 등 위 조건을 충족하지 않는 후보는 추천용 참조에서 제외한다. 자격 미확인(`needs_check`)이나 판매 상태 미확인(`unknown`)은 통과할 수 있으나 확정 가입 가능 상품으로 해석하지 않는다.

상품 금리 및 기간은 선택된 옵션과 원본 근거가 일치하는 경우에만 구조화된 `M` 참조로 등록한다. 정책 혜택의 수치, 신청 기간, 지원 조건 등도 해당 엔티티와 필드의 근거를 확인한다. 정책의 신청 URL은 안전한 공개 URL 형식 및 필드 근거를 확인한다.

조회용 `facts`는 `verified` 또는 `user_reported`로 분리한다. 검증된 사실은 근거가 일치해야 하며 사용자 진술은 공식 검증 사실로 승격되지 않는다. 공시 금리 옵션은 상품 ID·공시월·옵션 ID·필드별 evidence 계약을 검사하여 개별 `F` 참조로 등록한다.

### 4.3 Fund 계산 결과 승인

`_resolve_fund()`는 `fund.v3` 계약을 사용하는 결과만 해석한다.

- 완료된 계산 alias와 원본 `calculation_evidence`가 유일하고 일치해야 한다.
- 지표의 현재 실행 ID, 계산 alias, evidence, 단위, 값 유형, 기준일을 검사한다.
- 모델이나 별도 지표가 주장하는 수치가 원본 계산 `data`의 해당 필드와 일치하는지 검증한다. 유한하고 허용 범위 안의 숫자만 사용한다.
- 원본의 `feasible`, `amount_basis`가 제공된 경우 지표와 동일해야 한다.
- 시계열·목표 결과·자산 스냅샷·로드맵은 원본 descriptor 및 schedule과 연결한다. 새 금융 수치를 계산하지 않는다.
- 후보 참조와 provenance를 현재 승인된 후보·사실·Task에 다시 연결한다. 잘못된 alias를 참조하는 파생 계산도 의존성을 따라 제거한다.

정량 비교에 필요한 기간, 원금, 월 납입액, 납입 시점, 목표 및 초기 자산, 세율과 이자 방식 등의 허용된 입력 필드는 원본 계산 근거에서 별도로 보존한다.

### 4.4 참조 토큰

승인된 원본은 상담 요청 내부에서 `C0001` 등의 순차 토큰으로 등록한다. 토큰은 데이터베이스의 영구 ID가 아니라 해당 실행 결과의 내부 참조이다.

| 종류 | 의미 | LLM 자연어 사용 |
|---|---|---|
| `C` | 상품·정책 후보 식별 | 제목 및 본문 |
| `M` | 구조화된 원본 수치·단위 | 본문 |
| `F` | 조사 사실·사용자 진술·공시 옵션 | 본문 |
| `T` | 근거가 있는 원문 조건·정책 설명 | 본문 |
| `D` | 동일 기준 시나리오 차이 | 본문 |
| `S` | 시계열 descriptor | `refs`만 |
| `G` | 목표 결과 descriptor | `refs`만 |
| `A` | 자산 스냅샷 descriptor | `refs`만 |
| `R` | 로드맵 descriptor | `refs`만 |

`Resolved.items`는 `kind`, `payload`, `context`, `internal`로 분리된다. `payload`는 화면 및 검증 참조, `context`는 모델에 전달할 정보, `internal`은 원본 계산·후보와 provenance 등 서버 내부 처리를 위한 정보이다. 모델에 전체 State나 전체 schedule을 그대로 전달하지 않는다.

## 5. 1차 계층 — Individual Advice

**구현 위치:** `individual_advice/registry.py`, `evaluator.py`, `candidate_authority.py`

### 5.1 템플릿 기반 조언 전략

Supervisor v0.6의 실제 업무 템플릿 ID 47개를 13개의 재사용 가능한 `AdviceStrategy`로 연결한다. 각 전략은 `id` 및 `guidance`를 포함한다. **47개의 독립 평가 알고리즘이나 상품별 수치 점수를 구현한 것은 아니다.** 공통 검증 알고리즘이 처리한 결과를 각 업무의 조언 목적과 참조 범위에 연결한다.

| 전략 | 업무 템플릿 ID | 조언 목적 |
|---|---|---|
| `explanation` | `general`, `context_correction` | 질문에 직접 답변, 일반 개념과 사실 구분 |
| `lookup` | `product_facts_lookup`, `policy_facts_lookup`, `product_lookup`, `policy_lookup`, `product_search`, `institution_products`, `policy_search`, `info_compare` | 공개 정보, 조회 조건 설명 |
| `public_rate` | `public_rate`, `fixed_rate_comparison` | 공시 기준 유지, 서로 다른 옵션 혼동 방지 |
| `product` | `saving_recommendation`, `deposit_allocation`, `product_eligibility`, `product_based_calculation` | 후보 조건·기간·적용 가능성 해석 |
| `policy` | `policy_eligibility`, `policy_portfolio`, `policy_benefit_projection` | 지원 자격·신청·모집·중복수혜 조건 구분 |
| `loan` | `loan_eligibility` | 대출 가능성·비용·상환 부담 구분 |
| `combination` | `product_policy_combination`, `maintain_and_add` | 서로 다른 결과의 상호보완적 해석 |
| `calculation` | `simple_calculation`, `savings_principal`, `deposit_allocation_calculation`, `loan_payment_calculation`, `cashflow_calculation`, `net_worth_calculation`, `debt_burden_calculation`, `housing_gap_calculation`, `goal_gap_calculation` | Fund의 수치·단위·입력 조건·가정 설명 |
| `goal` | `financial_goal`, `multi_goal_planning`, `goal_debt_allocation`, `goal_funding_comparison`, `savings_capacity_planning` | 목표액·기간·예산·부족액 해석 |
| `contract` | `contract_switch`, `deposit_switch`, `policy_switch`, `contract_maturity`, `liquidity_crisis`, `budget_reallocation` | 유지·변경·해지·유동성의 조건 설명 |
| `liability` | `loan_repayment`, `loan_refinance`, `debt_vs_savings` | 잔여부채·상환 비용·이자·현금흐름 구분 |
| `control` | `profile_update` | 승인·저장 상태를 확인된 범위에서 설명 |
| `neutral` | `custom` 및 미확정 ID | 실제 검증된 작업 결과만 독립적으로 설명 |

Registry는 상담 질문을 다시 분류하지 않는다. 새로운 업무 유형을 추측하지 않고 Supervisor가 선택한 ID만 해석한다. 일반 설명·프로필 처리의 실제 라우팅은 상위 그래프가 담당한다.

### 5.2 Task–템플릿 연결 알고리즘

`template_selection()` 및 `verified_bindings()`는 다음 우선순위로 연결 정보를 처리한다.

| 우선순위 | 조건 | 처리 |
|---:|---|---|
| 1 | `workflow_report.advice_template_bindings` 존재 및 유효 | 명시적인 템플릿 인스턴스와 Task 집합을 사용 (`explicit`) |
| 2 | 명시 정보가 존재하지만 잘못되거나 오래됨 | 작업별 중립 평가 (`unbound_invalid_explicit`), 다른 템플릿으로 추측하지 않음 |
| 3 | 명시 정보 없음, 단일 직접 선택 및 연속성 힌트 최대 하나 | stage 전체에 직접 템플릿 적용 (`direct_stage`) |
| 4 | guided 선택, 복수 힌트 또는 매핑 없음 | 작업별 중립 평가 (`unbound`); 힌트는 조언 목적 정보로만 제공 |

명시적 매핑은 다음 선택적 계약을 사용한다.

```json
{
  "advice_template_bindings": {
    "plan_revision": 1,
    "turn_id": "turn_current",
    "consultation_id": "consultation_current",
    "bindings": [
      {
        "scenario_id": null,
        "template_id": "saving_recommendation",
        "template_instance_id": "saving_1",
        "task_ids": ["product_search", "fund_calculation"]
      },
      {
        "scenario_id": null,
        "template_id": "policy_eligibility",
        "template_instance_id": "policy_1",
        "task_ids": ["policy_search"]
      }
    ]
  }
}
```

위 예시는 `workflow_report` 내부 필드이다. 실제 Task ID, scenario ID, revision, turn, consultation 값을 사용해야 한다. `template_id`는 업무 종류이고 `template_instance_id`는 한 계획 내 해당 업무의 실행 묶음 식별자이다.

유효성 조건: 현재 revision 및 turn 일치, 현재 consultation ID가 있는 경우 일치, Registry 등록 ID, 유일한 instance ID, 존재하는 Task, 소속 scenario 일치, 중복 Task 배정 금지, 분기별 Task 범위 및 필요한 전체 Task 포함. 공유 공개 사실 Task는 명시적인 의존성을 통해 연결할 수 있다.

### 5.3 평가 참조 범위

`evaluate_stage()`는 stage의 자체 Task와 허용된 공유 Task를 이용하여 참조 집합을 구성한다. 개별 템플릿은 직접 바인딩된 Task뿐 아니라 그 Task가 선언한 선행 작업의 전이적 의존성까지 사용할 수 있다.

```text
stage_scope = own_tasks ∪ allowed_shared_tasks
for each verified_template_binding:
    closure = bound_tasks ∪ transitive_dependencies(bound_tasks)
    template_scope = closure ∩ stage_scope
    template_refs = resolved_items from template_scope
    evaluate_coverage(template_scope, template_refs)
```

따라서 Product 검색 이후 Fund 계산을 수행하는 업무는 해당 상품의 검색 근거와 연결된 계산 결과를 함께 해석할 수 있다. 다른 분기의 작업을 자신의 결과로 참조하도록 평가 범위를 확장하지 않는다. 단, 모델 호출에는 모든 승인 참조가 함께 전달되므로 이 경계가 자연어 생성 단계에서까지 완전히 강제되는 것은 아니다(13장 참조).

### 5.4 개별 평가 상태

`_coverage()`는 승인 run, 차단 Task, 누락 참조, 제외된 후보 계산, 검색 결과 및 참조 개수를 평가한다.

| 결과 | 판정 |
|---|---|
| `completed` | 승인 작업 및 사용 가능한 참조/검색 결과가 있고 부족 상태가 없음. 일반 설명의 빈 범위는 예외적으로 완료 |
| `partial` | 일부 미승인 작업, 차단, 누락 또는 `found`가 아닌 검색 결과 존재 |
| `blocked` | 승인 결과가 없거나 참조·검색 결과 모두 사용 불가 |

검색 `no_match`는 데이터가 전혀 없다는 사실을 확정하지 않는다. 해당 검색 범위에서 후보를 확보하지 못했다는 정보는 조언에 사용할 수 있다.

### 5.5 평가 출력

개별 stage는 `stage_id`, `scenario_id`, `task_ids`, `shared_task_ids`, `status`, `accepted_runs`, `blocked`, `omissions`, `excluded_task_ids`, `unaccepted_task_ids`, `missing_task_ids`, `reference_counts`, `evaluations`, `candidate_groups`, `refs` 등을 포함한다.

`evaluations`의 예시:

```json
{
  "template_id": "saving_recommendation",
  "template_instance_id": "saving_1",
  "task_ids": ["fund_calculation"],
  "binding": "explicit",
  "strategy": "product",
  "guidance": "확인된 상품의 조건과 계산 결과를 설명한다.",
  "dependency_task_ids": ["product_search"],
  "refs": ["C0001", "M0001", "M0002"],
  "status": "completed",
  "missing_task_ids": [],
  "reference_counts": {"C": 1, "M": 2}
}
```

이는 설명용 예시이며 실제 `guidance`는 Registry 문자열을 사용한다. 1차 계층은 구조화된 판단 재료를 생성한다. 템플릿마다 개별 LLM을 호출하여 완성 문장을 작성하는 구조가 아니다.

## 6. 2차 계층 — Scenario Synthesis

**구현 위치:** `scenario_synthesis/synthesizer.py`, `metrics.py`, `tools/comparison.py`

### 6.1 Supervisor v0.6의 native 계약 활용

Supervisor v0.6.3의 조합 구조는 필수·조건부 업무와 분기별 선정 공개 정보 업무를 기존 DAG에 결합한다. 선정 업무는 별도 task ID와 scenario_id로 분리되며 핵심 금융 계산의 선행 결과로 사용하지 않는다. Final Advice는 기존 승인 결과와 실제 분기 범위만 사용하고 추가 정보의 미확인 수치를 전략 비교에 합산하지 않는다. 명시적 하위 템플릿–Task binding이 없는 경우 기존의 보수적 task 단위 평가를 유지한다. 별도 LLM 호출 또는 State 계약 변경은 이번 패치에 포함하지 않는다.

`describe_advice_flow()`는 실제 실행 계획의 Task를 시나리오별 Advice stage로 분리하고, 두 개 이상 분기일 때 종합 stage를 구성한다. Final Advice는 이 레이아웃에 따라 `evaluate_stage()`를 수행한다.

공유 Task는 Product/Policy의 명시적인 공개 사실 조회(`search_spec.mode == 'facts'`, 대상 명시, semantic query 없음 등)로 제한한다. 개인의 보유·부채·가입 대상 참조를 공유 공개 사실로 취급하지 않는다. 실제 의존성의 전이적 closure에서 공통 Task를 선택하며, native 계약은 각 공유 Task가 적어도 두 분기에 필요해야 한다고 규정한다.

두 개 이상 분기이고 `consultation_id`, `turn_id`가 있는 경우 `prepare_synthesis()`로 다음을 검증한다.

- `stage_id`, `scenario_id`, plan revision 및 현재 상담·turn 식별자 일치
- 중복 및 알 수 없는 분기 반환 여부
- 개별 평가에 사용된 `source_runs`와 승인된 run 매핑의 일치
- 사용 가능한 조언 payload 및 분기 완료 상태
- 누락 또는 미승인 작업에 따른 전체 coverage

v0.2는 `describe_advice_flow()`와 `prepare_synthesis()`를 직접 사용한다. Supervisor의 `build_advice_handoff()`를 다시 실행해 원본 결과를 중복 검증하지 않고, 자체 resolver 결과로 handoff에 필요한 branch 자료를 구성한다.

### 6.2 시나리오 계약 상태

| `native_contract` | 의미 및 처리 |
|---|---|
| `not_required` | 전략 간 비교가 필요하지 않음 |
| `validated` | native 분기 식별 및 coverage 검사 수행 |
| `legacy_unavailable` | v0.6 native 모듈 없음. 기존 계획과 의존성으로 호환 |
| `identity_unavailable` | 현재 상담/turn 식별자가 부족. 기존 resolver의 run/revision 검증만 사용 |
| `layout_rejected` | 잘못된 분기 레이아웃. `INVALID_ADVICE_SCENARIO_LAYOUT`로 초안 차단 |
| `identity_or_coverage_rejected` | native 종합 계약 실패. 시나리오 비교행을 제거하고 `not_comparable`로 보류 |

`coverage`가 `all_branch_outputs_present`인 경우라도 수치의 비교 가능성이 보장되는 것은 아니다. 별도 비교 알고리즘을 통과해야 한다. `ranking_authorized`는 현재 항상 `False`로 유지되며 전체 전략 순위를 허용하지 않는다.

`goal_debt_allocation`, `goal_funding_comparison`과 같이 Supervisor Registry가 `draft_only`로 지정한 전략은 인식된 템플릿 ID로 실제 분기 실행이 들어오면 `SCENARIO_EXECUTION_NOT_VERIFIED`로 차단한다. 현재 선택적 연결 정보에 의존하는 검사이므로 미확정 매핑 자체가 모든 guidance-only 계획을 식별할 수 있다는 의미는 아니다.

### 6.3 정량 비교 알고리즘

`compare_if_needed()`의 우선순위는 조회 전용 템플릿이면 생략, 복수 시나리오이면 시나리오 비교, 명시적인 비교 의도이면 후보 비교, 그 외 일반 신규/연속/수정 상담에서는 같은 분류의 후보가 둘 이상일 때 후보 비교이다.

시나리오 비교는 `M` 참조를 `(Fund tool, metric name, scenario_id)`로 묶는다. 모든 시나리오에서 해당 지표가 정확히 하나씩 존재해야 한다. 여러 후보 계산을 임의 선택하여 한 전략의 대표 결과로 만들지 않는다.

비교 허용 조건:

1. 허용된 Fund 도구 및 지표 조합이어야 한다.
2. 지표명·단위·값 유형·금액 기준·기준일이 동일해야 한다. 전략 비교에서 값 유형은 `assumed`이어야 한다.
3. 모든 전략의 양의 정수 비교 기간이 동일하며 실제 Fund 입력 기간과도 일치해야 한다.
4. 원금·시작 자산·납입액·목표액 등 도구별 필수 비교 입력이 존재하고 동일해야 한다.
5. 명시적으로 실행 불가능(`feasible == False`)한 지표는 비교하지 않는다. 자산 예측 도구는 `feasible == True`와 명시적인 세전/세후 기준까지 요구한다. `solve_savings_goal`도 명시적인 금액 기준을 요구한다.
6. 예금·적금 만기 계산에서 이자 방식, 복리 여부, 복리 주기, 세율이 어느 분기에 제공되면 모든 분기에 같은 값이 있어야 한다. 모든 분기에 해당 선택 필드가 없는 기존 결과는 기존 비교 동작을 유지한다.
7. 차단 작업 또는 누락된 참조가 있으면 시나리오 비교를 보류한다.

#### 도구별 비교 입력 및 허용 지표

| Fund 도구 | 기간 필드 | 동일해야 하는 입력 | 비교 지표 |
|---|---|---|---|
| `project_future_assets` | `horizon_months` | `total_assets_krw`, `available_assets_krw`, `total_debt_krw` | 예상 순자산·총자산·부채·현금, 상품·대출 이자, 현금 지원 및 지출 절감 |
| `calculate_deposit_maturity` | `term_months` | `principal_krw` | 세전/세후 만기액 및 이자 |
| `calculate_savings_maturity` | `term_months` | `monthly_contribution_krw`, `contribution_timing` | 세전/세후 만기액 및 이자 |
| `calculate_strategy_assets` | `horizon_months` | `principal_krw` | 예상 총자산, 상품 이자 |
| `calculate_goal_amount` | `months` | `target_amount_krw`, `initial_goal_assets_krw` | 목표 예상액·부족액·달성률·필요 월 납입액 |
| `solve_savings_goal` | `term_months` | `target_amount_krw`, `initial_goal_assets_krw` | 목표 예상액·부족액·달성률·필요 월 납입액 |

실제 허용 목록은 `tools/comparison.py`의 `_RULES`가 기준이다. 새로운 Fund 도구의 출력은 자동으로 비교 대상에 편입하지 않는다.

#### 차이 산정

비교가 허용된 지표의 차이는 첫 번째 시나리오를 기준으로 계산한다.

```text
Delta(i, metric) = metric_value(i) - metric_value(first_scenario)
```

숫자는 `Decimal`로 변환하여 차이를 구한다. 백분율의 차이는 `%`가 아닌 `percentage_point`로 표시한다. 차이에 사용된 두 원본 지표를 보존하고 `D` 토큰으로 등록한다. 이는 검증된 Fund 결과의 단순 차분이지, 금리·만기·세금 등의 새로운 금융 시뮬레이션이 아니다.

### 6.4 지표별 우열과 동률

`metrics.assess_metrics()`는 비교 가능한 행에서 지표별 방향을 명시적으로 적용한다. 원본 `M` 참조가 각 셀과 유일하게 일치하는 경우에만 평가한다.

| 방향 | 지표 |
|---|---|
| 클수록 높은 지표 (`MAXIMIZE`) | 예상 순자산·총자산·가용 현금, 만기액·이자, 목표 예상액·달성률, 현금 지원·지출 절감 |
| 작을수록 낮은 지표 (`MINIMIZE`) | 예상 잔여부채, 대출 이자, 목표 부족액, 필요 월 납입액 |

```text
if comparison.status == comparable_metrics and coverage != partial:
    for each comparable_metric:
        best = max(values) if direction == higher else min(values)
        leaders = all scenario_ids whose value == best
        tied = len(leaders) > 1
        emit metric_assessment(scope = metric_only)
```

정확히 같은 값은 동률이다. 하나의 수치가 우세하다고 하여 전체 전략의 승자라고 판정하지 않는다. 예를 들어 총자산이 높더라도 부채가 크거나 유동성이 나쁠 수 있다. `append_metric_summary()`가 LLM의 누락과 무관하게 해당 지표 요약과 원본 참조를 답변에 추가한다.

분기 coverage가 부분 성공이면 `metric_assessments`를 비운다. 기존 비교기의 기준을 통과한 일부 행 자체가 남을 수 있으나, 전체 전략 우열은 확정하지 않는다. 비교 행 자체를 모두 제거하는 경우는 native 종합 식별 계약이 거부되었거나 비교기의 차단/누락 요건에 해당할 때이다.

## 7. 후보 비교·보존 알고리즘

### 7.1 후보 비교

`_candidate_comparison()`은 후보를 `(scenario_id, agent, category)`로 묶고, 두 개 이상인 그룹을 비교 대상으로 만든다. 정책과 상품을 하나의 점수로 비교하지 않으며, 서로 다른 시나리오의 후보를 혼합하지 않는다.

금리 비교에는 공시 기준일, 단위, 금리 기준, 기간, 금리 유형, 적립 유형, 상환 유형 등으로 만든 signature를 이용한다. 모든 후보에 비교 지표가 유일하게 있고 signature가 동일하며 상품 유형에 맞는 필수 정보가 있을 때만 `same_rate_basis`를 부여한다. 그렇지 않으면 `side_by_side_only`로 나란히 표시한다. 상품 기간은 정보로 표시하되 금리 순위의 공통 기준으로 판정하지 않는다.

공시 기본/최고금리와 실제 개인 적용금리를 구분한다. 단순 공시 금리의 순서가 개인별 기대수익의 순위는 아니다. 정책 지원액 비교가 요청된 별도 경로에서는 동일한 지급 기준으로 서버가 비교하도록 기존 Renderer 계약을 유지한다.

### 7.2 후보 권한 분리

**원칙:** 검증된 후보의 목록과 검색 반환 순서는 서버가 관리하며 LLM은 이를 설명한다.

| 처리 | 책임 |
|---|---|
| 검색 단계의 조건 적용 및 순서 선정 | 검색 에이전트 |
| 현재 실행·근거·자격·판매 상태 검사와 후보 제외 | Result Resolver |
| 승인된 추천/혼합 검색 후보의 목록 및 원래 순서 유지 | Candidate Authority |
| 동일 기준의 지표별 비교 | Comparison / Metrics |
| 사용자 상황에 맞는 장단점 및 조건부 활용 설명 | LLM |
| 별도의 개인 최적화 점수·전체 순위 결정 | v0.2 미구현, LLM 위임 금지 |

`candidate_rows()`는 승인된 Task 중 `data.mode`가 `recommendations` 또는 `mixed`인 검색 결과의 `C` 참조를 Task별로 묶는다. 각 그룹의 후보 순서는 resolver가 유지한 검색 반환 순서이다. 자격이 `eligible`이고 판매 상태가 `active`일 때 `catalog_eligible_active`, 그 외에는 `conditional`로 표시한다. `facts` 전용 작업과 조회 전용 템플릿은 강제로 추천 목록으로 승격하지 않는다.

### 7.3 LLM 후보 누락 및 재정렬 대응

`build_advice()`는 모델 초안의 각 섹션에서 실제 제목과 본문에 나타난 `C` 토큰을 추적한다. 단순히 `refs` 메타데이터에만 선언된 후보는 본문 표시로 인정하지 않는다.

```text
for each authorized_search_group:
    original = verified_candidate_keys_in_native_order
    observed = unique_visible_candidate_tokens_in_draft_order
    if observed != original:
        append authoritative_candidate_list(original)
```

원래 후보가 `[A, B, C]`인데 LLM이 `[A, C]`만 설명하거나 `[C, B, A]`로 작성하면, 서버가 `[A, B, C]` 순서의 검증 후보 목록을 별도 섹션으로 추가한다. 후보가 이미 올바른 순서로 실제 노출되면 중복 목록을 만들지 않는다. 목록이 길어질 경우 32개 단위로 나누어 표시한다.

중요하게, 이 처리의 보장 범위는 **서버가 추가하는 기준 후보 목록과 참조의 보존**이다. LLM이 이미 작성한 모든 본문 문장을 재정렬하거나 삭제하는 것은 아니다. 기존 Renderer의 카드 선택 및 노출 정책도 그대로 유지되므로 최종 프런트 카드 정렬은 별도 통합 검증이 필요하다.

### 7.4 임의 제외·순위 주장 방지

`validate_authority_claims()`는 명시적인 후보 제외, 무조건/유일/최우선 추천, 새 최종 순위, 전체 최적 전략 확정 등 일부 명백한 금지 표현을 정규식으로 탐지한다. 해당하는 경우 `INVALID_DRAFT_TEXT`와 `unauthorized_candidate_or_strategy_decision` 진단을 반환한다.

조건부 조언과 근거가 있는 비교는 허용한다. 정규식은 표현 변형이나 문맥에 숨은 순위 왜곡을 모두 탐지하는 의미 검증기가 아니므로 시스템 프롬프트와 서버의 기준 목록을 함께 사용한다.

## 8. LLM 조언 생성과 응답 검증

### 8.1 Context 구성

`prepare_advice()`는 기본 `make_context()`에 `advice_hierarchy`를 추가한다. 실제 분기와 템플릿별 참조 범위, 상태, 후보 그룹, 비교 결과 및 지표별 방향을 제공한다. 기존 `objective_coverage`, `condition_assessments`도 포함한다.

| Context 필드 | 역할 |
|---|---|
| `question`, `intent`, `mode` | 상담 질문 및 유형 |
| `references` | 검증된 토큰과 허용된 정보 |
| `scenarios`, `comparison` | 실제 전략 목록 및 서버 비교 결과 |
| `search_outcomes`, `blocked_tasks`, `omissions`, `warnings` | 검색 및 검증 한계 |
| `advice_hierarchy.branches` | 분기별 템플릿·참조·후보·상태 |
| `advice_hierarchy.synthesis` | 종합 coverage, native 계약, 지표 평가 |
| `objective_coverage`, `condition_assessments` | 기존 목적·공시 조건 판정 |
| `repair_feedback` | 상위 복구 경로에서 반환된 오류에 대한 수정 지시 |

공시의 `not_listed`는 별도 조건 미기재를 의미하며 자동으로 추가 질문을 요구하지 않는다. `no_restriction` 등 명시적으로 없는 조건과 실제 존재하지만 미확인된 조건은 구분한다. 전체 프로필과 임의 원본 메타데이터 및 계산 schedule을 모델 Context에 통째로 포함하지 않는다. 다만 질문·검증 사실·금융 수치는 상담 정보이므로 여전히 민감할 수 있다.

### 8.2 호출 방법

`llm/openai_api.py`는 OpenAI Responses API를 사용하며 `llm/prompts.py`에 `llm/hierarchy_guidance.py`의 계층 및 권한 지시를 결합한다.

- 기본 호출은 `submit_advice` 함수 한 번을 요구하는 strict schema 방식이다.
- `parallel_tool_calls=False`, `max_output_tokens=8000`, `store=False` 설정을 사용한다.
- 개별 평가 및 분기 종합은 Python에서 처리하고, 최종 개별·종합 자연어 조언을 한 번의 호출로 구성한다.
- 환경 변수 및 실행 예산은 기존 설정을 이용한다. `FINAL_ADVICE_OPENAI_MODEL`이 없으면 `OPENAI_MODEL`을 사용하며, `FINAL_ADVICE_TIMEOUT_SECONDS`의 기본값은 35초, 허용 범위는 1~300초이다.
- 기존 `model_open()`과 `apply_reasoning()`을 사용하여 상위 실행 정책을 따르고, 관측 모듈이 있으면 `final_advice.compose` generation 및 usage 기록을 수행한다.

### 8.3 LLM 초안 계약

```json
{
  "summary": "확인된 결과와 상담 목적에 대한 정성적 결론입니다.",
  "sections": [
    {
      "title": "상품별 검토",
      "body": "[[C0001]]의 조건과 [[M0001]]을 확인할 수 있습니다.",
      "refs": ["C0001", "M0001"]
    }
  ],
  "warnings": ["실제 적용 조건을 확인해야 합니다."]
}
```

예시 토큰은 실제 Context에 있는 경우에만 유효하다. `summary`와 `warnings`에는 직접적인 숫자, 링크, 토큰을 넣지 않는다. 제목에는 `C`, 본문에는 `C/M/F/T/D` 토큰을 사용하고, 실제 사용한 모든 토큰을 해당 섹션 `refs`에 선언한다. `S/G/A/R`은 화면 데이터 참조로만 등록한다.

### 8.4 Response Builder 알고리즘

1. 초안의 최상위 키, 섹션·주의사항 개수, 섹션 키와 참조 목록을 검사한다.
2. 미허용 순위·후보 제외 표현 및 정책 지원액의 미검증 우열 표현을 검사한다.
3. 각 섹션의 토큰이 실제 resolver 참조에 존재하며 해당 섹션 `refs`에 선언되었는지 검사한다. 번호 목록을 글머리표로 정규화하고, 정확하게 일치하는 일부 원문 표현은 허용된 경우 참조 토큰으로 변환한다.
4. 직접 작성한 수치·링크·위험한 마크업·잘못된 토큰·근거 없는 프로필 저장 주장 등을 거부한다.
5. `_resolve_token()`으로 검증된 원본 후보명·수치·단위·조건·공시 옵션 및 차이를 치환한다. `_section_refs()`로 출처와 화면 참조를 수집한다.
6. 일부 차단·누락 정보와 원본 주의사항을 추가하고, `append_candidate_sections()` 및 `append_metric_summary()`를 호출한다.
7. 기존 비교표 및 경고를 추가하고 `validation='pending'` 초안을 반환한다.

서버가 원본의 실제 값을 치환하므로 모델에게 금융 숫자를 재작성하게 하지 않는다. 모델 초안에 전체 검증 참조가 하나도 선언되지 않았는데 원본 참조가 존재하면 `DRAFT_IGNORED_VERIFIED_REFERENCES`로 거부한다. 모든 후보가 완전히 설명되었는지는 7장의 목록 보존 절차로 보완한다.

### 8.5 Output Guard와 Renderer

기존 상위 Output Guard는 현재 State로 `resolve_for_advice()`를 다시 수행하고 동일한 초안에서 `build_advice()`를 재실행한다. 새 `advice_id`는 비교에서 제외하고 나머지 구조를 비교하는 방식이므로 후보 보존·차이 참조·지표 요약은 같은 입력에 대해 결정적으로 생성되어야 한다.

Guard 통과 후 Renderer가 최종 텍스트와 카드·비교표·대시보드를 만든다. v0.2는 상위 Guard/Renderer 자체를 교체하지 않는다. 이 방식은 원본 참조 및 구조의 무결성을 확인하는 것이며 자유 자연어 전체의 금융적 의미를 완전하게 검증하는 방식은 아니다.

## 9. 예외 처리 및 실행 효율

### 9.1 주요 실패 유형

| 상황 | 처리 |
|---|---|
| 사용자 입력/프로필 승인 대기 | `needs_input`, 모델 호출 없음 |
| 현재 계획 없음 또는 승인 결과 없음 | `blocked`, 모델 호출 없음 |
| 과거 실행 결과 / 실패한 선행 작업 | 해당 작업 차단, 확인된 부분만 평가 가능 |
| 원본 수치·근거 불일치 | 해당 참조 제외 및 omission 기록 |
| 잘못된 명시적 템플릿 바인딩 | 중립 작업 평가로 전환 |
| 잘못된 native 시나리오 레이아웃 | `INVALID_ADVICE_SCENARIO_LAYOUT`로 차단 |
| 인식된 guidance-only 시나리오 | `SCENARIO_EXECUTION_NOT_VERIFIED`로 차단 |
| 분기 식별 계약 거부 | 시나리오 비교행 및 우열 판정 보류 |
| 비교 기준 또는 유일성 불일치 | `not_comparable` 또는 비교 제한 표시 |
| Context 제한 초과 | `CONTEXT_LIMIT_EXCEEDED`, 임의 잘라내기 없음 |
| 응답 토큰·형식·권한 위반 | 계약 오류와 제한된 필드별 진단 반환 |
| API 오류 | `OPENAI_HTTP_*`, `OPENAI_TRANSPORT_ERROR` 등 반환 |
| 예상하지 못한 내부 오류 | 오류 클래스 기반 코드 반환, 원문 예외·키 노출 억제 |

### 9.2 구조화 응답 및 Fallback

| 실행 경로 | 조건 및 특성 | Final Advice 모델 호출 |
|---|---|---:|
| 일반 초안 작성 | 개별 평가 및 시나리오 종합을 Context에 포함 | 1회 |
| 직접 `product_lookup`, `policy_lookup` | `fallback_draft(..., lookup=True)`로 안전한 구조화 조회 응답이 가능한 경우 | 0회 |
| 공시 금리 `run_public_rate_advice()` | 상위 그래프에서 해당 경로를 선택하고 단일 Product Task, 지원 질의, 검증된 공시 참조 등이 충족되는 경우 | 0회 |
| 안전 Fallback | 상위 실행 정책이 정상 작성/검증 실패 이후 호출하고 승인 결과가 있는 경우 | 0회 |
| 제한적 재작성 | 상위 그래프가 허용하는 오류 및 남은 예산에 따라 수행 | 호출당 1회 |

Fallback도 동일한 `build_advice()` 및 상위 Output Guard 경계를 사용한다. 기존 초안 또는 승인되지 않은 값을 임의 통과시키지 않는다. 후보별 원본 조건과 수치, Task별 검증 정보, 화면 descriptor를 제한된 범위에서 정리한다. 표시할 안전한 데이터가 없으면 차단한다.

Final Advice는 자체적으로 검색이나 재계산을 재시도하지 않는다. 상위 그래프의 기존 제한적 재작성·Fallback 정책에 따라 전체 LLM 호출 수가 증가할 수 있으므로, 한 번의 호출은 정상적인 Final Advice 호출당 기준이지 전체 상담의 절대 호출 상한이 아니다.

### 9.3 자원 제한

| 항목 | v0.2 제한 |
|---|---:|
| 실행 계획 Task 수 | 최대 12 |
| 실제 시나리오 수 | 최대 3 |
| resolver 참조 수 | 최대 1,000 |
| 사용자 질문 길이 | 최대 16,000자 (추출된 질문 기준) |
| LLM Context | UTF-8 JSON 최대 180,000 bytes |
| LLM 초안 섹션 | 1~12개 |
| 섹션 참조 목록 | 최대 80개 |
| 초안 주의사항 | 최대 12개 |
| 요약 / 제목 / 본문 / 개별 주의사항 | 각각 1,200 / 160 / 6,000 / 500자 |
| 서버 치환 후 제목 / 본문 | 최대 600 / 24,000자 (일반 초안 섹션) |
| 후보 복원 목록 | 그룹 내 32개 단위 분할 |

후보·지표·비교용 서버 섹션이 추가되므로 최종 출력의 섹션 수가 모델 초안 제한인 12개를 넘을 수 있다. 자원 제한은 현재 코드의 계약값이며, 처리량을 측정한 벤치마크 결과는 아니다. 일반 경로의 모델 호출 감소 및 계산 재사용을 목표로 설계했으며 실제 응답 시간은 DB/LLM/상위 그래프와 함께 측정해야 한다.

## 10. 상담 흐름 예시

다음 예시는 구현 구조를 설명하기 위한 가상 실행이며 실제 상품·정책 검색 결과가 아니다.

### 10.1 단순 상품 정보 조회

**질문:** 특정 은행의 자유적금 상품을 알려 주세요.

```text
Supervisor: product_lookup
  → Product Agent: 공개 사실 조회
  → Resolver: 확인된 상품 정보 및 공시 옵션 F 참조 생성
  → Individual Advice: lookup 전략, 해당 작업의 참조만 연결
  → Scenario Synthesis: single / not_required
  → 구조화 조회 초안 (가능한 경우 LLM 없이)
  → Output Guard → Renderer
```

질문에 없는 개인 추천을 생성하거나 일반 조회 결과를 추천 후보로 승격하지 않는다. 조회 결과가 안전한 구조화 초안으로 표현되지 않으면 일반 모델 경로를 사용할 수 있다.

### 10.2 적금·정책 병행 상담

**질문:** 매월 일정 금액을 저축할 때 적금과 청년 정책을 함께 활용하는 방법을 알려 주세요.

```mermaid
flowchart LR
    A[product_policy_combination] --> B[Product 검색]
    A --> C[Policy 검색]
    B --> D[Fund 계산: 필요한 경우]
    C --> E[정책 결과 평가]
    D --> F[상품 및 계산 결과 평가]
    E --> G[한 전략의 개별 조언 통합]
    F --> G
    G --> H[종합 전략 비교 없음]
```

각 작업의 승인 결과를 보존하며 지원 정책의 최대 지원액을 확정 지급액으로 설명하지 않는다. 정책 지급 시점과 적금 납입 조건이 확인되지 않았다면 단순 합산이나 동시 활용의 확정을 하지 않는다. 현재 구현은 이런 조언 제약을 제공하지만 모든 상품·정책 조합의 상호 배타성 및 예산 배분을 계산하는 별도 최적화 알고리즘은 아니다.

### 10.3 적금 유지와 해지 후 전환

**질문:** 기존 적금을 유지하는 것과 해지 후 다른 상품으로 전환하는 것을 비교해 주세요.

```mermaid
flowchart TD
    A[Supervisor: contract_switch] --> K[keep 전략]
    A --> S[switch 전략]
    K --> B[기존 유지 Fund 결과]
    S --> C[해지 조건 / 대체 상품 / 전환 Fund 결과]
    B --> D[advice:keep]
    C --> E[advice:switch]
    D --> F[prepare_synthesis]
    E --> F
    F --> G[같은 기간·시작값·금액 기준의 지표 비교]
    G --> H[지표별 방향 및 조건부 종합 조언]
```

가상의 동일 기준 `project_future_assets` 결과가 다음과 같다고 가정한다. 실제 코드가 요구하는 출처·실행 식별·비교 기간·시작 자산·부채·금액 기준·실행 가능성이 모두 충족되어야 비교된다.

| 검증 지표 | 유지 | 전환 | 서버 평가 |
|---|---:|---:|---|
| 예상 순자산 | 13,000,000원 | 13,500,000원 | 전환 쪽 지표가 500,000원 높음 |
| 예상 가용 현금 | 3,000,000원 | 2,500,000원 | 유지 쪽 지표가 500,000원 높음 |

`D`는 첫 번째 분기(유지) 대비 전환의 차이인 각각 `+500000`, `-500000`으로 표현한다. `metric_assessments`는 순자산의 유리한 분기와 가용 현금의 유리한 분기를 독립적으로 반환한다. 두 지표를 임의로 더하거나 가중 합산하여 전체 전략의 승자를 결정하지 않는다. 한 분기의 계산이 누락되면 전체 우열을 보류한다.

### 10.4 목표 달성과 부채 배분

**질문:** 일정 기간 안에 목표 자산을 모으면서 부채도 상환하고 싶습니다.

`financial_goal` 또는 `multi_goal_planning`의 승인된 목표·현금흐름 계산 결과는 `goal` 전략이 해석할 수 있다. 목표 금액, 기간, 가용 예산, 필요한 납입액, 부족액 및 가정을 설명한다.

그러나 `goal_debt_allocation`, `goal_funding_comparison`은 v0.6의 guidance-only 실행 제한을 유지한다. 미검증 분기 배분 비율을 실제 계산 결과처럼 추천하지 않으며, 대출 자체를 순저축 성과로 계산하지 않는다. 실행 가능한 목표 배분 기능을 도입하려면 Fund의 금액 바인딩 및 비교 계약이 선행되어야 한다.

## 11. 폴더 구성 및 개발 가이드

```text
backend/agent/node_agents/final_advice_agent/
├── __init__.py
├── __main__.py
├── agent.py                          # 공개 실행 흐름
├── contracts.py                      # 반환·예외 계약
├── final_advice_agent_main.py        # 공개 어댑터 / CLI
├── structured_response.py           # 기존 공시 금리 응답 경로
├── orchestration/
│   └── preparation.py              # resolver → hierarchy → comparison → context
├── individual_advice/
│   ├── registry.py                 # 업무 ID → 공통 조언 전략
│   ├── evaluator.py                # 바인딩 / 참조 범위 / coverage
│   └── candidate_authority.py      # 후보 목록 보존 / 임의 순위 주장 검사
├── scenario_synthesis/
│   ├── synthesizer.py              # stage / native 계약 / 종합 상태
│   └── metrics.py                  # 지표 방향 / 동률 / 서버 요약
├── tools/
│   ├── result_resolver.py          # 실행 및 근거 승인
│   ├── comparison.py               # 비교 가능성 / 차이 계산
│   ├── source_text.py              # 안전한 원문 및 URL 검사
│   ├── response_builder.py         # 초안 검증 / 토큰 치환 / 참조 수집
│   └── safe_fallback.py            # 서버 구조화 조회 / 제한적 복구
├── llm/
│   ├── openai_api.py               # Responses API
│   ├── prompts.py                  # 기존 응답 계약
│   └── hierarchy_guidance.py       # 이중 구조 및 권한 지시
├── testing/
│   ├── console.py
│   ├── fixtures.py
│   ├── test_agent.py
│   ├── test_hierarchy.py
│   └── isolated_qa.py
├── README.md
├── QA_REPORT.md
└── QA_LOG.txt
```

패키지별 `__init__.py` 일부는 도식에서 생략했다. 기존 공개 import 경로와 검증/응답 모듈을 유지하고, 새로운 외부 의존성 및 CI/CD를 도입하지 않았다.

### 11.1 새로운 업무 템플릿 추가

1. Supervisor Registry에 업무 ID와 실행 계약을 정의한다.
2. Final Advice의 `individual_advice/registry.py`에서 기존 조언 전략으로 연결하거나 필요한 경우 공통 전략을 확장한다.
3. 실제 Task와 템플릿 인스턴스의 매핑이 현재 계획 revision, turn과 함께 보존되는지 확인한다.
4. 후보 및 금융 결과의 기존 원본 계약을 재사용한다. 새 필드가 필요한 경우 검색/Fund의 근거와 resolver 검증을 함께 추가한다.
5. 매핑 일치, 참조 범위, 조회/추천 구분 및 실패 처리 테스트를 추가한다.

### 11.2 새로운 전략 비교 추가

새 시나리오를 추가한다고 하여 별도 LLM 체인이나 별도의 LangGraph 노드를 생성하지 않는다. 실제 전략 분기 및 Task 의존성은 Supervisor에서 정의하고, Fund가 비교 가능 계산 결과를 제공해야 한다. 필요한 경우 `_RULES`에 해당 도구의 공통 비교 입력·지표를 명시하고 `metrics.py`에 지표의 해석 방향을 등록한다. 기존 방식으로 비교할 수 없다면 새 비교 요건을 정의하고 검증하기 전까지 우열을 보류한다.

## 12. 테스트 및 검증 범위

### 12.1 동봉 QA 결과

`QA_REPORT.md`, `QA_LOG.txt` 기준으로 Python 3.13.5 격리 환경에서 기존 43개와 신규 23개, 총 66개 테스트가 통과했다. 실제 Supervisor v0.6의 Registry 및 Advice Flow 모듈을 사용했으며, 미첨부 상위 백엔드 일부 의존성은 테스트 대역으로 대체했다. 아래 결과는 동봉된 기록이며 이 문서 작성 시점에 새로 전체 테스트를 수행한 결과는 아니다.

| 검증 구분 | 주요 항목 | 동봉 결과 |
|---|---|---|
| 기존 기능 회귀 | 승인 및 근거 검증, 공시 옵션, 계산 참조, 기존 비교 및 API 오류 처리 | 43개 통과 |
| 신규 계층 | 43개 업무 ID 일치, 직접/가이드/명시 매핑, 잘못된 매핑 및 stale 식별자 | 통과 |
| 후보 권한 | 누락·재정렬·메타데이터만 선언된 후보 복원, 중복 방지, 조회 승격 금지 | 통과 |
| 조언 경계 | 명백한 임의 순위/탈락 주장 거부, 조건부 조언 허용 | 통과 |
| 분기 계약 | 실제 native layout, 분기별 범위, 부분 실패, guidance-only 차단, legacy 호환 | 통과 |
| 비교 알고리즘 | 지표별 유리한 방향, 동률, 부분 결과에서 우열 보류 | 통과 |
| 복구 및 결정성 | 동일 초안 재구성, 안전 Fallback | 통과 |
| 신규 테스트 합계 | `testing/test_hierarchy.py` | 23개 통과 |

### 12.2 저장소에서의 검증 방법

저장소 루트에서 기존 백엔드 가상환경을 활성화한 후 실행한다.

```powershell
# 기존 및 신규 에이전트 회귀 테스트 (실제 API 호출 없음)
python backend/agent/node_agents/final_advice_agent/final_advice_agent_main.py --self-test

# 실제 저장소에 파일이 존재할 때 추가 회귀 테스트
python -m pytest backend/tests/test_final_advice_rate_options.py backend/tests/test_advice_policy_text.py -q

# 변경사항 검사
git diff --check
```

가상 시나리오 결과를 LLM 호출 없이 확인할 수 있다.

```powershell
python backend/agent/node_agents/final_advice_agent/final_advice_agent_main.py --case scenario --replay
python backend/agent/node_agents/final_advice_agent/final_advice_agent_main.py --case mixed --inspect
```

`--case`는 개발용 가상 상태이며 `--replay`는 고정 모델 답변을 사용한다. `--inspect`는 실제 LLM 호출 없이 Context와 비교 결과를 출력한다. `--output`으로 JSON 저장이 가능하나 실제 상담 State에는 민감한 금융 데이터가 포함될 수 있으므로 공유 시 가상 자료만 사용한다.

격리 검증을 재현하려면 패키지 내 `testing/isolated_qa.py`에 압축 해제한 Supervisor 폴더를 제공한다.

```text
python final_advice_agent/testing/isolated_qa.py --supervisor-path <extracted_supervisor_folder>
```

### 12.3 실제 통합 검증이 필요한 항목

- 실제 Python 3.12 백엔드 환경의 import 및 전체 repository pytest, Ruff 검사
- Supervisor v0.6의 운영 `template_gate`, 분기 및 선택적 Task 바인딩의 전달 일치
- 실제 LangGraph의 `final_advice_stage` → Output Guard → Renderer 정상 흐름, 제한적 재작성 및 Fallback
- Product/Policy/Fund의 실제 DB 결과와 신규 계층의 reference 및 coverage 일치
- 최종 UI 후보 목록 및 카드의 누락·중복·순서, 정책 링크, 그래프 및 대시보드 연결
- 자연어 조언의 정확성·충실성·일관성, 개인정보 처리, 실제 처리 시간과 모델 호출 횟수

동봉 66개 테스트는 격리 조건의 검증이다. 전체 Backend, 실제 Output Guard 함수, DB 및 OpenAI 호출, 프런트엔드, 전체 CI 검사 결과를 보장하지 않는다. 새로운 CI/CD는 추가하지 않고 기존 독립 평가 환경 및 골든셋을 활용하는 것을 원칙으로 한다.

## 13. 현재 제한과 확장 방향

v0.2는 Final Advice 이중 구조의 실행·검증·조언 기반을 구축한다. 아래 기능을 구현 완료된 것으로 해석하지 않는다.

| 현재 제한 | 후속 개선 방향 |
|---|---|
| 47개 업무 ID는 조언 전략 및 검증 참조 범위 매핑이며 개별 최적화 알고리즘이 아님 | 실제 필요가 확인된 업무에 결정적 평가 규칙을 추가 |
| 검색 반환 순서를 보존하지만 개인화 재순위 산정은 없음 | 개인 선호 및 수치가 명시된 경우 검증 가능한 별도 평가 기준 설계 |
| 후보 목록 복원은 별도 서버 섹션 추가이며 기존 모델 문장의 순서를 고치는 것은 아님 | 카드 및 본문 전체 노출 계약과 정렬 일관성 통합 검증 |
| 정규식은 일부 금지 표현만 탐지 | 필요 시 구조화된 조언 claim과 근거·분기 ID를 추가하여 서버 검증 강화 |
| 분기별 참조 범위는 구조화되지만 모델 Context에 전체 승인 참조가 포함됨. 기존 `sections`에 명시적 scenario ID가 없음 | 섹션 단위 분기 소속 및 참조 허용 범위의 강제 검증을 검토 |
| 명시적 Task–템플릿 매핑은 선택적이며, 없는 경우 중립 평가 | Supervisor에서 실제 후보별 확장 Task까지 일관되게 바인딩하도록 계약 확정 |
| 비교기는 등록된 공통 입력·금액 기준만 검사하며 모든 금융 가정 또는 조합 가능성을 판정하지 않음 | Fund 및 검색 데이터 계약 확장, 필요한 상충·현금흐름 조건을 결정적 검사에 추가 |
| 목표·부채 배분의 전역 최적화 및 guidance-only 전략 실행은 미완료 | 검증된 자금 배분 계산과 공통 비교 입력이 준비된 뒤 활성화 |
| 동일 기준 지표별 리더는 전체 전략 추천이 아님 | 사용자 우선순위 및 실현 가능성을 명시한 후 필요 시 다목적 평가 계약을 별도 설계 |
| 실제 백엔드 통합 및 지연시간 검증 미완료 | 기존 `agent_test`/골든셋, Langfuse 및 실제 UI 테스트로 검증 |

### 결론

Final Advice Agent v0.2의 핵심은 **실행 계획의 상향식 재구성, 검증된 근거의 보존, 비교 가능성의 결정적 판단, 제한된 LLM 조언 권한**이다. Supervisor는 상담을 시나리오와 업무 템플릿으로 분해하고, 전문 에이전트는 검색·계산하며, Final Advice는 개별 업무 결과를 해석하고 필요한 경우 여러 전략의 검증된 지표를 종합한다.

후속 확장에서도 LLM이 앞선 검증과 검색 후보를 독자적으로 무효화하는 구조는 지양한다. 새로운 금융 판단이 필요할 경우 그 판단의 데이터 및 알고리즘 계약을 먼저 정의하고, 자연어 조언은 검증된 결과를 충실하게 전달하도록 유지한다.

---

## 소스 확인 기준

- Final Advice v0.2: `agent.py`, `orchestration/preparation.py`, `individual_advice/{registry,evaluator,candidate_authority}.py`, `scenario_synthesis/{synthesizer,metrics}.py`
- 원본 검증 및 응답: `tools/{result_resolver,comparison,source_text,response_builder,safe_fallback}.py`, `structured_response.py`
- LLM 및 CLI: `llm/{openai_api,prompts,hierarchy_guidance}.py`, `testing/console.py`
- Supervisor v0.6: `node_planning/registry.py`, `scenario_planning/{registry,advice_flow}.py`
- 검증 기록: Final Advice v0.2 동봉 `README.md`, `QA_REPORT.md`, `QA_LOG.txt`, `testing/{test_agent,test_hierarchy,isolated_qa}.py`
