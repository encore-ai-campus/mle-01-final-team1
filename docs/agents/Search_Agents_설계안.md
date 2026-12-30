# Financial Product / Policy Agent 설계안 v4.1

> 2026-11-30 · 구현 패치와 잔여 통합 개발 계약 · 기준 GitHub main `ec0d0c8f4d4e3dd0558aa23c0d1b4463898f4ee4`, 검색 Agent v3 ZIP, `neo4j_search_profile(1).json`.
> 기존 MainState 20개 Key 및 상위 LangGraph를 유지한다. 이 문서는 검색 세부 계약의 정본이며, 기존 State/멀티에이전트/Supervisor 문서의 관련 부분도 함께 개정한다.
> 프로필 담당자: [Profile Agent 변경요청서](Profile_Agent_변경요청서.md), 프로필 공통 정의: [Profile State](Profile_State_설계안.md).

## 1. 역할과 경계

| 담당 | 책임 | 하지 않는 일 |
|---|---|---|
| Supervisor | 목적·검색 모드·비교 기준·분기·DAG, 후보 예산 배정, 재계획 | 직접 검색/금융 계산, 원시 Cypher 생성 |
| Financial Product (`product`) | 예금·적금·대출의 조건 검색, 기존 계약 및 신규 상품 조사, 세부 적합성 평가 | 이자/상환 시뮬레이션, 실제 가입/해지 |
| Policy (`policy`) | 청년 정책 의미 검색, 프로필 기반 자격·혜택·중복수혜/환수 조사 | 미확인 자격 확정, 지원금 합산 계산 |
| Profile | 인증된 사용자 프로필·계약·정책 수혜 스냅샷 읽기, 실제 변경 후보 준비 | 공개 상품 추천, Fund 직접 호출, 승인 없는 쓰기 |
| Retriever | Neo4j 조회·조건 적용·정렬·근거 연결·후보 상세 일괄 조회 | 자율 LLM 루프 |
| Fund | 실제/가상 계약·지원 혜택의 현금흐름·수익·상환·순자산 계산 | 계약 및 정책 원문 추측 |
| Evidence/Reflection | 사실·조건·지시 준수·비교 전제 검수 | 원본 데이터 없는 수치 확정 |

원래 정책 출처의 청년 정책형 적금·대출도 Policy의 조사 범위다. 정부 기여금/매칭지원금은 정책 혜택이며 공시 연이율이 아니다. 지급 시점과 적립 시점을 구분하고, 계약 정보가 별도 확인될 때만 Product와 연계한다. 정책 자격·정부 혜택은 Policy, 금융기관 계약조건은 Product가 담당한다. 동일 목적이면 Supervisor가 두 작업을 배정할 수 있다. 정책-상품 연결은 확인된 ID/근거가 있을 때만 `linked_product_ids` / `linked_policy_ids`를 사용한다. 같은 지원 혜택을 이중 합산하지 않는다. 대출 자체는 지원금 또는 수익이 아니다. Housing Agent는 만들지 않는다.

## 2. 실제 데이터와 검색 범위

첨부 Neo4j 프로파일 보고서(2026-11-30) 기준. 전체 집계와 표본은 구분한다.

| 대상 | 확인된 구조 | 적용 |
|---|---|---|
| 청년 정책 | YouthPolicy 4,018, Benefit 4,018, Region 262 | 벡터 의미 검색 + 조건 필터 + 원문 검토 |
| 정책 인덱스 | `youth_policy_semantic_embedding`, ONLINE, 1,536차원 COSINE | 질의 임베딩은 적재에 사용한 모델과 차원 동일; 실제 `embedding_model` 값을 확인 |
| 금융상품 | FinancialProduct 830, ProductDisclosure 830, RateOption 4,453 | 타입·금리·기간·상환 옵션의 조건 검색 |
| 실제 상품 유형 | `deposit`(정기예금), `savings`(적금), `loan`(전세자금대출) | 신용/주담대 등은 설계상 확장하되 현재 DB에서 조회 가능하다고 가정하지 않음 |
| 근거 | Evidence 37,922 | 원본 노드/근거 ID로 추적, ID·URL 생성 금지 |

Policy는 신청 종료일 48.58%, 신청 URL 31.63%, 소득 조건 12.89%만 존재한다. Product 최소 가입금액은 3.98%만 정형화되어 있으며 설명·우대 조건 텍스트에 추가 조건이 존재할 수 있다. 필드 존재가 유효값 또는 가입 가능성을 보장하지 않는다. 정책의 `age_limit_flag=Y, min_age=max_age=0` 사례는 기계적 탈락 대신 확인 대상으로 처리한다. `Region` 코드 매핑과 전국 적용 규칙은 적재 규칙을 검증한 뒤 적용한다. 데이터가 없는 조건을 충족으로 처리하지 않는다. 정책-상품 직접 관계는 보고서에서 확인되지 않았다. 실제 상품 URL, 가입 당시 계약, 해지/상환 특약 및 신용대출 등의 카탈로그는 추가 자료 확보 전 미확인이다.

## 3. Supervisor의 작업 지시 (`search_spec`)

> **v5 위임형 요청(현행).** Supervisor의 명령은 `delegate_spec()`으로 `planning: "agent"`가 붙은 위임형 요청이 된다. Supervisor는 `mode`와 사용자 명시 조건(상품 종류·필터·정렬·개수·물은 항목)·검증 ID만 전달하고, `semantic_query`·`retrieval`(검색어·검색 전략)은 전달하지 않는다. 검색 Agent가 `SearchAgent.plan()`(단독 콘솔과 같은 `search/planner.py::AutoPlanner`, 모델이 없으면 `basic_plan`)으로 실행 계획을 세우고, `merge_delegated()`가 요청 조건 보존을 강제한다. 대상을 찾지 못하면 결과를 피드백으로 1회 재계획한다(`run_planned`). 실제 실행 계획과 출처는 `search_meta.executed_spec`/`plan_source`에 남고, Collector가 `executed_for()`로 조건 보존을 재검사한다. 아래 표의 `semantic_query`/`retrieval` 규칙은 이제 검색 Agent의 실행 계획에 적용된다.

기존 `objective`는 유지한다. Supervisor가 기존 `submit_plan` 호출에서 검색 작업마다 구조화된 `search_spec`을 함께 생성한다. 검색 전에 하위 Agent에서 프로필/지시를 다시 LLM으로 해석하지 않는다. v4 활성화 후 신규 product/policy 작업은 `search_spec` 필수, Fund에는 금지. v3 이전 체크포인트는 호환 기간에 새 계획으로 정규화한다. 불완전한 과거 지시를 조용히 기본 추천으로 실행하지 않는다. 서버가 검증한 필드만 Dispatcher가 전달한다.

| 필드 | 규칙 |
|---|---|
| `mode` | `recommendations` / `facts` / `mixed` |
| `product_types` | Product 추천/mixed에 1개 이상. `deposit`, `savings`, `loan`; 여러 타입은 서로 대체 가능한 단일 검색 목적일 때만. 상세 대출 유형은 `loan_subtype` 조건으로 구분 |
| `semantic_query` | Policy 추천/mixed 필수. 목적 중심 검색어, 개인 식별정보·프로필 수치를 재삽입하지 않음 |
| `targets` | 사실 조회/mixed에 필수. `{kind, id}`의 배열, 필요시 `{kind:"product_name"/"policy_name", name, institution_name?}`. ID 종류: `product_id`, `policy_id`, `holding_id`, `liability_id`, `enrollment_id`. 사용자 계약 ID는 인증된 스냅샷에 존재해야 함 |
| `fact_fields` | facts/mixed에서 조사할 허용 사실 경로 목록. 조회 대상과 사실 범위를 제한 |
| `filters` | `{field, op, value}` 또는 `{field, op, value_ref}` 배열. 하드 조건만 사용. 양쪽 동시 사용 금지 |
| `sort` | `{field,direction}` 배열. domain/type별 허용 필드 및 asc/desc. 미지정에만 기본 정렬 |
| `review_focus` | 자연어 세부 검토 항목. LLM 판단 근거로 사용 |
| `review_constraints` | `{kind, value, required}` 배열. 예: `exclude_benefit_type`, `require_benefit_type`, `join_condition`, `contract_condition`. 데이터가 정형화되지 않으면 2차 검토에서 검증 |
| `requested_limit` | 사용자가 원하는 추천 수(선택, 1~3). 실제 `candidate_limit`은 서버가 결정, facts에는 금지 |

`filters.op`는 `eq`, `gt`, `gte`, `lt`, `lte`, `in`만 허용. 값 형식/단위/범위, 필드별 연산자와 참조 권한을 Python에서 확인한다. 배열 중복/모순, 도메인과 맞지 않는 필드, 임의 Cypher/속성 경로는 반려한다. `value_ref`는 예를 들어 `{kind:"holding_id",id:"h1",field:"annual_rate_pct"}`처럼 등록된 레코드와 허용 필드를 참조한다. 직접 선행 작업의 특정 사실/지표는 `{kind:"upstream",task_id:"terms",field:"annual_rate_pct",entity_id:"h1"}`처럼 유일한 현재 결과를 해석한다. 참조 미확인은 0 또는 임의 값으로 바꾸지 않으며 중요하면 needs_input/재계획한다. 현재 검색 범위에서 지원하지 않는 하드 조건은 `unsupported_scope` 또는 `partial`로 명시한다.

#### 허용 조건 필드 초기 목록

| 도메인 | 필드 및 적용 |
|---|---|
| Product (정형) | `term_months`, `base_rate`, `max_rate`, `min_rate`, `average_rate`, `rate_type`, `saving_type`, `repayment_type`, `min_subscription_amount_krw`, `join_method`, `institution_id`, `loan_subtype`, `disclosure_status`. 타입 및 공시/금리 basis에 따라 허용 연산/정렬을 제한 |
| Product (텍스트) | 가입·우대조건, 납입 한도, 중도해지·상환 특약은 원문 및 실제 계약조건으로 review; 금액 한도가 정형 필드에 없으면 임의 수치 생성 금지 |
| Policy (정형) | `application_status` 및 확인된 신청 시작·종료일. 연령·지역은 검증된 State에서 별도 구성. `semantic_query` 유사도는 순위 기본값이며 자격 판정이 아님 |
| Policy (텍스트) | 혜택 종류·소득/고용·가구 조건·중복수혜·환수·지원금액 등 미정형 조건은 review_constraints/review_focus 사용 |

`fact_fields`는 도메인별 허용된 사실 이름(예: `annual_rate_pct`, `principal_krw`, `balance_krw`, `early_termination_terms`, `early_repayment_terms`, `repayment_method`, `maturity_date`, `rate_options`, `benefits`, `application_period`, `eligibility_conditions`, `duplication_rules`, `clawback_rules`)만 받는다. 세부 사실이 실제 원본에 없는 경우 `unknown`으로 반환한다. 임의 DB 컬럼이나 필드 접근 경로로 사용하지 않는다.

### 3.1 비교 지시 예시

가상 ID이며, 기존 적금의 계약금리가 확인된 상황에서 다음을 사용한다. `search_spec`는 task의 내부 필드다. `candidate_limit`/실행 ID는 LLM이 작성하지 않는다.

```json
{
  "task_id": "new_savings",
  "agent": "product",
  "scenario_id": "s_switch",
  "depends_on": [],
  "objective": "기존 적금보다 기본금리가 높은 12개월 적금 조사",
  "search_spec": {
    "mode": "recommendations",
    "product_types": ["savings"],
    "filters": [
      {"field": "term_months", "op": "eq", "value": 12},
      {"field": "base_rate", "op": "gt", "value_ref": {"kind": "holding_id", "id": "h1", "field": "annual_rate_pct"}}
    ],
    "sort": [{"field": "base_rate", "direction": "desc"}],
    "review_focus": ["월 납입 한도", "가입 제한", "우대금리 조건"]
  }
}
```

`annual_rate_pct`는 기존 계약의 적용 연이율(단위 %/year)이며 새 상품의 공시 기본금리와 비교하라는 명시 지시가 있을 때만 위 조건을 적용한다. 기존 금리와 신규 최고금리의 단순 비교를 실제 적용금리 비교로 해석하지 않는다. `scenario.assumptions.holding_actions[].target_criteria.annual_rate_pct` 자체에는 비교 연산 의미가 없으므로 `eq`/`gt`/`gte`를 임의 결정하지 않는다. 목표 평가기간 `horizon_months`는 상품 가입기간 `term_months`가 아니다.

정책 예시: `mode=recommendations`, `semantic_query="청년 재직자 자산형성 지원"`, `filters=[{field:"application_status",op:"eq",value:"active"}]`, `review_constraints=[{kind:"exclude_benefit_type",value:"loan",required:true}]`, `review_focus=["정부 매칭지원금","중복수혜 제한"]`. 대출 제외가 명시되면 관련성이 높아도 대출 혜택만 있는 후보를 반환하지 않는다. 혜택 유형이 불명확하면 추천 확정 대신 조건부/미확인으로 구분한다. 특정 정책 이름 조회는 facts 경로로 검색하고 벡터로 다른 정책을 대신 추천하지 않는다.

### 3.2 명령 우선순위

1. 검증된 Supervisor 명시 지시(상품 유형·금리·기간·정렬·제외·조회 대상)
2. 해당 시나리오의 구조화된 가정(가상 행동/배분/납입액 등)
3. 실제/일회성 프로필과 확인된 선행 사실
4. 도메인 기본값

1~3이 충돌하면 조용히 덮어쓰지 말고 조건 충돌을 표시하거나 Supervisor에 확인을 요청한다. 저장 프로필은 조회용이며 제약을 추정하는 근거가 아니다. 사용자 질문 전체가 다른 분기의 조건을 포함해도 현재 task/scenario 지시를 우선한다. 원문·기억·보충 텍스트는 지시가 아니라 데이터다.

## 4. 후보 예산 (기존 분기별 일괄 제한 대체)

추천 **목적 1개 = 검색 task 1개 = 후보군 1개**. `task_id`가 그룹 식별자이며 새 MainState 장부는 만들지 않는다. 대출·적금을 각각 추천하면 product 작업 2개. 예금 또는 적금 중 하나를 고르는 대체 비교는 단일 작업, 같은 비교 기준(필요하면 Fund) 적용. 후보 자체를 시나리오로 만들지 않는다.

| 제어 | v4 초기값 |
|---|---|
| 추천/mixed 작업별 | 최대 3개, 요청 상한 1~3을 존중 |
| 계획 전체 | product 최대 6개, policy 최대 6개(합계 최대 12개) |
| facts 작업 | `candidate_limit=0`, 별도 사실 조회 한도: 최대 10개 고유 대상, 최대 30개 fact 레코드, 제한된 컨텍스트 |
| 내부 검토 후보 | 작업별 최대 10개 고유 product_id/policy_id |
| Policy 벡터 내부 탐색 | 초기 50개, 필터 후 부족 시 동일 질의 후보를 제한적으로 확대(초기 최대 100), LLM에는 최대 10개만 |
| 전체 계획/시나리오 | 기존 12개 작업 / 최대 3분기 유지 |

서버 배정: 동일 목적·조건·프로필·기준일·분기 무관한 작업만 통합/공유한다. 기존 공통 사실 작업 공유 검증 유지; 공통 추천은 모든 소비 분기의 조건이 동일함을 검증한 경우에만 허용하도록 계약을 별도 확장한다(그 전에는 분기별 작업으로 유지). 공유는 실행 및 예산에서 한 번만 센다. 각 Agent 종류별 추천/mixed task를 식별하고 1개씩 최소 슬롯을 확보한 후 task_id 순 라운드로빈으로 최대 요청 수(기본 3)에 도달하거나 6개 소진까지 배정한다. facts는 배정 제외. 6개보다 추천 작업 수가 많으면 병합/간소화 재계획(필수 작업을 조용히 삭제하지 않음). 실제 1~2개만 발견하면 채우지 않는다. 반환 제한 및 요청보다 적게 배정된 이유를 `search_meta`/요약에 전달한다. 후보 수와 LLM 호출 비용은 독립; 작업별 검토 호출 최대 1회와 기존 재계획 상한 유지.

| 예시 | 작업별 후보 배정 |
|---|---|
| 적금만 | product 3 |
| 대출 + 적금 | product 3 + 3 (같은 시나리오도 가능) |
| 적금 + 예금 + 대출 각각 | product 2 + 2 + 2 (총 6 상한) |
| 대출 + 적금 + 지원금 | product 3 + 3, policy 3 (총 9) |
| 세 분기에서 서로 다른 적금 탐색 | product 2 + 2 + 2 |
| 기존 계약 사실 + 신규 적금 | facts 0, product 추천 3 |

## 5. State 기반 View 및 실행 순서

Dispatcher의 `profile_view_for_task`와 `build_profile_view`를 재사용하되 `search_spec` 기반 필드 선택으로 v3 키워드 추정 방식을 대체한다. 인증된 읽기 포트는 Supervisor/서비스에서 누락값만 일괄 조회하고 같은 요청의 성공/실패를 재사용한다. Adapter는 DB를 직접 읽거나 원본 State를 수정하지 않는다.

1. 실제 프로필 → `intent.supplied_values` → 현재 시나리오 `overrides` 병합, 목표는 기존 merge_goals 규칙 유지. 확인된 보충 답변은 작업 범위 내 누락값만 보완(충돌 시 확인). 기본 프로필의 출생일은 기준일 만 나이로 변환; 모델/검색에는 가능한 한 출생일 원문 미전달.
2. `search_spec`로 관련 필드/레코드만 선택. `holding_id`/`liability_id`/`enrollment_id`를 해석하고 같은 스냅샷의 계약·수혜 정보 및 가상 행동을 분리. 미로딩 목록과 빈 목록과 null 구분. 전체 프로필·원장·다른 분기 원문 미전달.
3. 명시 제약과 정형 State값을 Python으로 `search_criteria` 생성. 필수 불충족/선호/텍스트 검토 구분. 모르는 값은 None. 월 잉여 추정은 세후 월소득-생활비-월 부채상환액이 모두 확인된 경우만. 생활비와 상환액·기존 적금 납입액의 중복 및 기존 수혜금 포함 여부 확인 전 이를 신규 납입 한도로 확정하지 않음.
4. Retriever: domain별 검색 및 고유 ID 상위 후보 선정, 필요한 상세/근거 일괄 조회. `facts`는 정확 ID·계약 당시 자료 조회 우선, 추천용 현재 가입 필터로 과거 계약을 제외하지 않음.
5. Python: 타입, 금리 옵션, 기간, 명시 제약, 명백한 부적격 검증. 정량 필터는 같은 공시·같은 rate_option에서 모두 충족하는지 확인. 데이터 부족은 `needs_check`, 명백한 위반은 추천 제외. 필요한 경우에도 하드 필터는 임의 완화하지 않음.
6. LLM: 최대 10개 후보 및 필요한 사실 텍스트를 작업별 한 번에 검토. 판단 가능한 원문/근거만 전달. `review_checks`·선택 ID·설명·필요 필드·텍스트 추출 사실(원문 위치/근거 포함) 반환. 원본 수치/링크/ID 직접 수정 금지. 정형 사실만 조회하면 생략 가능. LLM의 원문 해석 결과는 근거를 대조하고 필요한 경우 Evidence에서 검증. 정형 자격 불충족을 뒤집거나 근거 없는 적격 확정 금지. 검색기 반환도 같은 원칙으로 hit·사실·금리 옵션·혜택을 항목별로 격리한다(`SEARCH_HITS_DROPPED`, `SEARCH_FACTS_DROPPED`; 세부는 [전달 계약](../architecture/노드_권한과_전달_계약.md) 3.1절). 선택 검증은 **모드 단위는 엄격, 항목 단위는 관대**하다: 모르는 ID·중복·부적격·근거 없는 `review_checks`를 가진 항목은 그 항목만 제외하고(`SELECTION_ITEMS_DROPPED` 경고), 너무 긴 이유는 잘라서 보존한다. 유효 항목이 하나도 없을 때만 선택 전체를 재시도/실패로 본다. `constraint_checks`의 matched 인용은 공백을 정규화해 원문과 대조하며, 근거 없는 인용은 그 조건을 `unknown`으로 남길 뿐 선택 전체를 거부하지 않는다.
7. Python: 최종 지시 준수, 동일 금리 옵션, 순위, 근거·참조, 모드별 한도 검사. 원본 필드 결합. 명시된 필수 정량 필터의 충족을 확인하지 못하면 확정 추천군에서 제외한다. 사용자에게 조건부 탐색이 허용된 경우에만 같은 후보 상한 안에서 `needs_check`로 표시하며 조건을 충족했다고 주장하지 않는다. 일반 자격 정보 부족은 `needs_check`로 보존한다. 정량 순위 명시 시 서버 재정렬/동률 처리; LLM은 명시 정렬을 뒤집지 않는다.
8. Collector에 AgentOutput 반환. Agent는 다른 Agent를 직접 호출/State 수정하지 않는다. Fund/Evidence/Reflection에 필요한 최신 선행 결과만 연결한다.

### 5.1 분야별 필드와 기본 정렬

| 목적 | 프로필/스냅샷 | 검색/검토 |
|---|---|---|
| 예금 | 가용자산, 목표, 필요시 나이·가입 조건 | 타입, 계약기간, 기본금리 desc → 최고금리 desc |
| 적금 | 목표, 월소득/생활비/부채상환액, 관련 보유 적금 및 월 납입액(필요시) | 기본금리 desc → 최고금리 desc, 적립 방식, 한도 |
| 대출 | 소득·부채·상환액·직업·무주택, 필요한 기존 대출 | 대출 유형, 비교 가능한 공시 금리 낮은 순, 고정/변동 및 상환방식. 현재 개인 적용금리/대출 가능액을 확정하지 않음 |
| 정책 | 나이·지역·재직·가구·무주택·세전소득·목표, 필요한 `policy_benefits` | 벡터 유사도 후보 확보, 날짜·연령·지역 필터, 혜택/자격 해석 |
| 기존 계약/수혜 사실 | 지정된 보유/부채/수혜 레코드, 스냅샷과 개인 계약 근거 | 정확 ID/이름 조회, 계약 당시 자료 우선, 현재 공시와 구분 |

예금·적금의 '금리·이자가 제일 높은/센/많은' 질문은 기본 정렬 대신 최고금리 desc → 기본금리 desc로 정렬한다(2026-12 결정, [Financial_Product_Agent_설계안.md](Financial_Product_Agent_설계안.md) 금리 기준).

대출의 `max_rate`는 공시 범위 상한, 예·적금의 `max_rate`는 공시 최고금리. `average_rate`는 신규 대출 평균일 수 있고 개인 확정 금리가 아니다. 비교 기준(`*_rate_basis`, 기간, 유형)을 명시. 다른 유형의 금리·수익을 한 순위로 단순 비교하지 않는다. 정책 신청 상태는 active/expired/upcoming/unknown을 구분하며 상시 여부는 근거가 있을 때만 active. Policy의 지역 211,813 관계와 Evidence의 다중 관계를 동시에 전개해 카티션 중복을 만들지 말고 존재 검사 및 제한 후보별 서브쿼리/집계 사용. 벡터 top-k의 한계와 날짜/지역 필터 후 recall을 평가한다.

## 6. Retriever 및 구현 계약

```text
backend/agent/node_agents/
├── financial_product_agent/
│   ├── __init__.py
│   ├── financial_product_agent_main.py  # LangGraph 연결 본체
│   ├── agent.py                         # import 호환
│   ├── __main__.py                      # 패키지 실행
│   └── search_conditions.py
├── policy_agent/
│   ├── __init__.py
│   ├── policy_agent_main.py             # LangGraph 연결 본체
│   ├── agent.py                         # import 호환
│   ├── __main__.py                      # 패키지 실행
│   └── search_conditions.py
├── search/
│   ├── contracts.py
│   ├── profile_context.py
│   ├── engine.py
│   ├── selector.py
│   ├── validation.py            # 신규: 지시 및 결과 제약 검사
│   ├── bindings.py
│   └── console.py
└── search_agent_test.py
```

실행 ID는 `product`, `policy` 그대로. 기존 v3 코드 및 테스트를 기반으로 변경한다. 기존 `product_agent.py` 호환 shim은 필요 시 유지. 별도 내부 LangGraph 또는 ReAct 반복 검색은 만들지 않는다. v4.3은 실제 Neo4j 읽기 전용 검색기를 기본 제공하며 기존 검색 모듈 주입도 지원한다. 운영 Driver는 공유하고 요청별 세션을 사용한다.

검색 확장 입력: 기존 AgentInput + `search_spec` + 서버 `candidate_limit`(facts는 0) 및 서버 `fact_limit`(facts/mixed 전용 `{max_targets:10,max_records:30}`). `search_spec`은 task에서 검증 후 Dispatcher가 주입하며 일반 Fund의 공통 타입은 유지한다. `AgentBinding.prepare`는 기존 허용 profile_view만 반환하고 authoritative 지시를 대체하지 않는다. `SearchRequest`는 `domain, objective, search_spec, as_of, search_criteria, limit, fact_limit` 및 필요한 검토 문맥/검증된 참조를 받는다. 검색기에 전체 대화나 프로필을 불필요하게 전달하지 않는다.

기존 v3 `searcher(request)->list[SearchHit]`는 추천만 지원하는 호환 경로로 유지할 수 있으나 v4는 모드 및 검색 상태를 지원하는 `SearchResponse`로 확장한다. `{hits: list[SearchHit], facts: list[SearchFact], outcome, warnings}`. 추천은 최대 10개 고유 ID; 사실 조회에는 hits가 없을 수 있다. mixed는 같은 목적의 사실과 후보를 반환. 대상이 모호한 이름은 일치 후보를 facts의 식별용 데이터로 제한하고 계약 확정하지 않는다. v4.3에서 실제 Neo4j 어댑터를 구현했다. 서비스 인터페이스 호출 기본 1회(내부 순위/필터/상세 일괄 쿼리 가능); 정책 후보 부족 시 내부 제한 확장은 LLM 재호출 없이 수행. 타임아웃/DB 오류는 no_match로 바꾸지 않는다.

`SearchHit` 기존 v3 필드 유지: domain, source_id, name, category, key_attributes, evidence_refs, availability, conditions, conditions_complete, as_of?, official_url?, application_url?, linked_ids?, review_text?. `conditions`는 profile 경로·연산·값·label·evidence_ref; 복잡 조건은 manual. 필수 조건을 모두 확인한 경우에만 conditions_complete=true. `review_text`는 field/text/evidence_ref. 제품 `rate_options[]`에 disclosure_id/rate_option_id, 금리·기간·유형·상환·단위·근거. Policy `benefits[]`에 benefit_id/type/원문 및 확인된 정량 필드. 유효한 근거 참조만 사용한다. v3 호환을 위해 필드가 없는 경우 null 또는 생략하며 허구 ID 생성 금지. 현재 보고서에서 확인되지 않은 근거 필드는 실제 조회 가능한 원본 노드 참조로 명시하거나 미확인으로 표시.

## 7. 반환 구조 및 Fund 연결

공통 AgentOutput 외피 그대로 사용: task_id, run_id, plan_revision, scenario_id, status, summary, data, evidence_refs, warnings, needed_fields. `data`에 아래 필드를 둔다. `candidate_id`는 task/run 내 고유이며 원본 ID를 보존한다. 검색 결과가 여러 작업으로 나뉘면 `agent_results[task_id]`가 그룹 경계다. 별도 후보 장부 없음.

```json
{
  "mode": "mixed",
  "candidates": [],
  "facts": [],
  "search_meta": {
    "strategy": "structured_conditions",
    "outcome": "partial",
    "candidate_limit": 3,
    "retrieved_count": 10,
    "reviewed_count": 8,
    "selected_count": 0,
    "unresolved_conditions": ["가입 당시 해지 특약 미확인"]
  }
}
```

위는 구조 예시이며 실제 실행 결과가 아니다. `candidates`와 `facts`는 완료/조건부/실패 모두 배열로 명확히 제공한다(기존 Collector 최소 요구는 완료 candidates). facts 모드/미발견은 candidates=[]. recommendations에서 후보의 속성은 candidates에만 유지하고 동일 값을 facts에 중복 복제하지 않는다. mixed는 후보와 별도 기존 계약 등 필요한 사실만 facts에 반환한다.

| 후보 공통 | 상세 |
|---|---|
| 식별 | candidate_id, product_id 또는 policy_id, name, product_type 또는 policy_category, rank, summary_reason |
| 판단 | eligibility.status (`eligible`/`needs_check`/`ineligible`), matched_conditions, unverified_conditions, checks, availability |
| Product | 선택 `selected_rate_option_id`, 동일 공시 disclosure_id, key_attributes.rate_options[], 금리 basis, 기간/한도, 가입·우대 조건, 가입 방식, 검증 링크 |
| Policy | key_attributes.benefits[]: benefit_id, 유형, 금액/비율/주기/기간/한도, amount_kind(확정 원문/최대/추정 등), 수혜/중복/환수 조건, 신청 상태·링크 |
| 수치 | `value,unit,as_of(해당 시),evidence_ref,value_kind`의 근거 연결. 개인 계약과 공시 구분 |

Fact 최소 계약: `fact_id`, `entity_ref:{kind,id}`, `field`, `status` (`verified`/`user_reported`/`unknown`/`conflicting`), `value`(미확인 null), `unit?`, `as_of?`, `evidence_ref?`, `source_kind` (`contract_snapshot`/`catalog`/`policy_record`/`user_report`), `baseline_ref?`. 개인 계약과 카탈로그의 수치를 혼동하지 않는다. `verified`에는 실제 조회 가능한 근거; user_reported는 실제 기관 확인이 아닌 사용자 진술. 예시:

```json
{
  "fact_id": "fact_h1_rate",
  "entity_ref": {"kind": "holding_id", "id": "h1"},
  "field": "annual_rate_pct",
  "status": "user_reported",
  "value": 3.0,
  "unit": "%/year",
  "source_kind": "user_report"
}
```

같은 계약의 `early_termination_terms`, `principal_krw`, 신규 금리 옵션 등이 미확인이라면 Fund에서 조건부 계산만 수행한다. 현재 공시 금리로 가입 당시 계약을 덮어쓰지 않는다. Policy 혜택 지급액을 LLM이 텍스트에서 추출할 때 원문 및 근거/단위/주기를 보존하고, 근거 부족 시 수치를 비운다. Fund만 총 수령액·복리·원리금·지원금과 현금흐름을 계산한다. 후보군의 모든 상품을 동시에 가입한 것으로 계산하거나 모든 조합을 자동 열거하지 않는다. 기존 수혜금/납입액/원금/부채 대표값과 상세를 중복 계상하지 않는다.

| status | search_meta.outcome | 의미 / 처리 |
|---|---|---|
| completed | found | 유효 후보/사실 발견 |
| completed | partial | 일부 사실/조건 미확인, 확인된 부분만 사용 |
| completed | no_match | 실제 조회했지만 지정 범위 내 후보/사실 없음 |
| completed | unsupported_scope | DB 미지원 유형 또는 검증 불가 검색 범위, 범위 안내 |
| needs_input | insufficient_input | 작업 진행을 막는 필수 정보만 질문, 기존 canonical needed_fields 사용; 특정 계약 ID 모호성은 Supervisor 질문 |
| failed | error | DB/API/계약 오류, 제한 재실행 |

`eligibility.status=needs_check`는 후보별 자격 미확인으로 작업 `needs_input`과 다르다. `no_match`/unsupported/partial은 후속 Fund가 없는 금리나 지원금을 임의 가정할 권한을 부여하지 않는다. Collector/최종 응답에서 부족 원인을 전달한다. 같은 조건의 반복 검색은 금지하며 반려 피드백은 기존 run_id/plan_revision 계약으로 처리한다.

## 8. Supervisor / Dispatcher 변경 파일

| 파일 | 변경 |
|---|---|
| `agent/supervisor/contracts.py` + LLM 스키마 생성 위치 | TaskDraft 검색 지시, 검증/정규화, 작업 비교 서명에 search_spec 포함 |
| `agent/supervisor/llm/prompts.py` | 동일 호출로 목적별 작업·검색 모드·명시 조건 생성, 기본값 반복 금지 |
| `agent/supervisor/candidate_budget.py` | 위 목적별 배정 및 facts 0, 별도 fact_limit 검증; 기존 old revision 무효화 |
| `agent/graph/workflow.py`, `workflow_control.py` | authoritative 지시 주입, 모드/결과 검증, 선행 결과/분기 범위 유지 |
| `agent/supervisor/tools/profile_fields.py`, `profile_inspection.py`, `scenarios.py` | 프로필 신규 필드/참조, 검증 스냅샷 재사용, 대출 가상 행동; Profile 담당과 합의 |
| `node_agents/search/*` 및 도메인 폴더 | v3 → v4, 지시 검증, 적합성/사실 반환, 모드별 후보 제한 |
| `agent/graph/runtime.py` 및 인증된 API 서비스 | 실제 searcher 및 요청별 인증 포트 주입, 미등록 작업 skip 유지, Langfuse 추적 연동 |

계획 변경 시 search_spec의 정규화된 값(대상/조건/정렬/모드/비교 참조 포함)을 변경 검출에 포함. 동일 revision 재실행은 기존 규칙 유지; 조건 변경은 새 revision 및 영향 결과 무효화. 기존 최대 12 작업, 3분기, Reason/Tool/재계획 한도 보존. Langfuse에는 검색 목적·개수·지연·오류 코드 중심으로 남기고 민감 원문/전체 프로필·계좌 정보 및 검색 후보 전체를 기본 저장하지 않는다. v3 raw HTTP LLM의 자동 trace 여부는 별도 확인한다. 80,000 bytes 컨텍스트 초기 상한 유지 또는 담당자 합의 후 조정; 초과는 명시 실패/요약 재계획, 중요한 제약을 잘라내지 않는다.

## 9. 수용 테스트 (구현 전 계획)

| ID | 지시/상황 | 합격 기준 |
|---|---|---|
| S01 | 12개월 기본금리 4% 이상 적금 | 3%·6개월 옵션 제외, 동일 option에 조건 충족 |
| S02 | 최고 우대금리 우선 / 낮은 대출 금리 | 지시 정렬 우선, 비교 가능한 금리 basis 구분 |
| S03 | 기존 3% 적금보다 높은 기본금리 | 검증한 계약 참조로 gt 3 적용, 3.0 제외 |
| S04 | 대출 제외하고 적금 / 정책 중 현금지원만 | 배제 조건 준수, 미확인 유형 확정 금지 |
| S05 | 대출 3개 + 적금 3개 | 같은 분기 2 작업, product 총 6 |
| S06 | 3분기 각각 추천 / 세 유형 각각 | 2+2+2, 공통 작업 중복 집계 없음 |
| S07 | 기존 적금 해지 조건 조사 | facts, candidates=[], 추천 예산 소비 0, 과거 계약 허용 |
| S08 | 기존 조건+신규 적금 | mixed 또는 facts+recommendations, 사실/후보 분리 |
| S09 | 정책 날짜 미상·나이 0·지역 미확인 | 무조건 탈락/적격 확정 금지, 조건부 구분 |
| S10 | 정책 50개 중 필터 통과 2개 | 제한 확장 가능, 미확인 조건 임의 완화/억지 3개 금지 |
| S11 | 신용대출 검색(현재 미적재) | unsupported_scope, 전세대출로 대체 금지 |
| S12 | 검색기/LLM이 위반 후보 반환 | Python 재검증으로 제외/반려, ID·근거·상한 확인 |
| S13 | 같은 이름 다른 금융기관, 다른 분기의 보유상품 | 정확 ID 검증·분기 격리, 모호하면 확인 |
| S14 | 정책 수혜 이력 및 중복 혜택 | 사용자 계약/지원 사실과 정책 원문 대조, 중복 합산 금지 |
| S15 | 조건 수정, 재시도, DB 오류 | revision/run 검증, no_match/failed 분리, 제한 반복 |

기존 v3 모의 단위 테스트 33개 통과 기록은 v3의 결과이지 v4 합격이 아니다. 실제 검색기/Neo4j 및 OpenAI 호출, PostgreSQL 스냅샷, 전체 LangGraph와 Fund/Evidence 통합은 아직 검증되지 않았다. 단위→모의 연결→실 DB read-only→소규모 실제 모델 평가 순으로 검증한다. 초기 10/50/100/3/6/사실 한도는 평가 후 조정한다.


## 10. v4.1 구현 범위 및 개별 문서

- [금융상품 에이전트](Financial_Product_Agent_설계안.md), [정책 에이전트](Policy_Agent_설계안.md), [Supervisor 개정](../history/Supervisor_개정안_v30.md), [State 개정](../architecture/State_설계안_v4.1.md).
- 완성 코드는 agent/contracts/search_spec.py, 두 Agent, 공통 engine/validation/selector/bindings 및 Supervisor 개정 파일을 포함한다. searcher는 주입 포트이고 v4.3에 실제 Neo4j 기본 구현을 추가했다. 인증 DB baseline 생성/실제 저장과 Fund/Evidence의 세부 소비 로직은 담당자 연동이 필요하다.
- 검색 전 LLM 0회. LLM은 전체 통과 후보에서 적합 ID를 review_limit(최대 10)까지 반환하고 Python이 정렬 후 candidate_limit까지 선택한다. facts 모드는 LLM 없이 조회 결과를 사용. 필요한 사실의 원문 해석/추출은 검색기 또는 후속 Evidence의 책임이며 불확실한 값은 partial.
- 매칭지원금은 단순 명시 원문만 구조화하는 제한적 규칙이 포함되어 있다. 복합 구간/최대/차등 지원 등은 원문 유지 후 추가 검증. 정량 조건 및 실제 quote 연결을 검사해도 LLM 의미 판단 자체는 완전하게 보장하지 않는다.
- 대출과 예·적금은 한 추천 목적의 product_types로 섞지 않는다. 공통 분기 추천은 이번 구현에서 금지하고 기존 공통 facts만 허용. 기존 v3 테스트/과거 Supervisor mock 계획에 search_spec 계약을 반영해야 한다.


**v4.2 연결 기준:** 각 `*_agent_main.py`의 `build_*_binding`이 운영 연결을 담당하고 `build_search_bindings`는 두 연결을 조합한다. 개발용 콘솔은 같은 엔진 팩토리를 호출한다. v4.3 runtime은 두 검색 Agent를 실제 등록한다. 개인 인증 프로필 포트는 별도이다. 실행 ID와 State 계약은 v4.1과 동일하다.

## v4.3 실제 실행 연결

- `neo4j_searcher.py`: 백엔드 .env로 읽기 전용 Driver, 상품 유형별 정형 조건 검사/Top10/일괄 원문 조회, 정책 벡터 50→100 및 원문 조회, 요청된 사실의 정확 ID/이름 조회. `runtime.py`는 `build_workflow(agents=build_search_bindings())`로 실제 두 Agent를 등록하고 기존 Langfuse 설정을 유지한다.
- standalone은 질문→LLM search_spec→검색→LLM 검토. 운영에서는 Supervisor search_spec이 이미 있으므로 계획 재호출 없음. `--fixture`는 명시적 선택만 가능, 실패 시 대체 금지. 실제 모델/임베딩 사용량 발생. `:json`으로 AgentOutput 열람.
- 데이터 범위/날짜/정형 조건의 미확인은 partial 및 경고. 지역 코드북 미확인으로 지역 하드 필터는 미지원. 실제 Evidence 노드 ID와 `neo4j:<label>:<URL-encoded-id>#<property>` 직접 그래프 근거 참조를 구별한다. Evidence 검증 담당은 후자도 label/id/property 허용 목록으로 조회해야 한다.
- 상위 MainState와 search_spec/facts/candidates 계약은 유지. LLM 검토 문맥 크기를 제한하며 잘린 원문은 경고한다. 실제 PostgreSQL 인증 포트와 Fund/Evidence/최종 응답은 기존 별도 개발 범위.
- 실 DB와 실 API 실행은 이 환경에서 검증하지 못했다. 기존 v4.2 회귀 및 DB/API 모의 응답으로 확인했다.
