# Final Advice Agent 설계안

> **설계 상태:** 목표 설계 및 구현 전환 계약. 기준 소스: main `9bb00fb5`.
> 기존 Final Advice 폴더를 교체형으로 개편하되, 검증된 기존 알고리즘·공개 호출점·API 응답·참조 계약을 계승한다. 본 문서는 코드 변경 또는 신규 설계의 테스트 완료를 의미하지 않는다.
> 전체 실행 구조: [멀티에이전트 설계안](../architecture/멀티에이전트_설계안.md) · 공통 상태: [State 설계안](../architecture/State_설계안.md) · 수락 경계: [노드 권한과 전달 계약](../architecture/노드_권한과_전달_계약.md).

## 1. 목적 및 책임

Final Advice는 전문 Agent의 수락된 결과를 **구조화하고 관계를 연결하여 병합·비교·추천하는 계층형 종합 상담 Agent**다. 단순한 문장 생성기나 검색 결과 요약기로 제한하지 않는다. 데이터와 계산의 안정적인 전달은 결정론적 코드가 담당하고, 정성적 평가와 사용자 맞춤 판단에는 LLM을 활용한다.

| 담당 | 책임 |
|---|---|
| Supervisor | 요청 목적, 필수·추가 정보 요구사항, 작업·의존성·시나리오 및 예산, 제한적 보완 실행 결정 |
| Profile | 사용자 사실·프로필·상담 기억의 확보·정리·관리, 필요한 확인 질문 작성 및 응답 검증, 승인·저장 서비스 연계 |
| Product / Policy | 공개 정보 검색, 후보·조건·공시·근거의 자체 검증 및 반환 |
| Fund | 금융 계산, 자산 예측, 목표·전략별 분석, 입력 출처·계산·자금 제약의 자체 검증 |
| Collector / 수락 경계 | 현재 실행의 계약·근거·의존 관계·필수 계산 불변조건 확인, 유효한 결과만 수락 |
| Final Advice | 수락 결과 병합, 시나리오 내부 비교·상담, 필요 시 시나리오 간 재종합, 최종 추천·조언 |
| Output Guard | 데이터·참조 무결성, 조언의 허용 범위 및 단정 제한 검증 |
| Renderer | 수락된 기본 결과와 유효한 조언, 카드·비교표·시계열·로드맵·추가 질문 전달 |

Evidence·Reflection 독립 실행 단계는 전환 완료 후 제거한다. **Evidence ID, 원본 출처, 계산 근거 및 검수 기능은 제거하지 않는다.** Final Advice는 수락 경계의 판정을 임의로 승격하거나 전문 Agent의 결과를 재검수하는 LLM 역할을 수행하지 않는다. Neo4j 재검색, 새로운 금융 계산·시뮬레이션, 실제 가입/신청, 사용자 정보·기억의 직접 조회·저장은 금지한다. 필요한 작업이 누락되면 목적과 이유를 반환하고 실행 결정은 Supervisor, 사용자 확인은 Profile이 담당한다.

## 2. 내부 흐름 — 하나의 Agent, 두 개의 종합 계층

```mermaid
flowchart TD
    S[현재 수락 결과와 요청 목적] --> R[Result Resolver]
    R --> A[Normalize / Aggregate / Relations]
    A --> P[시나리오 또는 비분기 scope별 분류]
    P --> L[Level 1: Scenario Synthesis]
    L --> B{복수의 실제 분석 분기인가}
    B -->|아니오| C[단일 범위 결과 및 상담 판단]
    B -->|예| G[Level 2: Global Synthesis]
    G --> C
    C --> D[검증 기본 결과 + 선택적 LLM 상담]
    D --> O[Response Builder]
    O --> V[Output Guard]
    V --> H[Renderer]
    D -. 필수 목적 누락 .-> F[Supervisor 보완 판단]
    S -. 서버가 허용한 일반 개념 설명 .-> C
```

- **Level 1 — Scenario Advice:** 동일 시나리오 또는 비분기 범위에서 후보·옵션·목표·정책·계산을 연결한다. 후보별 조건, 비교 기준, 대체 관계, 보완 관계, 내부 추천 가능 범위와 누락 사항을 구성한다. 단일 시나리오 또는 분기 없는 요청은 이 범위의 종합만으로 완료할 수 있다.
- **Level 2 — Global Advice:** 둘 이상의 독립된 분석 분기가 있을 때에만 활성화한다. 각 Level 1의 구조화된 결과와 원본 참조, 공통 조건 및 동일 기준 비교를 이용해 전체 전략을 평가한다. 하위 추천만 재요약하지 않고 모든 관련 수락 대안에 접근할 수 있어야 한다. 상위 판단은 하위의 우선순위를 바꿀 수 있으나 수락 상태나 원본 값을 변경하지 않는다.
- 후보 수, 목표 수, 전략 수는 시나리오 수와 다르다. 분기가 없는 요청은 내부 비분기 scope로 처리하고 가짜 `scenario_id`나 `baseline_ref`를 생성하지 않는다.
- 두 계층은 기존 `final_advice_agent/` 안의 논리적 구성이다. 별도 상위 Agent·LangGraph·DB·외부 서비스 추가를 전제하지 않는다.

### LLM 실행 기준

| 요청/판단 | 기본 실행 |
|---|---|
| 단순 사실·목록·수치 전달 | 알고리즘, 설명 요청 시 LLM 사용 가능 |
| 단일 범위의 후보 선택·맞춤 조언 | 구조화 후 LLM 1회 |
| 복수 목표 또는 복합 상품·정책 종합 | 구조화 후 필요한 LLM 판단 1회가 기본 |
| 복수 시나리오 비교 | Level 1은 기본적으로 알고리즘, Level 2에서 LLM 0~1회 |
| 복잡한 개별 분기의 정성적 분석 | 필요한 분기만 선택적 LLM, 예산 내 병렬 가능, 이후 Level 2 판단 |

여러 후보나 여러 시나리오가 존재한다고 각각 LLM을 호출하지 않는다. 하위 LLM 분석은 결과 병합만으로 충분하지 않을 때 사용하며, 최종 응답 예비분을 침해하지 않는다. 전체 예산·동시 실행 상한은 서버 `execution_policy`를 따른다. 일반적으로 한 번의 구조화 호출로 상담 판단, 필요한 질문 충족도 해석, 추천과 이유를 함께 제출한다. 형식·참조 오류에 대한 교정은 전체 상담에서 예산이 허용되는 경우 최대 한 번이다. 네트워크 장애·데이터 부족·의미 불확실성을 반복 호출로 감추지 않는다. 최종 조언 생성 실패는 검증된 기본 결과를 삭제하는 이유가 아니다.

## 3. 입력과 수락 경계

공개 연결점: `backend/agent/node_agents/final_advice_agent/final_advice_agent_main.py`.

```python
from agent.node_agents.final_advice_agent import build_final_advice_agent

agent = build_final_advice_agent()
result = agent.invoke(state, config=config)
```

`state`는 읽기 전용이다. 기존 `AgentInput/AgentOutput` 및 MainState 공용 키를 유지하며 Final Advice를 `product/policy/fund` 작업 레지스트리에 추가하지 않는다.

- `messages`, `intent`: 현재 질문, 요청 목적과 사용자 명시 조건.
- `scenario_state`, `execution_plan`: 시나리오 ID·기간·공통 기준 및 작업 목적/의존성.
- `agent_results`, `review_results`: 현재 실행의 수락 결과와 수락 경계 판정. 목표 계약은 `review_results[task_id].acceptance`이며 상세 형식은 [State 설계안](../architecture/State_설계안.md#44-collector검증반려)을 따른다.
- `pending_input`, 프로필 변경 대기: 해당 요청·작업에 미해결 조건이 있는지 확인한다. 독립적으로 수락된 정보는 부분 답변으로 보존하며, 질문·승인 대기를 우회해 관련 금융 판단이나 저장을 확정하지 않는다.
- Profile이 제공한 현재 요청의 최소 Context, 유효한 `prior_advice`·후속 참조만 이용한다. 전체 프로필, 장기기억, 계좌 원문, 전체 시계열을 LLM에 재전송하지 않는다.

전문 결과 채택 조건:

1. 결과의 `task_id/run_id/plan_revision/scenario_id`가 현재 실행과 일치하고 수락 상태와 참조가 확인된다.
2. Collector의 수락 판정이 `passed`인 결과 또는 명시적으로 수락된 독립 결과 범위만 사용한다. `needs_check/revise`인 검증 미완료·오류 결과를 추천에 사용하지 않는다.
3. 해당 결과가 사용하는 선행 작업·근거·계약 스냅샷의 현재성 및 수락 상태가 확인된다. 공통 사실을 공유할 수 있으나 다른 분기의 자금이나 계산을 섞지 않는다.
4. 후보·사실·계산·원본 근거의 실제 참조가 존재한다. 출처·단위·가정·기준일·선택 금리 옵션을 보존한다.

자격의 `eligibility.status=needs_check`는 적법한 조건부 정보이며 수락 경계의 `needs_check`와 다르다. 부적격·모집 종료·모집 예정 후보는 현재 추천 대상에서 제외하되 사용자가 직접 조회한 검증된 사실은 상태와 함께 안내할 수 있다. `no_match`는 유효한 검색 결과일 수 있으나 전체 시장에 상품/정책이 없다는 의미가 아니다.

### 3.1 일반 설명 경로

```python
result = agent.invoke({"messages": [{"role": "user", "content": "적금이 뭐야?"}]}, general=True)
```

서버가 명시한 일반 설명 경로에서만 허용한다. 분석 계획·실행 결과·개인 계산·최신 정보 요청·미해결 승인/질문을 일반 설명으로 우회하지 않는다. 검증된 전문 원본이 없는 일반 설명의 모델 장애를 개인화된 금융 답변으로 대체하지 않는다.

## 4. 구조화된 결과 병합과 비교

### 4.1 요청 단위 결과 객체

기존 `Resolved`, 원본 AgentEnvelope, 참조 토큰·비교·화면 표현 자료를 재사용해 다음의 **논리적 내부 모델**을 구성한다. 아래는 설계 예시이며 새 MainState 키 또는 영속 스키마를 확정한 것이 아니다.

```python
VerifiedResultBundle = {
    "request_objectives": [],
    "candidates": {},          # 상품/정책 + 개별 rate_option
    "facts": {},
    "calculations": {},
    "metrics": {},
    "goals": {},
    "strategies": {},
    "scopes": {},              # 실제 scenario 또는 비분기 범위
    "evidence": {},
    "relations": [],
    "comparisons": [],
    "coverage": [],
    "limitations": [],
}
```

| 객체 | 의미와 식별 |
|---|---|
| Candidate / Product Option | 개별 금융상품·정책 및 공시별 금리 옵션. `source_task_id`, `source_run_id`, `candidate_id`, 해당 시 `rate_option_id`/공시 기준일 |
| Fact / Evidence | 검증된 조사 사실, 원문·조건·출처·근거 ID/경로. 상충 사실은 덮어쓰지 않음 |
| Calculation / Metric | Fund 계산 ID/별칭, 사용 입력·가정, 원본 지표·단위·기간·참조 |
| Goal | 저장 `goal_ref=goal_id` 또는 요청 내 일회성 목표 참조 |
| Strategy | 하나 이상의 후보·목표·자금 운용 방법의 조합. 검증된 전략과 정성적 제안을 구분 |
| Scenario | Supervisor가 확정한 독립 가상 재무 상태. `scenario_id`와 공통 `baseline_ref` 유지 |
| Comparison / Coverage | 비교 대상·조건·참조·상태 및 요청 목적별 충족 상태 |

상품명이나 자연어 유사성만으로 결과를 동일 대상이라고 병합하지 않는다. 원본 식별자, 실행·Revision, 공시·옵션·시나리오, 지표의 단위와 기준을 함께 사용한다. 동일 후보의 서로 다른 유효 옵션/공시를 보존한다. 전체 원본을 중복 복제하지 않고 참조와 경량 인덱스를 사용한다.

### 4.2 관계 기반 병합

| 관계 | 처리 |
|---|---|
| `belongs_to`, `calculated_for`, `supported_by` | 목표/분기 소속, 후보별 계산, 출처 연결 |
| `alternative_to` | 같은 자원·목적을 두고 경쟁하는 대체 후보. 원금/이자 합산 금지 |
| `complements` | 함께 활용 가능한 구성 요소. 동시 가입·중복 수혜·자금 배분 확인 필요 |
| `depends_on` | 수락된 선행 계산·조건이 필요한 관계 |
| `conflicts_with`, `shares_resource` | 양립 불가 조건 또는 동일 자금·월 납입 여력 공유 |

관계는 실제 원본 참조와 구조화된 조건에서만 확정한다. 관계를 증명할 자료가 부족하면 미확인 또는 조건부로 유지한다. 정성적인 LLM 조합 제안은 검증된 동시 적용 관계와 구분하고, 계산 완료 전략으로 승격하지 않는다.

### 4.3 Level 1 — 시나리오 내부 결과 종합

```python
ScenarioResult = {
    "scenario_id": None,       # 비분기 범위에서는 null
    "baseline_ref": None,
    "candidate_refs": [],
    "strategy_refs": [],
    "goal_refs": [],
    "calculation_refs": [],
    "comparison_refs": [],
    "recommended_refs": [],   # 선택적 상담 판단, 유효 대안을 삭제하지 않음
    "conditional_refs": [],
    "alternative_refs": [],
    "constraints": [],
    "unresolved_objectives": [],
    "evidence_refs": [],
}
```

- 동일 범위에서 단일 후보 선택, 여러 후보의 비교, 기존 계약 유지+추가 가입, 비상금+예금, 상품+정책, 복수 목표 등 필요한 종합 방식을 동시에 구성할 수 있다.
- 동일한 상품의 기본/최고금리·자격·기간·납입 방식·이자·근거를 정확한 후보와 옵션으로 연결한다.
- 각 계산의 적용 대상과 자금 범위를 확인한다. 대체 후보, 독립 목표, 함께 실행 가능한 전략을 구분한다.
- 직접적인 합계 또는 새로운 현금흐름·복리·세금·상환·중도해지 계산이 필요한 경우 Fund의 수락 결과를 사용한다. Final Advice는 없는 계산을 만들지 않는다.
- 시나리오 내부의 추천 순위는 최종 전체 판단의 입력일 뿐, 다른 유효 후보의 원본 참조를 버리는 필터가 아니다.

### 4.4 Level 2 — 시나리오 간 재종합

복수 시나리오가 있을 때에만 전체 관점의 비교 그룹을 추가한다. 각 시나리오의 Level 1 결과, 비교 가능한 원본 지표, 공통 제약, 해당 시나리오의 조건부/미완료 범위를 함께 사용한다. 한 분기의 실패로 독립적인 정상 분기를 삭제하지 않는다. 실패 분기를 비교의 승자/패자로 임의 처리하지 않는다.

동일 요청에서 시나리오 내부 후보 비교와 시나리오 간 비교가 **함께 존재할 수 있다**. 기존 `compare_if_needed()`의 단일 비교 종류 선택에 의존하지 않고 복수 비교 그룹을 반환한다. 필요한 비교만 구성하며 모든 후보×전략×시나리오의 조합을 기계적으로 전개하지 않는다. 다른 분기 또는 대체 전략의 자산/부채/수익을 합산하지 않는다.

### 4.5 비교 가능성 계약

기존 비교 알고리즘을 재사용하되 비교 목적별로 불변조건을 구분한다. 정책 지원금과 상품 연이율은 같은 지표가 아니다. 서로 다른 대상의 공시율을 그대로 실수익 순위로 해석하지 않는다.

| 비교 축 | 확인 기준 예시 |
|---|---|
| 동일 유형의 공시금리 | 선택된 `rate_option_id`, 공시 기준일, 기간, 금리 기준(기본/최고/평균), 금리·납입/상환 방식 |
| 예금·적금 만기액 | `calculate_deposit_maturity` / `calculate_savings_maturity`: 원금 또는 납입액·납입 시점·기간·세전/세후·가정 |
| 자산 전망 | `project_future_assets`: 동일 초기 총/가용 자산·부채·평가 종료일, 실행 가능 여부, 기준일·세금·가정 |
| 목표 계획 | `calculate_goal_amount` / `solve_savings_goal`: 목표액·초기 목표 자산·기간·금액 기준 |
| 유지·변경 전략 | 공통 계약 사실과 `baseline_ref`·평가 종료일, 해지 환급/비용/환수·신규 납입·잔여 현금흐름. 필요한 Fund 원본이 있을 때만 비교 |
| 정책 혜택 | 지급 시점·주기·기간·조건 및 실제/예상/최대 구분. 검증된 동일 기준에서만 금액 비교 |

시나리오의 선언 기간과 실제 계산 입력이 일치해야 한다. 저장 `baseline_ref`가 없는 경우 동일 요청의 명시된 시작 입력이 일치하는 단순 가정만 비교한다. 기준이 맞는 수락 지표의 차이는 Decimal로 계산할 수 있고 원본 두 참조와 방향을 보존한다. 비율의 차이는 percentage point로 구분한다. 이 처리는 새로운 금융 예측이 아니다.

내부 비교 상태는 비교 목적과 기존 외부 상태의 호환 매핑을 가진다: `comparable`(동일 기준 수치 비교), `conditional`(명시 가정 내 비교), `side_by_side_only`(나란히 표시만), `not_comparable`(기준/결과 부족). 기존 `not_requested`, `side_by_side`, `comparable_metrics`, `not_comparable` 응답 의미는 유지한다. 비교 불가인 경우 객관적 차이·수치적 우열·순위를 생성하지 않는다. 검증된 정성적 장단점 및 비교 제한은 설명할 수 있다.

### 4.6 질문 충족도와 보완 경로

기존 `objective_coverage`를 계승한다. 모든 작업이 완료되었다는 사실과 사용자 질문이 해결되었다는 사실을 구분한다. Supervisor가 전달한 요청 목적과 현재 결과를 연결하여 누락 목적·범위·이유를 구조화한다. LLM의 의미적 충족 판단은 가능한 경우 상담 호출과 함께 수행하되 수락된 금융 사실을 변경하지 않는다.

누락된 전문 작업이 있어도 Final Advice가 직접 실행하지 않는다. 구체적으로 고칠 수 있는 누락 목적은 Supervisor에 구조적으로 전달하며, 기존 실행 예산과 제한적 보완 정책을 적용한다. 누락 사실이나 공시를 재계획으로 만들어내지 않는다. 사용자 입력이 필요하면 필요한 정보·대상 작업·시나리오를 반환하고 Profile이 중복/보유 정보를 확인한 후 질문을 작성한다. 독립적으로 확보한 결과와 추가 질문을 동시에 제공할 수 있어야 한다. 다음 메시지는 기존 `turn_id` 및 대상 작업으로 재개한다.

## 5. 후보 선정 및 LLM 입출력 참조

### 5.1 결정론적 기본 결과와 상담 판단 분리

LLM 호출 전 수락된 후보, 사실, 계산, 비교, 조건, 출처, 누락 사유를 구성한다. 요청에 필요한 핵심 결과와 상세 유효 결과, 내부 검증 자료의 표시 수준은 서버 규칙으로 결정한다. 객관적 부적격, 종료된 모집, 납입한도·기간 불일치, 수락 실패는 추천 대상에서 제외한다. 확인되지 않은 조건은 조건부로 구분한다. 납입한도 초과는 해당 납입 계획에 대한 부적합이지 다른 분할 계획까지 일괄 금지하는 근거가 아니다.

LLM은 유효 후보/전략의 범위에서 다음 판단을 한다: 사용자 적합성, 우선·조건부 추천, 장단점, 유동성/수익성/조건 부담의 해석, 검증된 전략의 비교, 정성적 조합 제안, 다음 행동 및 필요한 확인 사항. 새 수치·금리·후보·URL·실제 수혜/가입을 생성하지 않는다. 검증되지 않은 조합의 실행 가능성 또는 수익을 확정하지 않는다.

검증 상태와 추천 상태는 독립적이다. 수락된 대안은 `recommended`, `conditional`, `alternative`, `not_recommended` 등의 상담 상태를 가질 수 있다. 객관적 제외와 검증 실패는 별도 제한 사유로 기록한다. `selected_for_answer`는 본문/추천 선택 여부이며 검증 데이터의 존재 또는 전체 화면 표시 여부를 의미하지 않는다.

### 5.2 기존 요청별 참조 토큰 계승

| 내부 키 | 원본 |
|---|---|
| `C0001` | 검색 후보의 task/run/candidate ID |
| `M0001` | Fund 원본 metric, 선택된 공시 수치, 원본 로드맵 지표 |
| `F0001` | 검색 사실 fact_id 및 검증 상태 |
| `D0001` | 동일 기준 차이 및 양쪽 원본 metric |
| `T0001` | 근거가 연결된 후보 반환 텍스트 필드와 `source_path` |
| `S0001` | Fund `series_id`, 원본 schedule 참조 |
| `G0001` | Fund goal_result 계산 참조 |
| `A0001` | Fund asset_snapshot 계산 참조 |
| `R0001` | Fund 로드맵 원본 계산 별칭/행 경로 |

참조는 한 요청에만 유효하며 영속 식별자로 쓰지 않는다. 후보·전략·시나리오 추천에 필요한 내부 참조를 추가하더라도 기존 외부 참조를 유지한다. 새로운 식별자는 서버가 실제 객체를 등록한 경우에만 사용할 수 있다.

LLM의 구조화된 `submit_advice`는 추천 참조 및 근거, 조건부 추천, 전략/시나리오 해석, 상담 요약·섹션, 다음 행동, 미해결 목적을 논리적으로 반환한다. 실제 스키마는 기존 `summary`, `sections[].title/body/refs`, `warnings`와 호환되도록 구현한다. 모델에게 전체 검증 자료를 다시 작성하도록 요구하지 않는다. 상담 텍스트의 고유 후보명과 금융 수치는 `[[C0001]]`, `[[M0001]]`, `[[F0001]]`, `[[D0001]]`, `[[T0001]]` 등 실제 허용 참조로 치환한다. S/G/A/R는 표시 데이터용 참조다. 기존 숫자·URL·토큰 제한, 실제/추정/가정 및 세전/세후 구분을 보존한다. 일반적인 자연어를 금지하는 것이 아니라 근거 없는 구체적 금융 사실을 제한한다.

### 5.3 원문 참조와 정규화

| 원본 | T 등록 조건 |
|---|---|
| 정책 `benefits[].description` | 해당 필드 근거가 후보와 현재 작업의 근거 목록에 존재 |
| 신청 시작/종료일·신청 기간/방법·소득 요건 | 동일 policy ID 및 정확한 원문 또는 직접 Neo4j 속성 참조 |
| 정책 최소/최대 연령 | `age_limit_flag=Y`, 유효 정수 범위, 해당 필드 근거 |
| 상품 가입 대상·특별 조건·유의사항·가입 방법·공시 시작/종료일 | 동일 상품/공시 ID의 정확한 필드 근거 |
| 검색 Agent 요약·순위 점수·지역 코드 | 원본 조건/수치 참조로 사용하지 않음 |

기존 `tools/source_text.py`를 계승한다. T에는 `source_task_id`, `source_run_id`, `plan_revision`, `scenario_id`, `candidate_ref`, `field`, `source_path`, `label`, `value`, `evidence_ref`, 자격/모집 상태를 보존한다. 잘린 원문은 원문 확인 필요로 표시한다. 실제 최대 수혜액·기간·가구/소득 조건을 떼어 확정 지급액으로 만들지 않는다. 공식 URL은 검증된 원본 후보에서 가져온다. `source_path`는 원본 후보 또는 계산 레코드의 상대 경로다.

Response Builder는 선언된 참조와 정확히 일치하는 유일한 숫자 포함 후보명/완전한 원문 문구를 토큰으로 정규화할 수 있다. 단독 숫자가 원문에 우연히 존재한다는 이유로 허용하지 않는다. 임의 수치·대표적 한글 금액 표현·URL·잘못된 토큰·마크업은 차단한다. 진단에는 실패 필드, 오류 종류, 허용 참조만 기록하고 거부 본문·개인정보·비공개 URL은 남기지 않는다. 규칙만으로 모든 자연어의 의미적 정확성을 입증할 수는 없다. 중요한 불확실성은 확정적인 조언에서 제외하거나 명시한다.

## 6. 반환 계약 및 실패 대응

`run_final_advice(state, model=None, config=None, general=False)` → 기존 `AdviceResult` 공개 계약을 유지한다. 다음 예시는 기존 외부 응답과 내부 진단의 호환 목표를 나타낸다. 새 필드의 실제 배치는 구현 시 프런트/API 회귀 테스트로 확정한다.

```json
{
  "status": "draft_ready",
  "final_advice": {
    "advice_id": "advice_<server-generated-id>",
    "summary": "확인한 조건을 기준으로 안내합니다.",
    "sections": [{"title":"상담 결과", "body":"...", "candidate_refs":[], "metrics":[], "evidence_refs":[]}],
    "warnings": [],
    "validation": "pending"
  },
  "diagnostics": {
    "result_status": "complete",
    "advice_status": "complete",
    "model_calls": 1,
    "accepted_task_ids": [],
    "blocked_tasks": {},
    "omissions": [],
    "reference_count": 0,
    "comparison_status": "not_requested"
  }
}
```

기존 `candidate_refs`, `metrics`, `fact_refs`, `series_refs`, `goal_result_refs`, `asset_snapshot_refs`, `roadmap_refs`, `difference_refs`, `source_text_refs`, `evidence_refs`를 유지한다. 비교는 복수 그룹을 구성하고 기존 비교 섹션과 `response.comparisons[]`에 호환되게 전달한다. 수치·카드·시계열은 기본 결과의 참조를 사용하며 LLM 선택에만 종속되지 않는다. `consultation.v1`, `dashboard.v1`과 기존 응답 필수 키, `advice_ref` 및 추천 수락/목표 반영 참조를 유지한다.

| 상황 | 처리 |
|---|---|
| 검증 결과 및 조언 완료 | 정상 결과와 종합 조언 |
| 일부 전문 작업만 수락 | 수락된 독립 범위와 미완료 사유·필요 확인 |
| 조언이 불필요한 단순 조회 | 알고리즘 결과로 완료 가능 |
| 필요한 조언 생성 실패 | 이미 구성한 기본 결과 전달, 조언 미완료 표시 및 `partial` |
| 일부 추천 참조/표현 오류 | 해당 조언 제한 또는 예산 내 한 번 교정; 기본 결과 보존 |
| 필수 입력 부족 | Profile의 질문, 독립 수락 결과가 있으면 부분 답변 |
| 수락된 결과 없음 | 실패 사유 또는 확인 필요 사항. 일반 설명 우회로 성공 표시 금지 |

`draft_ready`, `partial`, `needs_input`, `blocked`, `failed` 등 기존 상태를 유지하고 결과 확보와 조언 생성 여부를 진단에서 구분한다. `validation=pending`은 Output Guard가 확인한다. `result_status` 및 `advice_status`는 내부 상태 제안이며 `passed` 수락 판정의 대체가 아니다. 검증 결과 객체는 현재 실행·Revision·수락 상태와 결합해 관리하며 변경 시 무효화한다.

### 6.1 안전한 기본 답변 및 Output Guard

기존 `run_safe_fallback()`과 `tools/safe_fallback.py`의 결정론적 후보/원문/수치 구성 기능을 기본 결과 빌더에 통합하거나 호환 경로로 계승한다. 기본 결과는 처음부터 생성하며 실패 시 전체 검색/계산을 다시 실행하지 않는다. 기존 Guard는 데이터 무결성 및 추천/조언의 참조 유효성을 분리해 검사하도록 개편한다. 정확한 원본 참조와 현재 수락 상태가 맞는 기본 결과는 LLM 실패와 별개로 보호한다. 임의 URL, 수치·자격의 확정, 부적격 후보 추천, 비가용 비교에서의 우열 주장은 차단한다. 중요한 의미 불확실성을 근거 없이 통과시키지 않는다.

Output Guard를 우회하는 fallback은 허용하지 않는다. 최초 실패 원인과 교정 여부는 `workflow_report`/`composition_history`에 보존한다. `run_final_advice`, `prepare_advice`, `run_safe_fallback`, `build_final_advice_agent`, `build_final_advice_node` 등 기존 외부 사용점은 연동 검증 후 유지 또는 명시적으로 함께 전환한다. 외부에서 참조하는 `resolve_state`, `build_advice`, `safe_public_url`, `safe_source_text` 등도 호출 관계를 확인한 후 정리한다.

## 7. 개발 구조 및 적용 범위

기존 `backend/agent/node_agents/final_advice_agent/` 경로에서 교체형으로 개발한다. 파일명은 기존 호환성과 실제 필요를 기준으로 확정하며 다음은 책임 배치 예시다.

```text
final_advice_agent/
├── __init__.py
├── agent.py
├── contracts.py
├── final_advice_agent_main.py
├── llm/                     # 공통 호출기, 프롬프트, 출력 계약
├── tools/                   # resolver, aggregation, comparison, builder, source_text
├── synthesis/               # scenario_advice, global_advice (필요한 경우만 분리)
├── testing/                 # 기존 독립 실행/회귀 기능 계승
└── README.md
```

기존 `structured_response.py`, `safe_fallback.py`, `__main__.py`와 테스트 기능을 통합하거나 호환되게 유지한다. 필요 이상의 파일 분리·레거시 버전 병존·새 서브그래프를 도입하지 않는다. 외부 연결(`graph/workflow.py`, `graph/control.py`, `nodes/output_guard.py`, `nodes/renderer.py`, `nodes/presentation.py`, `nodes/dashboard_builder.py`, `candidates/delivery.py`, `candidates/partial_fund.py`)은 실제 참조를 조사해 최소 변경한다. Supervisor의 계획 방식이나 전문 Agent 검색/계산 공식은 재작성하지 않는다. Profile 연동은 새 정보 요구·Context·질문 계약을 따른다.

### 7.1 기존 개발 실행 경로의 보존

기준 소스에서 지원하는 다음 CLI와 환경 설정은 이전 구현의 검증 경로이며, 신규 구조 적용 이후에도 호환을 유지하거나 테스트 명령을 함께 갱신한다.

```powershell
$py = ".\backend\.venv\Scripts\python.exe"
$agent = ".\backend\agent\node_agents\final_advice_agent\final_advice_agent_main.py"
& $py $agent --self-test
& $py $agent --case scenario --inspect
& $py $agent --case scenario --replay
& $py $agent --case candidate --replay
& $py $agent --case mixed --replay
```

`--case`는 가상 결과, `--inspect`는 LLM 미사용, `--replay`는 구조 검증용 모델이다. 실제 API 호출은 별도 실행하며 비용과 개인정보에 주의한다. 신뢰한 로컬 State만 `--state-file`로 실행하고 `--output`의 민감한 결과는 공개 저장소에 커밋하지 않는다. `OPENAI_API_KEY`, `OPENAI_MODEL`, 선택적 `FINAL_ADVICE_OPENAI_MODEL`, 기존 `services/llm_observability.py`, Responses API `store=false`를 재사용한다. 새 의존성/CI 추가는 원칙적으로 하지 않는다.

## 8. 개발 순서 및 수용 기준

| 단계 | 완료 조건 |
|---|---|
| 수락 계약 전환 | 전문 Agent 자체 검증·Collector의 공통 검사 및 기존 Evidence/Reflection 필수 기능 이관; 기존 그래프·검수 상태 소비처를 함께 전환한 뒤 제거 |
| 결과 병합 | 단일/비분기 범위, 후보 비교, 복합 상품·정책, 복수 목표, 복수 시나리오의 독립 결과를 공통 구조로 종합 |
| 상담 판단 | Level 1/2 선택적 판단, 유효 대안 보존, 사용자 적합성·전략·후속 질문·부분 완료 처리 |
| 통합 | 기존 API, Output Guard, Renderer, Dashboard, 저장 참조, Langfuse, 기존 독립 테스트 유지; 골든셋 회귀 및 장애 주입 검증 |

필수 테스트:

- 단일 상품 조회/추천 및 여러 상품 비교는 가짜 시나리오 또는 추가 종합 Agent를 호출하지 않는다.
- 동일 범위의 예금+비상금, 상품+정책, 복수 저축 목표를 결합하되 같은 자금·지원금을 중복 사용하지 않는다.
- 복수 시나리오 내부에 여러 후보가 존재할 때 후보 비교와 시나리오 비교를 함께 제공한다. 하위 추천에서 밀린 유효 후보도 상위 판단에 활용할 수 있다.
- 서로 다른 `baseline_ref`, 기간, 세금 기준, 실제/가정, 옵션을 임의로 비교하거나 합산하지 않는다. 복합 전략의 신규 계산은 Fund 수락 결과가 있어야 한다.
- 구 실행 ID·잘못된 원본 근거·수락 실패 및 의존 작업은 추천/계산에서 제외한다. 유효한 독립 작업과 상세 대안은 보존한다.
- LLM 오류·참조 누락·형식 오류·시간 초과를 주입해 검증 데이터와 화면 출처가 소실되지 않음을 확인한다.
- 필수 작업 누락, 이전 상담 후속 질문, Profile의 입력 확인, 승인 대기, 부분 완료를 구분한다. 재실행은 기존 예산 내 제한하고 검증 우회가 없다.
- 실제 화면에서 요청한 핵심 수치·비교·후보·공식 링크가 표시되며 `selected_for_answer`가 전체 데이터의 표시 필터가 되지 않음을 확인한다.

평가 항목: 구 run 채택/근거 없는 수치/중복 자금/허위 추천 건수, 검증 결과 누락률, 질문 해결률, 상담 품질, p50/p95 지연, 모델 호출 수·토큰, 오류 상태 추적, 기존 기능 회귀. 실측 없이 속도나 정확도 향상을 단정하지 않는다.

### 이전 구현의 검증 기록

기존 통합 패치 문서에는 Final Advice 42개, 통합 노드 33개, 원문 참조/대체 답변 회귀 19개(총 94개) 통과 기록이 있다. 반환 State 재현에서 C 3개/T 9개와 후보 카드 3개가 구성되었다고 기록되어 있으나 테스트 초안 기준이며 실제 외부 API 재호출 검증은 아니었다. 이 기록은 이전 구현의 참고 자료이지 본 목표 설계의 합격을 의미하지 않는다. 새 수락 계약과 계층형 종합을 실제로 구현하고 오프라인·통합·골든셋 및 팀 환경의 DB/LLM/프런트 테스트를 완료해야 한다.
