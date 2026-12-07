# 청년 금융 Multi-Agent State 설계안 v4.1

> 2026-11-30 · v29 Supervisor/main ec0d0c8 및 v4 검색·프로필 합의안을 기준으로 작성. 최상위 State 계약은 보존, 내부 검색·계약 참조 확장. 기존 상세 `State_설계안.md`와 `멀티에이전트_설계안.md`는 기존 설계 이력으로 보존하며, 이 문서와 충돌하는 검색·프로필 계약은 이 문서가 우선한다. 이 문서는 현재 변경된 구조를 독립적으로 확인하기 위한 통합 요약 정본이다.

## 1. 공통 원칙

LangGraph 상위 그래프와 Supervisor 내부 Profile/Memory는 유지한다. 에이전트는 자신의 Local State/입출력만 사용한다. 사용자 정본 DB와 현재 상담 State는 구분하고 영속 쓰기는 별도 승인 서비스에 맡긴다. 정책/금융상품/Fund/Evidence/Reflection의 역할 분리. Housing Agent는 없으며 주택 마련은 사용자 목표다. 사용자 개인정보 전체, 검색 10개 원문, 벡터, 거래 원장, 계좌번호, 인증 토큰은 MainState/LLM 프롬프트에 보존하지 않는다.

## 2. 최상위 20개 Key (변경 없음)

| 그룹 | 키 | 역할 및 소유자 |
|---|---|---|
| 상담 | `messages` | 메시지 reducer, 사용자 입력/응답 |
| 상담 | `conversation_summary` | 필요시 이전 대화 요약 |
| 상담 | `consultation_id` | 상담 식별 |
| 상담 | `turn_id` | 요청/추가 입력 재개 식별 |
| 상담 | `phase` | 흐름 제어 |
| 프로필 | `basic_profile` | 실제 기본 프로필/목표의 부분 스냅샷 |
| 프로필 | `financial_profile` | 실제 금융 대표값 및 선택 상세 스냅샷 |
| 계획 | `scenario_state` | 검증된 실제 baseline + 가상 분기 |
| 계획 | `memory` | 관련 과거 상담·선호, 실제 계약의 정본 아님 |
| 계획 | `intent` | 목적, 실제 일회성 supplied_values, operation/analysis_mode |
| 계획 | `execution_plan` | revision, tasks[], review_retry_count |
| 계획 | `pending_input` | 필요한 추가 질문, 대상/분기/해결 상태 |
| 결과 | `agent_results` | Collector가 수락한 task별 최신 Envelope |
| 결과 | `review_results` | run별 Evidence/Reflection 검수 결과 |
| 결과 | `superseded_results` | 무효화된 결과의 참조·반려 이유 |
| 결과 | `final_advice` | 검증 후 최종 조언 및 후보/사실/계산 참조 |
| 결과 | `post_response` | 선택적 후속 요청·대시보드/A/B 상태 |
| 저장 | `basic_profile_changes` | 승인 대기 기본 프로필 변경 후보 |
| 저장 | `financial_profile_changes` | 승인 대기 금융 프로필 변경 후보 |
| 저장 | `memory_candidates` | 응답 이후 선택적 장기기억 후보 |

별도 내부 `agent_outbox`는 기존 병렬 결과 수집 reducer/RESET_OUTBOX 사용. 전문 Agent는 `agent_results`를 직접 쓰지 않는다. 개발용 `workflow_report`는 내부 확장 채널이며 공용 20개 Key에 추가하지 않는다.

## 3. 프로필 논리 스키마

`basic_profile`: birth_date, region_sido, region_sigungu, employment_status, has_regular_income, household_size, owns_home, marital_status, risk_tolerance, goals, snapshot_at, version. 나이는 상담 기준일의 View 전용(age), 생년월일을 역산하여 저장하지 않는다. Goal의 기존 goal_id/status/target_amount_krw/target_date 및 정밀도 계약 유지.

`financial_profile`: 월 세후소득(`monthly_net_income_krw`), 연 세전소득(`annual_gross_income_krw`), 월 생활비(`monthly_living_expenses_krw`), `total_assets_krw`, `available_assets_krw`, `total_debt_krw`, `monthly_debt_payment_krw`, 선택 `holdings`, `liabilities`, 신규 `policy_benefits`, snapshot_at/version. 기본 프로필에 가입상품을 넣지 않는다.

| 상세 목록 | 기존 필수 및 추가 선택 정보 |
|---|---|
| `holdings[]` | holding_id, product_type, status; product_ref/name/institution_name/rate_option_ref, balance_krw/principal_krw/monthly_contribution_krw, annual_rate_pct/rate_type, opened_at/maturity_date, contract_snapshot_ref, early_termination_terms |
| `liabilities[]` | liability_id, liability_type, status; product_ref/name/institution_name/rate_option_ref, balance_krw/original_principal_krw/monthly_payment_krw, annual_rate_pct/rate_type, repayment_method/opened_at/maturity_date, contract_snapshot_ref, early_repayment_terms |
| `policy_benefits[]` | enrollment_id, status; policy_ref/benefit_ref/policy_name, benefit_type/amount_krw/payment_frequency/start_date/end_date, contract_snapshot_ref |

실제 필드명 `product_name`/`institution_name` 등은 [Profile_Agent_변경요청서.md](../agents/profile/Profile_Agent_변경요청서.md)을 따른다. 사용자 계약 정본은 인증 사용자 저장 서비스(PostgreSQL 연동 기준), 공개 카탈로그는 Neo4j. 개인 실제 금리를 현재 공시로 갱신하지 않는다. 참조가 확인되지 않으면 null. null=미확인, 키 없음=미로딩, []=등록 상세 없음, 0=확인된 영 값. 목록 비어 있음이 전체 자산/부채/수혜 0을 뜻하지 않는다. 프로필 필드 검증의 코드 패치는 포함하지만 실제 DB 마이그레이션/등록 및 저장 서비스는 담당자에게 전달한다.

## 4. 의도와 분기

`intent.supplied_values`는 실제 이번 상담의 평면 대표값, 저장 변경은 승인 후보, 가상 값은 분기 overrides/assumptions. 상세 목록 전체를 supplied/overrides로 덮어쓰지 않는다. `scenario_state.baseline_ref`는 인증 조회 서비스가 발급/검증한 동일 시점의 실제 보유/부채/수혜 참조. 분기는 최대 3개, 동일 평가 기간. 아래는 가상 예시:

```json
{"baseline_ref":"snapshot_example","scenarios":[
 {"id":"keep","label":"유지","overrides":{},"assumptions":{"horizon_months":12,"holding_actions":[{"action":"keep","holding_ref":"h1"}]}},
 {"id":"switch","label":"교체","overrides":{},"assumptions":{"horizon_months":12,"holding_actions":[{"action":"terminate","holding_ref":"h1"},{"action":"subscribe","target_criteria":{"product_type":"savings","term_months":12},"status":"hypothetical"}]}}
]}
```

`liability_actions` 추가: keep/repay(검증된 active liability_ref), repay amount_krw 또는 repay_all=true, borrow(신규 가상 target_criteria). 실제 거래 아님. 기존 가입/상환을 확인하지 못했을 때 ID를 발급한 것으로 가정하지 않는다. `horizon_months`와 신규 계약의 term_months를 구분한다. `allocation_pct` 기존 합계 및 비교 규칙 유지.

`pending_input`: id/question/fields/target/status/scenario_id/answers(검증 후), 필수 누락만 질문. Profile/전문 Agent가 질문을 직접 사용자에게 보내지 않고 Supervisor가 결정. `*_profile_changes`는 change_id/domain/field/value 등 승인 후보, 실제 저장 시 인증·버전·멱등성 검증 후 재조회. 가상 행동이나 추천 수락은 실제 가입/신청/저장 아님.

## 5. 실행 계획

`execution_plan={revision,review_retry_count,tasks[]}`. `task_id,agent,objective,depends_on,scenario_id,status,run_id` 기존 필드 유지. 검색만 `search_spec`, `candidate_limit`, facts/mixed에 `fact_limit` 추가. Fund는 금지.

```json
{"revision":1,"review_retry_count":0,"tasks":[
 {"task_id":"loan","agent":"product","objective":"낮은 전세대출 금리","scenario_id":null,"depends_on":[],"search_spec":{"mode":"recommendations","product_types":["loan"]},"candidate_limit":3,"status":"pending","run_id":null},
 {"task_id":"saving","agent":"product","objective":"높은 기본금리 적금","scenario_id":null,"depends_on":[],"search_spec":{"mode":"recommendations","product_types":["savings"]},"candidate_limit":3,"status":"pending","run_id":null},
 {"task_id":"policy","agent":"policy","objective":"정부 저축 매칭 지원","scenario_id":null,"depends_on":[],"search_spec":{"mode":"recommendations","semantic_query":"청년 저축 정부 매칭지원"},"candidate_limit":3,"status":"pending","run_id":null}
]}
```

작업별 후보 그룹은 task_id. Product 전체 6/Policy 전체 6, 독립 목적 최대 3. 사실 조회 0 및 10 대상/30 fact 레코드. 기존 최대 12 task, 3 scenario, 재실행/검수 상한 유지. 같은 분기 내 대출·적금 3+3 가능. 공통 검색은 분기 무관 사실 조회에 한정. search_spec 변경은 revision 증가 및 구 결과 무효화. `run_id`는 Dispatch 시 발급. 예산은 코드가 결정한다.

## 6. 전문 입력과 결과

`AgentInput`: task_id/run_id/plan_revision/scenario_id/objective/user_query/profile_view/upstream_results?/extra_answers?/prior_advice?/revision_feedback?. 검색 확장 입력만 search_spec/candidate_limit/fact_limit. Dispatcher는 인증된 실제값 → 일회성 supplied → 해당 분기 overrides, 필요한 레코드와 가상 행동/기준 참조만 투영. 검증된 보충 답변은 작업 범위 내 누락값만 보완. 전체 State/다른 분기 결과/전체 사용자 질문을 검색기나 LLM에 그대로 전달하지 않는다.

`AgentOutput`: task_id/run_id/plan_revision/scenario_id/status(completed/needs_input/failed)/summary/data/evidence_refs/warnings/needed_fields. 기존 공통 외피 변경 없음.

```json
{"mode":"mixed","candidates":[],"facts":[],"search_meta":{"strategy":"structured_conditions","outcome":"partial","candidate_limit":3,"retrieved_count":10,"reviewed_count":8,"selected_count":0,"unknown_filter_count":1,"excluded_count":2,"fact_count":0,"resolved_filters":[]}}
```

검색 결과의 `candidates`와 `facts`는 별도 배열. `data.mode`는 서버 작업 지시와 동일. facts는 후보 배열 빈 값. `search_meta.outcome`은 found/partial/no_match/unsupported_scope, 필수값 부족 insufficient_input, 실패 error. 적합 후보가 적으면 임의 채우지 않는다. `eligibility`에는 eligible/needs_check/ineligible 판정과 검사·근거; ineligible 추천 금지.

상품 후보의 `selected_rate_option_id`, disclosure_id(확인 시), `key_attributes.rate_options`의 선택 옵션, 금리 basis/단위/근거를 보존. 정책 후보는 `key_attributes.benefits[]`에 지원 유형/납입 조건/지원 금액/적립 및 지급 시점/기간/근거를 확인 가능한 범위만 보존. 정책형 적금의 기여금은 정책 혜택이며 연이율이 아니다. 정책과 금융상품 링크는 검증된 경우만. Fact는 entity_ref:{kind,id}, field, status, value, source_kind, unit/as_of/evidence_ref/baseline_ref(해당 시). 개인 계약 기록값을 현재 공시와 혼동하지 않는다.

## 7. 수집, 계산, 검수 및 최종 출력

Collector는 실행 ID/revision/시나리오, 결과 모드, 후보/사실 한도, 원본 ID와 상태를 확인하여 `agent_results[task_id]`에 수락. Fund는 필요한 `depends_on` 결과만 읽고 숫자 단위/시점/근거를 검증한다. 동일 평가기간에서 기존 원금/해지 환급액/부채 원금/월 납입/정부 지원금/세금/수수료 중복 반영 금지. 월 지급과 만기 지급을 구분. 대출 원금은 수익 아님. 후보 3개를 동시에 가입한 것으로 계산하지 않는다. 없는 값은 assumed/conditional 또는 unknown 구분. `review_results`는 Evidence/Reflection을 분리하며 현재 run에 반려가 발생할 때 `superseded_results`에 필요한 메타만 보존. Final Advice는 검증된 후보/사실/계산 참조와 조건을 표시하고 Renderer는 기존 대시보드 계약을 유지. Memory는 추천/상담 기록이지 개인 계약의 근거가 아니다.

## 8. 수용 기준

1. 최상위 State 키 변화 없음, 실제/가상/일회성/저장 분리, 분기 격리.
2. Product 12개월 기본금리 4% 이상에서 동일 옵션의 조건 위반/미확인 제거.
3. 정책 매칭 기여금이 공시금리나 당장 사용 가능한 월소득으로 변환되지 않음.
4. 대출+적금 각 3개 가능, 사실 조회는 0 슬롯 및 별도 한도. 정책 후보/사실 출처 유지.
5. search_spec 변경 revision, 누락 legacy 신규 계획 차단, 실제 run ID·모드·한도 검사.
6. 프로필 선택 필드, 실제 baseline 검증, 가상 대출 액션에 실제 거래·저장 없음.
7. 실제 검색기/프로필 서비스/LLM/Fund/Evidence/Reflection 통합은 설치 후 테스트. 패치 자체는 전체 운영 준비 완료를 의미하지 않는다.
