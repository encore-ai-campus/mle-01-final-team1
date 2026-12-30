# Supervisor Agent 설계 및 실행 명세

| 항목 | 내용 |
|---|---|
| 프로젝트 | 청년 금융 상담 Multi-Agent 시스템 |
| 기준 | 2026-12-18, 7차 안정화 구조 (`structured`) |
| 평가 계약 | `agent_eval.v7_6_stability` / `strict_v7_6_stability` |
| 소스 | `backend/agent/supervisor/` |
| 기준 코드 | main `6b9fb89b697c721f99ce2992bc3a57f507bfcfd8` + v7.4~v7.6 로컬 적용 패치 |

> 현재 동작 명세는 7차 안정화 패치 적용 상태를 기준으로 한다. 공개 계약의 버전 전체를 v7.6으로 변경한 것은 아니다. 실제 등록 업무와 실행 가능 범위는 Registry, Requirements, Recipe, Validator가 결정한다. 원격 main에 모든 로컬 패치가 병합되었다는 의미는 아니다.
>
> 2026-12-23에 Profile의 상담 값 보완 추출(6.2절)과 독립된 추천의 입력 분리(6.6절)를 반영했다. 배경과 검증은 [Supervisor·Profile 연동 개선 보고서](../test_and_fix/261223_Supervisor·Profile_연동_개선보고서.md)에 있다.

## 1. 역할과 설계 원칙

Supervisor는 사용자 요청의 상담 목적을 식별하고, 적합한 템플릿을 선택하여 필요한 정보를 확보한 뒤, 등록된 실행 계약에 따라 전문 Agent를 연결하는 오케스트레이터이다. 금융 계산, 상품·정책 검색, 사용자 정보의 검증·저장, 최종 금융 조언은 각각 담당 Agent에 위임한다.

핵심은 **의미 판단은 LLM, 정보 및 권한 검증과 실행 구조는 서버 알고리즘**으로 분리하는 것이다. 최초 선택 이후 자유형 Planner가 계획을 새로 만들거나 전문 Agent의 작업 방법을 임의로 지정하지 않는다.

| 구성 요소 | 책임 | 권한 경계 |
|---|---|---|
| 최초 Decision Model | 상담 경로, 상위 시나리오 및 개별 템플릿 ID 선택 | 원문 인용, 수치, 메모리 정책, 실행 계획을 생성하지 않음 |
| 정보 추출 LLM | 선택된 템플릿에 필요한 명시 조건, 대상, 원문 범위, 참조 유형 등 구조화 | 선택 변경·추가, 금융 수치 생성, 저장 승인, 신규 실행 계획 금지 |
| Supervisor 알고리즘 | 정보 요구 구성, 원문/범위/권한 검증, 템플릿 확정, 중복 제거, 분기 및 DAG 컴파일 | 전문 검색 전략, 계산 공식, 최종 추천을 대신하지 않음 |
| 통합 Profile Agent | 필수·부가 정보 확보, 사용자 정보 추출·검증·State 반영, 기억 조회와 저장 판단 | 상담 목적이나 전문 업무를 임의 변경하지 않음 |
| Product / Policy Agent | 상품·정책 검색, 공개 사실 및 필요한 개인 자격 검토, 근거 반환 | 다른 분기의 조건 사용, 확인되지 않은 사실 확정 금지 |
| Fund Agent | 확인된 입력과 선행 근거를 이용한 금융 계산 | 자체 검색, 사용자 정보 저장, 최종 전략 선택 금지 |
| Final Advice Agent | 검수된 결과의 개별 해석 및 비교 가능한 대안 종합 | 새 템플릿 선택, 재검색·재계산으로 근거를 만들어내지 않음 |
| Guardrail / Graph | 입력·출력 안전, 실행 계약 검증, Dispatcher 및 Collector | 서비스 범위의 별도 Guardrail 이관은 아직 완료되지 않음 |

등록 ID는 업무 목적을 표현한다. ID가 선택되었다고 해서 필요한 정보가 모두 확보되었거나 실제 상품 가입·정책 수혜·계약 변경이 승인된 것은 아니다.

## 2. 전체 처리 흐름

```mermaid
flowchart TD
    U[사용자 요청 및 인증된 상담 State] --> G[Supervisor 진입 / 기존 상담 상태 확인]
    G --> F{보호된 재개 또는 정확 문법 처리 가능?}
    F -->|가능| N[기존 검증된 처리 경로]
    F -->|신규 의미 판단| D[최초 LLM: route와 ID 선택]
    D --> S[선택 ID 검증 / 선택된 입력 계약 로딩]
    S --> E{추가 의미 정보 추출 필요?}
    E -->|아니오| A[서버가 입력 구성]
    E -->|예| X[두 번째 LLM: 선택된 ID의 입력만 추출]
    X --> A
    A --> B[원문 복원 및 검증 / 업무 포함 관계 / 분기 바인딩]
    B --> L[최종 Route 확정]
    L --> C[Composer: 필수·부가·조건부 정보 요구]
    C --> P{기존 검증 정보만으로 충분?}
    P -->|아니오| R[통합 Profile prepare_context]
    R --> Q{필수 정보 또는 참조 대상 미확정?}
    Q -->|예| ASK[추가 확인 / 안전한 중단]
    ASK -. 검증된 답변으로 재개 .-> G
    Q -->|아니오| K[Locked / Scoped compiler]
    P -->|예| K
    K --> V[검증된 계획 게시]
    N --> V
    V --> W[기존 Graph plan_validator / dispatcher]
    W --> T[전문 Agent 실행 및 검수]
    T --> COL[Collector]
    COL -->|확정된 후속 의존 작업| W
    COL -->|완료 또는 허용된 부분 결과| FA[Final Advice]
    FA --> O[Output Guard / Renderer]
```

위 흐름은 정상 실행의 주요 경로를 나타낸다. `clarify`, 승인 대기, 지원 범위 외 요청, 검증 실패, 일반 설명 등은 전문 Agent DAG 발행 없이 각각의 보호 경로로 종료할 수 있다. 선택과 입력 추출은 별도의 LangGraph 노드가 아니라 동일 Supervisor 노드 안에서 수행된다.

### 2.1 진입 및 기존 상담 보호

`strict_runtime.initial()`은 현재 질문, 진행 중인 계획, 승인 대기, 기존 질문·답변 및 실행 상태를 확인한다. 유효한 기존 계획이나 재개 가능한 선택이 있다면 해당 계약을 재사용한다. 단순히 이전 State가 존재한다는 이유로 새 상담에 이전 금액·조건을 승계하지 않는다.

정확한 독립 계산 문법, 특정 공개정보 조회 문법, 제한된 공개 금리 조회 및 일반 설명 경로는 Decision 호출 없이 처리할 수 있다. 정확한 문법으로 입증되지 않는 의미 판단이 필요한 요청은 선택 전용 모델을 사용한다. 과거 추천 참조가 포함되면 단순 현재 상품 조회로 오인하지 않도록 별도 경계를 적용한다.

### 2.2 Supervisor 모델 호출 상한

| 경로 | 최초 선택 | 정보 추출 | 의미 판단/추출 호출 합계 |
|---|---:|---:|---:|
| 정확 문법 직접 처리 또는 기존 선택 재개 | 0 | 0 | 0 |
| 선택 후 서버만으로 입력 구성 가능 | 1 | 0 | 1 |
| 선택 후 의미 정보 확보 필요 | 1 | 1 | 2 |

두 번째 호출은 추가 템플릿 선택이 아니다. 이미 선택한 ID에 필요한 입력을 확보하는 단계이다. `OpenAIDecision._request()`는 한 selector 실행에 최대 두 번의 API 시도를 허용한다. 이 상한은 전체 상담, Profile 내부 모델, 검색 Agent 내부 모델, Final Advice 및 전체 서비스의 LLM 호출 상한이 아니다. 실행 오류를 자유 Planner 또는 자동 재분류로 복구하지 않는다.

## 3. 최초 Decision — 선택 전용 모델

### 3.1 입력

`planning/semantic/template_input_catalog.py::selection_view()`가 각 등록 템플릿에 대해 다음 항목만 구성한다.

```yaml
id: product_based_calculation
use: 특정 실제 금융상품의 공시 조건으로 이자·만기금·비용 계산
distinguish: 가정 금리 계산, 공개 금리 조회, 기존 계약 유지·해지 전략과 구분
```

최초 요청에는 현재 질문, 제한된 최근 대화, 선택 가능한 템플릿의 `id/use/distinguish`를 전달한다. 활성 상담이 있으면 기존 ID 목록·목적·등록 분기 등 필요한 문맥을 제공한다. 참조 해결 문맥이 존재할 때도 제한적으로 전달한다. 구조화 입력 안내, 전체 Requirements, 실행 Recipe, Agent 연결 및 금융 수치 출력 계약은 포함하지 않는다.

현재 Registry는 54개 ID를 보유한다. `custom`은 제어용 등록 ID이므로 structured 선택 목록에서는 제외하여 53개 ID를 제공한다. 15개 경제적 전략 비교 ID도 동일한 선택 목록에 존재한다. 별도의 상위 분류 모델을 연속 호출하지 않는다.

### 3.2 출력

최초 모델의 wire 응답은 `route`와 `selections` 두 키로 한정한다.

```json
{
  "route": "template",
  "selections": [
    {"template_id": "saving_recommendation"},
    {"template_id": "policy_eligibility"}
  ]
}
```

| Route | 의미 및 처리 경계 |
|---|---|
| `template` | 등록 업무가 명확함. ID 목록을 검증한 후 입력 확보 진행 |
| `resolve_reference` | 이전 대상을 지칭하나 현재 업무 목적의 식별이 어려움. 기존 제한적 회상/명확화 경로 |
| `clarify` | 상담 목적 또는 비교 대안이 모호함. 확인 요청 |
| `adaptive` | 등록된 목적 조합으로 표현하기 어려움. strict 경로에서 자유 Planner 실행 권한을 의미하지 않음 |
| `out_of_scope` | 지원하지 않는 요청으로 분류. 기존 거부/실행 계약 적용 |

`template`에서는 최소 1개, 최대 4개의 고유 ID를 반환한다. 나머지 Route에서는 `selections=[]`이다. 상위 전략 비교 ID는 최대 하나만 선택할 수 있다. 합성 ID(`@` 포함), 내부 분기 ID, 미등록 ID, 원문·입력값·실행계획 필드는 허용하지 않는다.

### 3.3 분류 기준

- 신규 확정 월 예산의 적금 추천과 저축 여력 산정 후의 추천을 구분한다.
- 실제 보유 대출 유지와 조기상환 전략(`loan_repayment`)은 동일 여유자금의 저축·추가상환 배분(`debt_vs_savings`)과 구분한다.
- 공개 가입조건 조회(`product_lookup`)와 개인 가입 가능성 검토(`product_eligibility`)는 별도 업무이다.
- 특정 실제 상품을 이용한 계산(`product_based_calculation`)과 사용자가 지정한 가정 금리 계산(`simple_calculation`)을 구분한다.
- 과거 추천 상품의 현재 정보 조회는 `product_lookup`, 과거 상담의 판단 이유 설명 또는 정정은 `context_correction`이다. 과거 정보를 참조한다는 사실만으로 현재 상담 목적을 바꾸지 않는다.

입력 부족은 `general`을 선택할 근거가 아니다. 전문 목적이 명확하면 해당 ID를 유지하고 후속 정보 요구 단계에서 처리한다. 최초 선택에서 독립 업무가 누락되면 두 번째 모델이 새 ID를 추가해 해결하지 않는다. 이 제약은 분류 정확도 평가와 파인튜닝의 경계를 명확하게 하기 위한 것이다.

## 4. 선택 후 구조화 입력 계약

### 4.1 템플릿별 명세와 실제 소비처

하나의 템플릿 ID는 다음 정의에 연결된다. 물리적으로 모든 정보를 한 파일에 중복 저장하지 않는다.

| 정의 | 원본 / 구현 | 용도 |
|---|---|---|
| 선택 계약 | `template_input_catalog.SPECS`의 `use`, `distinguish` | 최초 Decision |
| 의미 입력 계약 | `SPECS.input_guidance`, `fields`, `domains` | 선택 후 추출 지시 및 엄격 출력 스키마 |
| 금융·프로필 입력 계약 | `planning/tasks/registry.py`, `context/requirements.py`, `planning/scoped_execution.py` | 기존 정보 수집, 동적 필수 여부, 값 및 출처 검증 |
| 업무 구성 계약 | `planning/scenarios/registry.py`, `composition.py`, `template_inclusion.py` | 분기, 포함 관계 및 중복 검증 |
| 실행 계약 | `planning/tasks/recipes/`, `compiler.py`, locked/scoped runtime | 실제 전문 Agent 작업과 의존성 |

전체 명세는 `extraction_view()`에서 확인할 수 있다. 운영 모델에는 `extraction_model_view()`로 선택된 템플릿의 입력 안내와 실제 추출 필드만 전달한다. 기존 금융 수치 및 Profile 요구 필드 목록은 서버 내부 수집 계약으로 관리한다. 전체 카탈로그를 두 번째 모델에 다시 보내지 않으며, 이미 `source_units`로 제공한 현재 원문을 중복 전송하지 않는다.

### 4.2 두 번째 모델의 입력과 출력

입력은 `locked_route`, `source_units`, `selected_templates` 및 필요한 경우 `line_break_after`, 활성 상담 문맥과 최근 대화로 구성한다. 출력 스키마는 확정된 ID를 키로 하는 `slots` 객체에 한정한다. 복수 업무일 때는 업무별 연속 원문 범위(`scope`)를 요구하며, 단일 업무의 범위는 서버가 전체 현재 질문으로 확정한다.

| 필드 | 의미 |
|---|---|
| `slots[template_id].scope` | 복수 업무에서 해당 목적 및 조건이 포함된 연속 원문 범위 |
| `constraints` | 명시한 필수(`required`), 선호(`preferred`), 제외(`excluded`) 조건의 원문 근거 |
| `reference` | 현재 보유 계약, 활성 상담, 별도 과거 상담 등의 참조 유형과 원문 근거 |
| `info` | 해당 ID의 `fields`에 선언된 카탈로그 의미 정보만 포함 |
| `excluded_agents` | 전문 업무 전체를 명시적으로 제외하는 근거 |
| `memory_opt_out`, `memory_storage_opt_out` | 명시적인 기억 사용 또는 저장 금지 원문 근거 |
| `consultation_reality`, `reality_evidence` | 실제/가상/미확정 상담 분류와 근거; 승인 정보가 아님 |
| `continuity` | 활성 상담이 있을 때만 기존 상담 관계와 근거 |
| root `reference` | `resolve_reference` Route에서만 사용하는 참조 범위 |

`info`의 허용 필드는 템플릿마다 다르다. `targets`(현재 질문에 직접 명시된 상품·정책명과 명시 기관), `product_types`, `institution_name`, `aspects`, `requested_limit` 중 실제 소비하는 필드만 반환하도록 구성한다. `requested_limit=0`, 빈 배열·문자열은 미지정을 의미한다. 금융 수치의 실제 0원과 혼동하지 않는다. 서버 내부에서는 기존 호환 구조로 정규화하되 모델의 허용 범위를 확대하지 않는다.

사용자 금액·기간·소득·부채·세율 등은 기존 원문 파서, scoped 입력 검증 및 Profile의 구조화 입력 처리로 확보한다. 공시 금리·정책 지급조건은 실제 검색 결과에서 확보한다. 추출 모델이 이를 추정하여 출력하거나 카탈로그 ID, 계약 ID, 검색어, 금융 답변, 저장 권한을 만들어내지 않는다.

### 4.3 원문 기반 검증

`Source`는 원문에서 공백으로 구분된 연속 구간을 인덱스로 관리한다. 인덱스는 0부터 시작하며 `start`와 `end` 양쪽을 포함한다. 모델은 원문을 다시 작성하지 않고 범위를 반환한다.

예를 들어 `월세로 계속 살 경우에만 청년 주거비 지원 정책을 찾아줘.`를 다음과 같이 표현할 수 있다.

```text
0 월세로    1 계속    2 살      3 경우에만
4 청년      5 주거비  6 지원    7 정책을    8 찾아줘.
```

```json
{"start": 0, "end": 8}
```

서버는 원래 문자열의 실제 시작·끝 위치를 사용해 원문을 복원한다. 필요한 경우 줄바꿈 정보도 전달한다. 존재하지 않는 인덱스, 역순 범위, 업무 scope 밖의 제약·참조는 거부한다. 선택적 근거가 없으면 `{"start": -1, "end": -1}`를 사용한다. 상품명 및 기관명은 조사 등을 제외한 실제 원문 표기인지 별도로 확인한다.

복수 업무의 원문 범위는 공통 전제를 공유할 수 있으나, 다른 대안의 금액·기간·대상을 혼용해서는 안 된다. 시나리오의 추가 조회는 적용 조건과 요청 전체가 같은 원문 범위에서 확인되어야 한다. 구간이 유효하다는 사실은 의미적 추출이 항상 정확하다는 보장이 아니므로 최종 기존 계약 검증을 유지한다.

### 4.4 추가 추출 호출 생략

정확한 직접 처리 경로 외에도, 최초 선택 후 서버만으로 입력 계약을 확정할 수 있는 경우 추출을 생략한다.

- 활성 상담 및 별도의 참조 해결 문맥이 없는 비실행 Route(`clarify`, `adaptive`, `out_of_scope`). `resolve_reference`는 참조 확보가 필요하므로 여기에 포함하지 않는다.
- 단일 등록 계산 또는 공개 사실 조회가 해당 ID의 정확 문법 파서와 일치하고 과거 참조가 없는 경우.
- 단일 `product_lookup` 또는 `policy_lookup`이 완전한 최근 추천 공개 조회 문법과 일치하는 경우(`exact_historical_lookup`). 예: `지난번 추천한 적금의 가입조건을 다시 알려줘.`

활성 상담, 여러 독립 업무, 모호한 대상, 복합 참조, 개인 자격 판단 또는 다른 조건 해석이 필요한 경우는 보수적으로 추출을 수행한다. 생략은 필요 정보가 없는 것으로 가정하거나 검증을 건너뛰는 의미가 아니다.

## 5. 템플릿 레지스트리 및 시나리오 구성

### 5.1 등록 템플릿

아래 목록은 현재 `SPECS`와 연결된 54개 등록 ID이다. 문서의 업무 분류는 읽기 편하도록 묶은 것이며 모델의 선택 후보를 계층별로 제한하는 런타임 분류 체계가 아니다. 구체적인 필수 입력과 실행 범위는 소스의 등록 계약을 따른다.

**상담 및 제어 (4개)**

| ID | 사용 목적 |
|---|---|
| `general` | 등록된 전문 금융 업무가 없는 개념 설명 |
| `context_correction` | 이전 답변의 판단 이유·근거 설명 또는 기존 상담 내용 정정 |
| `profile_update` | 사용자 프로필의 영구 등록·변경을 명시 요청 |
| `custom` | 등록 목적 조합으로 분류할 수 없는 정상 금융 문의 |

**공개 정보 조회·검색 (9개)**

| ID | 사용 목적 |
|---|---|
| `public_rate` | 개인화 없이 공개 예금·적금 금리 정보 조회 |
| `product_facts_lookup` | 명시적으로 인용한 상품명과 특정 공개 항목 조회 |
| `policy_facts_lookup` | 명시적으로 인용한 정책명과 특정 공개 항목 조회 |
| `product_lookup` | 특정 상품 또는 이전 추천 상품의 이름·현재 공개정보 조회 |
| `product_search` | 개인화 없이 유형·조건에 맞는 공개 상품 목록 탐색 |
| `institution_products` | 지정 금융기관의 공개 상품 목록 조회 |
| `policy_lookup` | 특정 정책 또는 이전 추천 정책의 공개 정보 조회 |
| `policy_search` | 개인화 없이 주제에 맞는 공개 정책 목록 검색 |
| `info_compare` | 명시 상품·정책 또는 이전 추천 대상의 공개 사실 비교 |

**맞춤 추천·자격 및 연계 계산 (9개)**

| ID | 사용 목적 |
|---|---|
| `saving_recommendation` | 신규 월 납입 적금의 개인화 추천 |
| `savings_capacity_planning` | 지속 가능한 월 저축 여력 및 납입 범위 상담 |
| `deposit_allocation` | 목돈 예금 운용 및 비상금 분리 상담 |
| `product_eligibility` | 특정 금융상품에 본인이 가입 가능한지 검토 |
| `loan_eligibility` | 실제 대출 탐색 및 개인 대출 자격·필요액 상담 |
| `product_based_calculation` | 특정 실제 금융상품의 공시 조건으로 이자·만기금·비용 계산 |
| `policy_eligibility` | 개인 상황에 맞는 청년 정책 후보 및 수혜 자격 탐색 |
| `policy_benefit_projection` | 정책 지원·매칭·이자 보조가 재무 목표에 미치는 조건부 효과 계산 |
| `policy_portfolio` | 여러 지원정책을 함께 활용할 자격·중복수혜 검토 |

**상호보완 및 목표 계획 (4개)**

| ID | 사용 목적 |
|---|---|
| `product_policy_combination` | 기존 상품·정책 병행 활용 상담 유형 |
| `maintain_and_add` | 기존 금융계약을 유지하고 별도 신규 예산으로 추가 가입 |
| `financial_goal` | 단일 목표 금액 달성 가능성·월 납입액·달성기간 계획 |
| `multi_goal_planning` | 독립적인 여러 저축 목표의 예산 배분 로드맵 |

**경제적 전략 비교 (15개)**

| ID | 사용 목적 |
|---|---|
| `contract_switch` | 기존 적금 유지와 중도해지 후 전환의 전략 비교 |
| `deposit_switch` | 기존 예금 유지와 해지 후 재예치 전략 비교(현재 안내만 제공, 5.2절) |
| `policy_switch` | 기존 금융계약 유지와 정책금융 전환 비교(현재 안내만 제공, 5.2절) |
| `loan_repayment` | 기존 대출의 원래 상환 유지와 조기상환 중 전략 선택 |
| `loan_refinance` | 기존 대출 유지와 새 대출로 대환 비교 |
| `debt_vs_savings` | 월 여유자금을 기존 부채 상환 또는 저축에 배정할 전략 비교 |
| `liquidity_crisis` | 긴급하게 필요한 유동자금을 마련할 대안 비교 |
| `contract_maturity` | 기존 계약 만기 이후 수령자금의 보관·재운용 전략(현재 안내만 제공, 5.2절) |
| `budget_reallocation` | 소득·지출 변화에 따른 기존 계약 유지·조정 및 예산 재배분 비교 |
| `fixed_rate_comparison` | 동일 납입·예치 조건의 두 지정 금리 결과 비교 |
| `goal_debt_allocation` | 하나의 순저축 목표와 기존 부채 추가상환 간 예산 비중 비교 |
| `goal_funding_comparison` | 실제 지출 목적의 목표자금 자기자금 조달 vs 부족분 대출 비교 |
| `savings_plan_comparison` | 둘 이상의 월 납입액·기간·저축 방식 대안 비교 |
| `housing_cost_comparison` | 월세 유지와 전세 전환의 주거비·현금 비교 |
| `multi_contract_reallocation` | 복수 기존 계약의 유지·해지 조합 및 운용안 비교 |

**독립 금융 계산 (13개)**

| ID | 사용 목적 |
|---|---|
| `simple_calculation` | 사용자 지정 가정 금리로 적금·예금 이자/만기금 계산 |
| `savings_principal` | 이자 없이 단일 월 납입 저축의 원금 계산 |
| `deposit_allocation_calculation` | 전체 보유금에서 비상금을 분리하는 산술 계산 |
| `loan_payment_calculation` | 가정 대출의 월 상환액·상환 일정 계산 |
| `cashflow_calculation` | 명시한 월 수입과 지출의 단순 산술 현금흐름 |
| `net_worth_calculation` | 현재 총자산과 총부채의 차이 계산 |
| `debt_burden_calculation` | 월 실수령액 대비 월 부채상환 비율 산술 계산 |
| `housing_gap_calculation` | 전세보증금과 자기자금 차액 산술 계산 |
| `goal_gap_calculation` | 목표금액과 현재 목표용 자금의 부족액 산술 계산 |
| `existing_contract_projection` | 기존 단일 계약의 약정 만기 수령액 또는 확인된 해지 정산 계산 |
| `loan_prepayment_calculation` | 정해진 즉시 상환액을 적용한 기존 대출의 수치 결과 계산 |
| `loan_capacity_calculation` | 가정 월 상환 예산으로 대출 원금 역산 |
| `asset_projection` | 현재 자산·부채·현금흐름의 미래 전망 |

### 5.2 상위 시나리오와 내부 업무

시나리오 등록부에는 19개 구성 정의가 있으며, 경제적 대안 비교 15개, 로드맵 2개, 상호보완 2개로 구성된다. 상호보완 업무와 다중 목표는 반드시 경제적 대안 분기를 만드는 것은 아니다. 여러 상품 후보를 서로 다른 경제적 시나리오로 취급하지 않는다.

| 상위 ID | 분기 | 실행 정책 |
|---|---|---|
| `contract_switch` | `keep`, `switch` | native |
| `deposit_switch`, `policy_switch` | `keep`, `switch` | binding_required |
| `loan_repayment`, `loan_refinance`, `debt_vs_savings` | `baseline`, `alternative` | native |
| `liquidity_crisis`, `budget_reallocation` | `baseline`, `alternative` | native |
| `contract_maturity` | `baseline`, `alternative` | binding_required |
| `fixed_rate_comparison` | `rate_a`, `rate_b` | native |
| `goal_debt_allocation` | `saving_first`, `balanced`, `repay_first` | scoped |
| `goal_funding_comparison` | `self_funded`, `loan_gap` | scoped |
| `savings_plan_comparison` | `plan_a`, `plan_b` | scoped |
| `housing_cost_comparison` | `rent`, `jeonse` | scoped |
| `multi_contract_reallocation` | `allocation_a`, `allocation_b` | scoped |
| `financial_goal`, `multi_goal_planning` | 분기 없음(로드맵) | native |
| `product_policy_combination`, `maintain_and_add` | 분기 없음(상호보완) | native |

`binding_required`는 분기 정의는 있지만 기존 계약의 실제 조건과 정산액을 검증된 값으로 연결할 수 없어 실행하지 않는 업무이다. 선택되면 계약 조건을 묻기 전에 지원하지 않는 비교임을 알리고, `UNBOUND_ALTERNATIVES`의 가능한 대안과 함께 원하는 내용을 한 문장으로 다시 묻는다. 연결 기능이 구현되면 이 목록에서 제거한다.

내부 업무는 `composition.CORE` 또는 기존 scoped compiler에서 정의한다. `CORE`는 기본·조건부 작업, 작업 ID, 의존성을 보유한다. 조건부 작업은 실제 확인된 계약 이름 등 정해진 조건에서만 추가한다. `OPTIONS`는 각 분기에 추가할 수 있는 등록된 공개 조회·검색 업무의 허용 목록이다. 모든 전략에서 임의의 추가 업무를 허용하는 것이 아니다.

예를 들어 기존 적금 유지와 해지 후 전환(`contract_switch`)을 비교할 때, 두 대안의 기본 계산 및 교체 후보 검색은 서버의 구성 정의에 따라 실행한다. 모델이 해당 작업을 반복 선택하거나 새로운 분기를 작성하지 않는다. 월세/전세 비교에 정책 조회를 추가로 요청하면 최초 선택에서 `housing_cost_comparison`과 `policy_search`를 반환할 수 있고, 이후 서버가 원문 조건과 허용 목록으로 적합한 분기를 확정한다.

`semantic_reuse`와 `scenario_options`는 이미 선택된 추가 업무를 등록 분기와 사용자 원문에 바인딩한다. 분기 근거가 유일하지 않거나 허용되지 않는 조합이면 명확화 또는 차단한다. 현재 신규 추가 템플릿을 선택하기 위한 두 번째 Decision은 없다. 동일 ID의 여러 분기 반복 선택 및 여러 상위 전략의 임의 결합은 지원하지 않는다.

추가 업무의 작업 ID는 서버 전용 접두사 `scenario_extra_`로 시작한다. 어떤 계산도 의존하지 않는 추가 공개 조회가 실패하거나 결과가 없으면 `composition.optional_task_ids()`로 구분하여, 완료된 전략 비교는 유지하고 확인하지 못한 조회만 안내한다.

### 5.3 업무 포함 관계와 중복 제거

최초 모델의 중복 선택을 그대로 독립 작업으로 컴파일하지 않는다. 단, 제거하려는 업무가 실제 상위 Recipe에 포함되며 동일 또는 검증된 종속 원문 범위이고, 제약과 참조·기억 정책·입력 범위가 충돌하지 않아야 한다.

| 상위 업무 | 포함될 수 있는 업무 | 적용 조건 |
|---|---|---|
| `maintain_and_add` | `saving_recommendation` | 동일 scope의 기존 계약 유지 및 추가 예산 추천 업무 |
| `loan_repayment` | `loan_prepayment_calculation` | 동일 scope의 등록된 조기상환 기본 업무 |
| `savings_capacity_planning` | `saving_recommendation` | 동일/연속 범위에서 여력 산정과 그 범위의 적금 추천이 명백히 연결됨; 추천 기능 활성화 |
| 시나리오의 기본 교체 후보 검색 | `product_search` | 기본 검색과 동일한 것으로 기존 포함 관계에서 증명된 범위 |

`savings_capacity_planning`의 경우 `recommend_savings`로 이어지는 기존 `info.product_types=["savings"]`를 활성화하여 Fund의 저축 여력 산정 이후 Product 검색이 수행되도록 한다. 별도의 예산, 제약, 참조, 독립 추천 목적이 존재하면 자동으로 합치지 않는다. 포함 관계는 등록된 관계에 대한 보수적 증명이며 모든 자연어의 중복을 해결하는 범용 알고리즘이 아니다.

특히 `policy_benefit_projection`에서 지정 정책의 공개 사실을 확인하는 `facts` 모드는 개인별 신청 가능 여부를 검토하는 `recommendations` 모드와 다르다. 별도 `policy_eligibility`가 함께 선택되면 개인 자격 검토가 누락되지 않도록 보존하고 `personal_eligibility_not_proven_by_fact_lookup` 사유를 기록한다. 실제 전문 Agent의 개인 자격 검토 계약이 충족된 것이 확인되기 전에는 제거하지 않는다.

## 6. 정보 요구 구성과 통합 Profile 연동

### 6.1 정보 확보 책임

최종 선택이 확정되면 Composer가 등록 `Requirement(field, label, kind, stage, required, source)`와 관련 `reads`를 이용해 사용자에게 필요한 정보를 구성한다. 정보 요구는 `(scope, field)` 기준으로 관리하며 `consumers`로 실제 소비 업무를 표시한다. 인증된 영속 프로필은 `authenticated_profile`, 상담용 값은 `template:<id>` 및 기존 범위별 계약을 사용한다.

| 정보 유형 | 처리 |
|---|---|
| 필수 정보 | 해당 입력을 소비하는 업무 단계에 필요한 경우 확보. 누락 시 검증된 확인 질문 또는 실행 보류 |
| 부가 정보 | 확인된 경우에만 해당 업무의 적합성·설명 보강. 불필요한 반복 질문 금지 |
| 조건부/근거 정보 | 양의 대출 부족액, 비교 모드 등의 조건에 따라 요구. 실제 공시값·약관은 전문 Agent 근거에서 확보 |

동적 요구 사항은 `context/requirements.py` 및 `scoped_execution.requested_fields()`에서 관리한다. 예를 들어 전세대출 자격 문의에는 보증금·자기자금을 항상 필수로 요구하지 않으며, 부족액 계산이 요청되면 해당 값이 필요하다. 확정 예치 원금이 제시되면 전체 보유자금과 비상금에 대한 불필요한 질문을 줄인다. 원금만 비교하는 저축안에는 금리·복리·세율을 강제하지 않는다.

현재 원문에서 직접 검증한 입력이나 기존 검증 답변으로 충분한 독립 계산은 불필요한 Profile 호출을 생략할 수 있다. 일반 전문 상담의 필수·부가·기억 요구는 통합 Profile에 전달한다. 미확인 금액을 0원으로, 불명확한 동의를 `true`로 대체하지 않는다.

### 6.2 `prepare_context` 전달 계약

Supervisor 내부의 `context.resolve.v1` 요청은 `context/profile/profile_contract.py::prepare_request()`에 의해 기존 `profile.prepare_context.v1` wire로 변환된다. 인증된 서버 포트를 사용하며 새 공개 스키마를 만들지 않는다.

| 구분 | 주요 필드 |
|---|---|
| 식별 | `contract_version`, `operation`, `request_id`, `consultation_id`, `turn_id` |
| 상담 목적 | `template_ids`, `consultation_purpose`, `objectives`, `user_query`, `latest_user_message` |
| 요구 정보 | `required_fields`, `optional_fields`, `conditional_fields`, `known_information`, `validated_answers`, `allow_user_question` |
| 기억 조회 | `memory_policy`, `memory_required`, `memory_purpose`, `memory_scopes`, `allow_long_term_memory` |
| Profile 반환 | 요청 식별 및 버전, `status`, `resolved_information`, `missing_information`, `pending_questions`, `memory_context`, `profile_updates` |

`decode_response()` 및 `resolver.validate_response()`는 요청 ID, field/scope, 출처, 값, 원문 또는 검증 답변, 질문 범위, 저장 결과를 검사한다. 허용 상태는 `ready`, `ready_with_gaps`, `waiting_for_user`, `failed`이다. 결과가 실패했거나 필수 입력이 미확정인 경우 이를 정상 입력으로 변환하지 않는다. 부가 정보만 누락된 경우 불필요한 재질문을 하지 않는다.

상담용 필수 금액·기간은 Profile의 규칙 추출이 먼저 처리한다. 규칙이 놓친 항목이 있고 원문에 쓰이지 않은 금액·기간 표현이 있으면 `profile/scoped_extraction.py`가 모델을 최대 1회 호출한다. 모델은 원문 표현을 항목에 연결하기만 하고, 숫자는 서버가 해석한다. 연결을 확인할 수 없으면 값을 채우지 않고 확인 질문으로 남긴다. 이 호출은 Profile 내부 호출이며 2.2절의 Supervisor 호출 상한에 포함되지 않는다.

Profile의 확인 질문은 기존 `pending_input`으로 검증해 발행한다. 항목의 한글 이름과 선택지는 `consultation/field_labels.py`에서 관리하며, 한 번에 받는 답변 수는 등록 템플릿의 최대 입력 수(`MAX_USER_INPUTS`)를 따른다. 질문에 대한 검증된 답변이 동일 상담에 해당하면 `prepared_resume`의 기존 선택을 재사용할 수 있다. 서로 다른 업무의 동일 이름 필드를 하나의 값으로 섞거나, 저장 확인 영수증 없이 기존 영속 Profile을 덮어쓰지 않는다.

### 6.3 단기 상담 문맥과 장기 기억

Supervisor는 상담 목적, 선택 ID, 실행 계획 및 제어 문맥을 관리한다. 통합 Profile은 사용자 정보 추출·검증·해석, State 반영과 장기 기억 조회·저장 판단을 관리한다. Supervisor가 별도 Memory Agent의 독립 검색 전략을 지시하지 않는다.

활성 상담의 `active_consultation_v1`은 인증된 세션의 기존 목적·ID·분기·제한된 정보 출처를 제공한다. 후속 질문 관계는 아래와 같이 검증한다.

| 관계 | 의미 |
|---|---|
| `new` | 신규 목적 또는 별도 상담. 기존 상담의 금융값 자동 승계 금지 |
| `continue`, `revise` | 기존 업무의 계속 진행 또는 조건 수정. 동일 ID 유지 |
| `extend` | 기존 업무 유지 및 독립 업무 추가. 기존 ID 전체와 추가 ID 필요 |
| `select_scenario` | 실제 기존 상담의 등록 대안 선택. 보호된 기존 경로 |
| `clarify` | 상담·대안 참조가 불명확하여 추가 확인 |

활성 상담에서 검증된 이전 값을 사용할 수 있는 범위는 기존 세션 계약에 한정된다. 과거 Advice가 존재한다는 이유로 금융 수치나 시나리오를 그대로 재실행하지 않는다. 모호한 대안·순번 또는 지원하지 않는 복합 분기 재개는 확인이나 중단 경로를 사용한다.

**범위 검증 업무의 재개:** `contract_switch`, `maintain_and_add`, `multi_goal_planning`은 완결된 사용자 진술 하나를 근거로 실행된다. 추가 질문에 답하면 `completed_statement.resume()`이 원 질문 뒤에 서버의 항목 이름과 답변을 붙여 진술을 완성하고, 기존 게이트가 이를 그대로 검증한다. 원문에서 확인한 값은 원문 인용을 유지한다. 납입액·기간·원금이 서로 맞지 않으면 계산하지 않고 `intended_subject`로 조건 전체를 한 번 더 묻는다. 다시 받은 진술은 이전 조건을 대체하며 `target_restatement` 표시로 같은 상담의 답변인지 확인한다.

**분기별 질문:** 분기 작업에서 부족한 값은 질문에 전략 이름을 붙여 묻는다. 답변은 질문 ID로 해당 분기에만 연결한다. 자연어 답변은 전략 이름이 함께 있고 값이 하나로 정해질 때만 연결하고(`consultation/branch_answers.py`), 그 밖에는 다시 묻는다.

### 6.4 과거 상담 참조 및 메모리 정책

정보 추출 단계에서 의미적인 참조 유형을 선택하면 서버가 `memory_policy`와 원문 참조를 구성한다. 현재 보유 계약을 언급했다고 장기 기억 조회가 필요한 것으로 해석하지 않는다.

| `reference.kind` | 처리 |
|---|---|
| `none` | 명시적 참조 없음. 기존 템플릿의 요구 정책을 적용 |
| `current_contract` | 현재 보유 계약의 조건은 현재 질문/계약 확인 경로에서 처리 |
| `active_consultation` | 현재 상담 문맥과 기존 인증 State 사용 |
| `historical_required` | 명시적으로 필요한 과거 상담 대상 확인. `required` |
| `historical_optional` | 과거 상담 언급을 보조적으로 사용. `if_relevant` |

실제 장기 기억 사용에는 명시적 근거, scope별 정책, 인증 및 사용 금지 여부 검증이 필요하다. 읽기 허용과 저장 허용을 구분한다. `context_correction`처럼 기존 템플릿 자체의 참조 요구가 있는 경우도 기존 계약을 유지한다.

```mermaid
sequenceDiagram
    participant S as Supervisor
    participant P as 통합 Profile
    participant M as 인증된 기억 조회
    participant A as Product / Policy
    S->>P: prepare_context (memory_scopes + include_reference_targets)
    P->>M: 허용된 과거 추천 대상 조회
    M-->>P: 추천 기록 및 구조화 식별 정보
    P-->>S: memory_context + reference_targets
    S->>S: 출처·권한·카테고리·식별자 검증
    S->>A: 검증된 ID로 현재 공개정보 재조회 작업 발행
    A-->>S: 현재 조회 결과 (기존 Graph / Collector 경유)
```

`reference_targets`는 `candidate_id`, `name`, `institution_name`, `agent`, `category`, `source_ref`를 포함하는 과거 추천의 식별 계약이다. `historical.py`와 `history_reference.py`는 Profile과 Supervisor 양쪽에 공통으로 적용되는 최근 추천 식별 규칙을 제공한다. 예를 들어 `지난번 추천한 적금의 가입조건을 다시 알려줘`는 실제 원문을 변경하지 않고 최근 적금 추천 참조로 해석할 수 있다.

Profile은 인증된 기록에서 검증된 추천 식별자를 반환한다. Supervisor는 출처가 허용된 `recommendation` 기록에 연결되는지, 타입과 카테고리가 일치하는지, 기억 사용 권한 및 범위가 유효한지 확인한다. 이름을 현재 질문에서 추정하거나 순번으로 대상을 임의 선택하지 않는다. `historical_runtime`은 검증된 ID를 현재 카탈로그 조회 작업에 연결한다. 과거 금리·지원금·자격·계약 상태를 현재 조건으로 확정하지 않는다.

기억 조회가 실패하거나 여러 대상 중 하나를 식별할 수 없는 경우 현재 이름을 다시 확인하는 등 기존 명확화 경로를 사용한다. 특정 날짜·순번·제외·모호한 복합 대안은 최근 추천의 자동 조회 대상으로 넓히지 않는다. 실제 과거 추천과 현재의 신규 후보 비교는 서로 다른 조회 범위로 관리한다.

### 6.5 정보 저장과 동의

상담의 실제/가상/미확정 여부(`consultation_reality`)와 명시적인 기억 사용·저장 금지 근거를 구분한다. 기존 저장 판단용 `consultation_kind`, `consultation_purpose`, `is_hypothetical` 등 메타데이터 전달 계약을 유지한다. 이러한 정보는 승인 자체가 아니다. 실제 영속 저장 및 변경은 통합 Profile과 상위 인증·저장 정책의 책임이다. 가상 수치와 검증되지 않은 추론을 실제 사용자 정보로 저장하지 않는다.

### 6.6 독립된 추천의 입력 분리

`consultation_context['facts']`는 필드마다 값을 하나만 보관한다. 한 질문에서 적금 12개월과 예금 6개월을 함께 추천받는 경우처럼 여러 업무가 같은 필드를 쓰면, 서버 전용 기록 `consultation_context['template_inputs_v1']`에 업무별로 나누어 보관한다. Supervisor만 이 기록을 만들고 다른 노드는 읽기만 한다.

| 필드 | 내용 |
|---|---|
| `version`, `consultation_id` | 기록 버전과 소유 상담. 다른 상담의 값은 재사용하지 않음 |
| `scopes` | `template:<id>`별 원문(`quote`)과 검증된 값(`facts`) |
| `questions` | 여러 업무가 공유하는 필드의 질문 ID와 해당 업무 |
| `tasks` | 발행한 작업 ID와 해당 업무 |

**적용 조건:** 다음을 모두 만족할 때만 분리한다. 그 밖의 필드 충돌은 `LOCKED_DISTINCT_SCOPE_BINDING_UNSUPPORTED` 등 기존 경로로 보류한다.

- `saving_recommendation`과 `deposit_allocation`을 함께 선택했다. 정책 업무는 추가할 수 있다.
- 시나리오, 분기, 과거 참조가 없다.
- 두 추천의 원문 구간이 질문에 각각 한 번만 나오고 서로 겹치지 않는다.

**전달 규칙:** 모든 발행 작업은 업무 하나에 연결된다. 후보별 계산 작업은 `candidate_source_task_id`의 연결을 따른다. 각 작업은 해당 업무의 값과 원문, 그리고 질문에서 밝힌 나이·지역 같은 기본 정보만 받는다. 연결이 없는 작업에는 금융 값을 전달하지 않는다.

**추가 질문:** 공유 필드가 여러 업무에서 비어 있으면 업무 이름을 붙여 한 번에 하나씩 묻는다. 답변은 질문 ID로 해당 업무에 연결하며, 이미 확인한 값은 상담 재개 후에도 유지한다.

## 7. 실행 계획 및 전문 Agent 연결

### 7.1 템플릿 기반 계획 컴파일

`native_runtime.enter()`는 확정 선택과 Profile에서 검증된 정보를 사용해 `locked_runtime.compile_selection()` 및 필요한 scoped compiler를 호출한다. Registry/Recipe의 작업 목적, 조건, 의존성을 `TaskDraft` 형태로 구성한다. LLM이 작성한 자유형 DAG는 사용하지 않는다.

계획은 각 작업의 `task_id`, `agent`, `objective`, `depends_on`, `scenario_id` 및 필요할 때 `search_spec`, `candidate_source_task_id`를 포함한다. 기본 및 조건부 업무, 제외된 업무와 해당 의존 작업의 처리도 등록 규칙에 따른다. 필수 업무를 제외하거나 입력 scope를 안전하게 분리할 수 없는 경우 해당 실행을 보류한다. 독립된 적금·예금 추천의 입력 분리는 6.6절을 따른다.

상위 LangGraph의 `plan_validator`가 실제 계획을 검증한 뒤 `dispatcher`가 의존 작업을 wave 단위로 준비한다. `task_runner`에서 전문 Agent를 실행하고 `collector` 및 검수 경로에서 현재 결과의 ID, revision, 분기, 근거 등을 확인한다. 선행 결과가 필요한 Fund 작업과 검증된 후보별 fan-out은 등록된 의존성에 따라 진행되며, 이 과정에서 Supervisor가 템플릿을 새로 고르지 않는다. 상위 Graph의 기존 보호·복구 경로가 존재하더라도 새 자유 Planner를 사용하는 구조는 아니다.

등록 레시피의 기본 제한은 작업 12개, 경제적 분기 3개, 추천 검색당 후보 3개, 각 검색 Agent의 후보 합계 최대 6개이다. 후보별 Fund 확장도 작업 예산에 포함된다. 실제 실행에서는 상위 Graph 및 요청별 예산의 더 엄격한 제한을 적용한다. 입력이 불충분하거나 검증되지 않은 작업을 제한 안에 맞추기 위해 임의로 실행하지 않는다.

### 7.2 전문 Agent 명령의 범위

Supervisor는 **무엇을 확인하거나 계산할지**와 검증된 제약을 전달하고, **어떻게 검색하고 판단하거나 계산할지**는 담당 Agent에 위임한다.

- Product/Policy에는 업무 목적, 명시 대상, 조건, 제외, 필요한 공개 항목과 확인 근거를 전달한다. 검색 내부 Planner, 검색어, 벡터·키워드 전략, 후보 재랭킹은 전문 Agent의 영역이다.
- `facts`는 지정 사실 조회, `recommendations`는 후보 검색 및 적합성 검토, 지원되는 `mixed`는 해당 검색 계약에 따른 조합이다. 공개 조회를 개인 가입·수혜 가능성 확정으로 해석하지 않는다.
- 사용자 명시 정렬 기준과 확정 기간은 기존 규칙으로 보존한다. 단순히 금리가 높다고 했다는 이유로 기본금리·최고금리 중 하나를 강제하지 않는다. 이 경우 정렬은 상품 검색 Planner가 정하며, '금리가 제일 높은' 예금·적금 질문은 최고금리 → 기본금리 순이다([Financial_Product_Agent_설계안.md](Financial_Product_Agent_설계안.md) 금리 기준).
- Fund에는 검증된 금융 입력과 선행 결과 및 계산 목적을 전달한다. 정확한 좁은 계산·scoped 계약에서는 서버가 등록 도구 및 입력 연결을 고정할 수 있으나 금융 공식의 실행 및 결과 검증은 Fund와 기존 검수 계약의 책임이다.

### 7.3 Scoped Fund 계약

`planning/scoped_execution.py::SUPPORTED`에 등록된 9개 업무(5개 전략 및 4개 단일 계산)는 분기별 검증된 스칼라 입력으로 결정론적 작업을 발행한다.

| 템플릿 | 핵심 입력 및 조건 |
|---|---|
| `savings_plan_comparison` | A/B 납입액·기간. 이자 비교일 때 각 금리 및 필요한 공통 이자방식·납입시점·세율 |
| `housing_cost_comparison` | 공통 기간 및 가용현금, 월세/전세의 각각 보증금·비용. 양의 전세 부족액에만 대출 조건 필요. 현행 고정금리 만기일시 가정 |
| `multi_contract_reallocation` | 두 계약의 유지 종료값·순환급금·월 납입액, 두 운용안의 유지/해지, 공통 예산·기간 |
| `goal_debt_allocation` | 순저축 목표·공통 월 여유예산·기존 대출 조건. 저축 우선/중간/상환 우선의 등록 비교 비율; 실제 최적 비율이나 계약 변경 승인 아님 |
| `goal_funding_comparison` | 실제 지출 목표·초기자금·월예산·공통 기한, 부족분 조달 시 필요한 가정 대출 조건. 대출금은 순저축액이 아님 |
| `existing_contract_projection` | 기존 단일 계약의 약정 만기 또는 확인된 해지 정산금과 비용 |
| `loan_prepayment_calculation` | 잔여 원금·금리·상환방식·기간·추가상환액 및 수수료 |
| `loan_capacity_calculation` | 월 상환예산·가정 금리·기간·상환방식·계산 상한. 실제 승인 한도 아님 |
| `asset_projection` | 자산·가용현금·부채·월 현금흐름·전망기간 및 허용된 가정. 모든 부채/신규 거래 이벤트를 지원하지는 않음 |

기존 `scoped_<family>_<field>` 필드와 조건별 요구사항을 사용하며, `consultation_context.supervisor_scoped_execution_v1`의 manifest 및 작업 digest를 통해 등록된 분기·도구·입력과 연결한다. Dispatcher의 재컴파일 검증, `agent/contracts/scoped_fund.py`의 공통 Fund 호출 계약, 입력 투영, `verify_fund_output`의 결과 대조와 Review 검증을 유지한다. digest는 무결성 확인이지 자체 인증 수단이 아니다. 다른 분기의 금액이나 전체 프로필을 고정 계산 입력으로 섞지 않는다.

### 7.4 Final Advice 전달

Collector는 현재 실행에서 검수된 전문 Agent 결과를 보존한다. `workflow_report.advice_template_bindings` 또는 검증된 native layout을 사용해 개별 업무 및 시나리오의 결과를 연결한다. Final Advice는 해당 범위의 결과를 먼저 해석하고 비교 가능한 대안을 종합한다. 검증되지 않은 분기의 결과를 다른 분기로 보충하지 않으며, 검색 실패·미확인·부분 결과와 정상 결과를 구분한다.

## 8. 대표 처리 예시

| 사용자 요청 | 선택 결과 | 후속 처리 |
|---|---|---|
| `매달 5만원씩 1년 모으면 원금은 얼마야?` | `savings_principal` | 정확 문법에 해당하면 Decision 없이 기존 계산 경로 사용 |
| `월 50만원씩 2년 적금 추천하고 청년 지원 정책도 찾아줘.` | `saving_recommendation` + `policy_eligibility` | 두 목적의 입력 범위 검증, 필요한 Profile 정보 확인, 등록된 상품·정책 업무 구성 |
| `월 25만원으로 12개월 적금 추천과 별도 현금 700만원 중 비상금 200만원을 뺀 6개월 예금 추천을 모두 받고 싶어.` | `saving_recommendation` + `deposit_allocation` | 6.6절에 따라 적금(월 25만원·12개월)과 예금(원금 500만원·6개월) 입력을 분리하고 검색·계산을 각각 구성 |
| `세후 월급 290만원, 생활비 140만원, 월 의무상환 35만원이야. 지속 가능한 저축액을 정하고 적금도 추천해줘.` | `savings_capacity_planning` | 추천 요청을 의미 정보로 확인하고 Fund 산정 결과를 Product에 연결 |
| `매달 40만원을 적금에 넣을지 대출을 더 갚을지 1년 비교해줘.` | `debt_vs_savings` | 공통 가용 예산과 필요한 대출 조건 확인 후 저축/상환 대안을 독립 구성 |
| `지난번 추천한 적금의 가입조건을 다시 알려줘.` | `product_lookup` | 정확한 단일 참조 문법과 문맥 조건 충족 시 추출 생략. Profile에서 추천 ID를 확인하고 현재 가입조건 조회 |
| `월세와 전세 비용을 비교하고 월세로 살 경우에만 청년 주거비 정책을 찾아줘.` | `housing_cost_comparison` + `policy_search` | 조건 원문에서 월세 분기를 식별해 허용된 추가 조회 바인딩; 전세 분기의 계산과 조건 혼용 금지 |

위 표는 의도 및 실행 경로 설명이다. 실제 모델이 항상 해당 ID를 반환한다거나 정보가 부족한 상황에서도 계획이 발행된다는 의미가 아니다.

## 9. 안전 경계 및 예외 처리

- 등록되지 않은 ID, 중복 ID, 잘못된 Route, 원문 범위 오류, 허용되지 않는 분기·참조·카탈로그 필드는 계약 검증에서 차단한다.
- 필수 입력, 계약 바인딩, 기억 출처, 인증·동의, 보유계약 실제 조건이 확인되지 않으면 안전한 명확화/보류/실행 오류 경로를 사용한다. `LOCKED_*`, `STRICT_*` 등은 실행 계약 실패일 수 있으며 서비스 정책 거부와 동일한 개념이 아니다.
- 실제 대출 카탈로그 지원은 전세자금대출 범위에 한정한다. 신용대출·주택담보대출 등 미지원 상품 탐색을 전세 상품으로 대체하지 않는다. 가정 조건으로 하는 산술 계산은 실제 상품 추천·승인과 구분한다.
- Guardrail로의 서비스 범위 책임 이관은 설계 방향이며, 현행 Supervisor 지원 범위 검증을 제거하지 않는다. 기존 `input_guard`는 길이/형식 검증 기능이고 상위 Graph에는 Final Advice 검증을 담당하는 `output_guard` 경로가 존재한다. 새로운 의미적 입력 Guardrail 노드나 평가 분리까지 구현된 것으로 가정하지 않는다.
- 모든 등록 ID가 임의 금융 이벤트, 복합 분기, 여러 기존 계약·부채, 모든 과거 참조 또는 실제 실행을 지원하지 않는다. 현재 native/scoped 계약으로 표현할 수 없는 범위는 확장 전까지 안전하게 제한한다.

## 10. 코드 구성

Supervisor 내부 경로는 `backend/agent/supervisor/` 기준이다.

| 위치 | 책임 |
|---|---|
| `supervisor_main.py`, `__init__.py`, `engine/controller.py`, `engine/runtime.py` | 공개 진입 및 상위 Graph 연결 |
| `engine/execution/strict_runtime.py`, `engine/adaptive_decision.py` | 기존 상담 보호, 정확 문법 처리, 엄격 운영 경로 |
| `engine/decision/selector.py`, `structured_decision.py` | 모델 호출, 선택 전용·입력 추출 스키마, 원문 범위 및 참조 검증 |
| `engine/decision/template_inclusion.py`, `semantic_reuse.py`, `selection_support.py`, `staged.py` | 포함 관계, 등록 분기 바인딩, 기존 호환 검증 |
| `engine/semantic_contracts.py` | Turn, Route, Selection, Template 계약 |
| `planning/semantic/template_input_catalog.py`, `catalog.py`, `composer.py` | 선택/입력 명세, 기존 템플릿 연결, scoped 정보 요구 구성 |
| `planning/tasks/registry.py`, `compiler.py`, `recipes/`, `commands.py`, `command_policy.py` | Requirements, Recipe, 등록 작업 및 명령, 의존성 검증 |
| `planning/tasks/calculation_catalog.py`, `lookup_catalog.py`, `info_catalog.py`, `coverage.py` | 직접 계산·조회, 공개정보 및 확장 입력 계약 |
| `planning/scenarios/registry.py`, `composition.py`, `advice_flow.py`; `engine/execution/scenario_options.py` | 경제적 시나리오, 기본·조건부·추가 업무, 분기 검증 및 Advice 매핑 |
| `planning/scoped_execution.py`, `planning/adaptive.py` | 범위별 계산 입력/컴파일 및 검증된 명령 보강 |
| `context/requirements.py`, `intake.py`, `context/profile/` | 동적 요구 사항, 원문 값 처리, Profile wire 및 응답 검증 |
| `context/continuity/session.py`, `relation.py`, `historical.py`, `history_reference.py` | 활성 상담, 관계, 과거 추천 대상의 공통 식별·검증 |
| `engine/execution/native_runtime.py`, `locked_runtime.py`, `recipe_runtime.py` | 확정 선택과 정보 검증 후 기존 계획 발행 |
| `engine/execution/prepared_runtime.py`, `prepared_resume.py`, `historical_runtime.py`, `scoped_runtime.py` | 통합 Profile 연결 및 재개, 과거 ID 조회 연결, 고정 계산 계약 |
| `engine/execution/template_scopes.py` | 독립된 추천의 입력 분리, 업무별 질문, 작업 연결(6.6절). 읽기는 `backend/agent/consultation/template_inputs.py` |
| `services/llm/model_settings.py`, `services/unified_context_adapter.py`, `services/ports.py` | 모델/인증된 운영 포트 설정 |
| `testing/` | 독립 회귀 및 미리보기 도구 |

연동 코드는 `backend/agent/profile/`, `backend/agent/graph/`, `backend/agent/contracts/`, `backend/agent/node_agents/` 및 `backend/agent_test/supervisor/`에 존재한다. `structured`는 운영 기본값이고 이전 `integrated`/`split` 구현은 일부 호환·회귀 테스트를 위해 남아 있다. 과거 구현의 존재가 운영에서 추가 선택 호출을 수행한다는 뜻은 아니다.

## 11. 모델 설정, 실행 및 평가

### 11.1 설정

기존 `OPENAI_API_KEY`와 모델명 설정을 사용한다. `model_for('decision')`의 우선순위는 `SUPERVISOR_DECISION_MODEL` → `OPENAI_MODEL` → 기존 `SUPERVISOR_PLANNING_MODEL` 호환 fallback이다. 운영 `decision_mode()`는 코드에서 `structured`를 반환하며 새 `SUPERVISOR_DECISION_MODE` 환경변수를 요구하지 않는다.

현재 최초 선택과 정보 추출은 동일 `OpenAIDecision` 인스턴스의 기존 모델 및 요청 예산을 사용한다. 별도 추출 전용 모델·추론 강도 설정을 새로 도입한 것은 아니다. `SUPERVISOR_DECISION`의 기존 추론 설정과 요청별 예산을 따른다. 향후 선택 전용 로컬 모델로 전환하려면 route/ID 다중 선택 계약을 구현하는 어댑터와 별도 품질·지연 검증이 필요하다. 파인튜닝 자체가 완료된 상태는 아니다.

### 11.2 개발 및 검증 명령

저장소 루트에서 PowerShell 기준:

```powershell
uvx --from ruff==0.17.7 ruff check backend
python -m pytest backend/agent/supervisor/testing -q
python -m pytest backend/agent_test/tests -q
git diff --check
```

기존 CLI에서 등록 업무 확인과 미리보기:

```powershell
Set-Location backend
uv run python -m agent.supervisor --list
uv run python -m agent.supervisor --describe saving_recommendation
uv run python -m agent.supervisor --catalog
uv run python -m agent.supervisor --preview --question "월 37만원씩 18개월 적금 추천해줘" --json
```

미리보기는 실제 카탈로그 결과, 금융 계산 완료, DB 저장 또는 전문 Agent의 실행 품질을 보장하지 않는다.

### 11.3 Supervisor 단독 평가

`backend` 디렉터리에서 실제 모델을 이용하는 라이브 진단을 수행할 수 있다. 비용이 발생할 수 있다.

```powershell
uv run --no-sync python -m agent_test.run --agent supervisor --mode live
```

기존 `backend/agent_test/supervisor/golden_set/{questions,answers}.json`을 사용한다. v7.6 평가에서는 최초 원시 ID 및 Route, 최종 템플릿·시나리오 적용, 포함 관계 증거, 정보 추출 요청·생략·검증, 호출 순서 및 횟수, 토큰/추론/캐시·시간을 구분해 기록한다. 최초 ID 오선택과 알고리즘이 검증 후 정상 구성한 결과는 별도 평가한다. 전문 Agent의 연결·명령 내용 자체를 현재 선택 중심 진단의 정답으로 채점하는 것과 실제 시스템 실행 계약 검증은 구분한다. 추가 템플릿 선택 및 Supervisor Planner 호출은 0회가 정상이다.

### 11.4 현재 기준 성능 및 검증 범위

7차 단독 라이브 평가(2026-12-18, 71개 동일 진단 사례)의 사용자 제공 보고서 기준이다. 6.6절의 입력 분리와 Profile 보완 추출을 적용하기 전의 수치이며, 적용 후 라이브 평가는 아직 실행하지 않았다.

| 지표 | 관측 결과 |
|---|---:|
| 진단 통과 | 69/71 (97.18%) |
| 최초 템플릿 ID 일치 | 49/50 (98.00%) |
| 최초 Decision 완전 일치 | 52/54 (96.30%) |
| 최종 템플릿 적용 | 60/61 (98.36%) |
| 시나리오 선택 | 61/61 (100%) |
| 선택/추출 호출 | 54 / 50회 |
| 추가 템플릿 선택·Planner | 각각 0회 |
| 전체 토큰 | 312,119 |
| 평균 / P95 실행 시간 | 5.28초 / 12.03초 |

실행 ID: `20261218T013901_846867Z_831613`. 평가 대상 소스 SHA-256: `61839d721f3b7f1b165a935b982bd43be36e8df41a85fbf3de18ce23c11d46f9`. 평가 모델 `gpt-6-luna`, 별도 Judge 미사용. 공식 승인 골든셋이 아닌 진단 지표이며 Profile과 Memory는 모의 포트 기반이다. 정보 추출 계약 일치 71/71은 구조 및 호출 규칙의 일치이지 모든 의미 정보의 정확성 보장은 아니다. 7차 패치의 격리 테스트는 60건 통과했으나 실제 저장소의 전체 최신 회귀·Ruff·CI 및 실제 DB/서비스 통합은 별도 확인이 필요하다.

잔여 확인 대상은 개인 정책 자격 확인과 혜택 계산의 업무 포함 관계, 지원 범위 외 요청의 Guardrail 책임 분리, 동일 소스 반복 평가 및 두 번째 호출의 지연이다. 상세 개선 이력·차수별 수치 및 재현성 기록은 별도 성능 개선 보고서에서 관리한다.

## 12. 유지보수 원칙 및 관련 문서

새 업무 또는 입력을 추가할 때는 다음 순서를 따른다.

1. 기존 업무와 의미가 겹치지 않는지 검토하고 등록 ID 및 선택 기준을 정의한다.
2. 해당 업무가 실제 소비하는 의미 입력 계약, 금융/프로필 요구 및 검증 가능한 출처를 연결한다. 최초 선택 프롬프트에 입력 계약을 넣지 않는다.
3. 필요한 Recipe·CORE/OPTIONS 및 분기별 입력, 실제 전문 Agent 전달 및 Advice 바인딩을 검증한다. 포함 관계가 증명된 경우에만 중복 제거 규칙을 등록한다.
4. 스키마, 독립/복합 목적, 원문/범위, 참조·권한, Profile 반환, 계획 컴파일 및 기존 회귀를 확인한다. 평가 계약이 바뀌면 버전을 구분하고 골든셋을 임의로 변경하지 않는다.

관련 문서:

- [Fund Agent 설계 및 개발 명세](Fund_Agent.md)
- [Final Advice Agent 설계 및 개발 명세](Final_Advice_Agent.md)
- [통합 평가기](../../backend/agent_test/README.md)

실행 계약의 원본은 코드이며, 문서 갱신만으로 지원 범위나 실행 권한이 확대되지는 않는다.
