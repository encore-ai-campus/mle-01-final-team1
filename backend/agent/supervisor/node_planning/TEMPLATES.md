# 노드 연결 계획 템플릿 카탈로그

등록 35종. 실행 코드의 registry/compiler/recipes에서 자동 생성한 **예시 기반 구조**입니다. 실제로 발행하는 TaskDraft는 원래 MainState 검증을 통과해야 합니다. 입력 금액과 상품명은 문서용 가상 예시입니다.

## 전체 연결 목록

| 템플릿 ID | 상담 유형 | 경로 | 전문 작업 연결 (Wave 순) |
|---|---|---|---|
| `general` | 금융 개념 설명 | `direct_if_validated` | compose_general |
| `public_rate` | 공개 금융상품 금리 조회 | `direct_if_validated` | product:rate_search |
| `saving_recommendation` | 맞춤 적금 추천 | `direct_if_validated` | product:product_search + fund:principal_check → fund:candidate_calculation |
| `deposit_allocation` | 목돈·비상금 분리 예금 | `direct_if_validated` | product:product_search + fund:principal_check → fund:candidate_calculation |
| `loan_eligibility` | 전세/기타 대출 자격 검토 | `recipe_guided` | product:loan_search + fund:loan_need |
| `policy_eligibility` | 정책 검색·자격 판단 | `direct_if_validated` | policy:policy_search |
| `product_policy_combination` | 상품·정책 병행 활용 | `direct_if_validated` | product:product_search + fund:principal_check + policy:policy_search → fund:candidate_calculation |
| `context_correction` | 이전 상담 설명·오해 정정 | `protected_adaptive` | load_verified_prior_advice_then_explain |
| `multi_goal_planning` | 다중 목표 저축 | `direct_if_validated` | product:goal_1_search + product:goal_2_search → fund:goal_1_fund + fund:goal_2_fund |
| `maintain_and_add` | 기존 계약 유지 및 추가 가입 | `direct_if_validated` | fund:existing_keep + product:new_search → fund:new_candidate |
| `contract_switch` | 적금 유지 vs 해지 후 전환 | `direct_if_validated` | fund:keep_projection + product:early_terms + product:replacement_deposit + product:replacement_saving → fund:switch_projection |
| `deposit_switch` | 예금 유지 vs 해지 후 재예치 | `recipe_guided` | fund:keep_projection + product:early_terms + product:replacement_deposit → fund:switch_projection |
| `policy_switch` | 기존 계약 vs 정책금융 전환 | `recipe_guided` | fund:keep_projection + product:early_terms + policy:replacement_policy → fund:switch_projection |
| `loan_repayment` | 대출 유지 vs 조기 상환 | `recipe_guided` | fund:baseline_fund + fund:alternative_fund |
| `loan_refinance` | 대출 유지 vs 대환 | `recipe_guided` | fund:baseline_fund + product:alternative_search → fund:alternative_fund |
| `debt_vs_savings` | 부채 상환 vs 저축 | `recipe_guided` | product:baseline_search + fund:alternative_fund → fund:baseline_fund |
| `financial_goal` | 단일 금융 목표 계획 | `recipe_guided` | fund:goal_plan |
| `liquidity_crisis` | 긴급 유동자금 마련 | `recipe_guided` | fund:baseline_fund + fund:alternative_fund |
| `contract_maturity` | 만기 후 재운용 | `recipe_guided` | fund:baseline_fund + product:alternative_search → fund:alternative_fund |
| `budget_reallocation` | 소득·지출 변화와 재배분 | `recipe_guided` | fund:baseline_fund + fund:alternative_fund |
| `policy_portfolio` | 복수 정책 활용 | `recipe_guided` | policy:policy_search |
| `profile_update` | 프로필 변경 요청 | `protected_adaptive` | prepare_profile_change_then_approval |
| `custom` | 비정형·혼합 상담 | `protected_adaptive` | adaptive_planning_required |
| `simple_calculation` | 입력 조건으로 적금·예금 이자 계산 | `fund_only_if_validated` | fund:calculation |
| `savings_principal` | 적금 원금 계산 | `fund_only_if_validated` | fund:calculation |
| `deposit_allocation_calculation` | 보유금과 비상금 분리 계산 | `fund_only_if_validated` | fund:calculation |
| `loan_payment_calculation` | 가정 대출의 상환액 계산 | `fund_only_if_validated` | fund:calculation |
| `cashflow_calculation` | 월 현금흐름 계산 | `fund_only_if_validated` | fund:calculation |
| `net_worth_calculation` | 순자산 계산 | `fund_only_if_validated` | fund:calculation |
| `debt_burden_calculation` | 월 부채 상환 부담률 계산 | `fund_only_if_validated` | fund:calculation |
| `housing_gap_calculation` | 전세보증금 부족액 산술 계산 | `fund_only_if_validated` | fund:calculation |
| `goal_gap_calculation` | 목표자금 부족액 계산 | `fund_only_if_validated` | fund:calculation |
| `fixed_rate_comparison` | 지정 금리 두 가지의 만기금 비교 | `fund_only_if_validated` | fund:rate_a_calculation + fund:rate_b_calculation |
| `product_facts_lookup` | 특정 금융상품 공개 조건 조회 | `product_only_if_validated` | product:public_facts |
| `policy_facts_lookup` | 특정 정책 공개 내용 조회 | `policy_only_if_validated` | policy:public_facts |

## 상세 템플릿

### `general` — 금융 개념 설명

- 예시: 예금과 적금의 차이가 뭐야?
- 실행 방식: `direct_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - compose_general

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe general`

### `public_rate` — 공개 금융상품 금리 조회

- 예시: 금리 높은 적금 3개 추천해줘
- 실행 방식: `direct_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - Wave 1 / `rate_search` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe public_rate`

### `saving_recommendation` — 맞춤 적금 추천

- 예시: 매달 30만원씩 1년 동안 저축하고 싶어. 적금 추천해줘.
- 실행 방식: `direct_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.employment_status`, `financial_profile.monthly_net_income_krw`, `financial_profile.holdings`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 월 신규 저축 가능액 (`monthly_contribution_krw`), 희망 저축 기간 (`term_months`)
- 사전 준비된 연결:
  - Wave 1 / `product_search` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 1 / `principal_check` → `fund` / 분기 `single` / 선행 `없음`
  - Wave 2 / `candidate_calculation` → `fund` / 분기 `single` / 선행 `product_search`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe saving_recommendation`

### `deposit_allocation` — 목돈·비상금 분리 예금

- 예시: 보유자금 1000만원, 비상금 300만원, 1년 동안 예치할 계획이야. 예금 추천해줘.
- 실행 방식: `direct_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.employment_status`, `financial_profile.monthly_net_income_krw`, `financial_profile.available_assets_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 운용할 보유자금 (`deposit_total_krw`), 별도 비상금 (`emergency_reserve_krw`), 희망 예치 기간 (`term_months`)
- 사전 준비된 연결:
  - Wave 1 / `product_search` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 1 / `principal_check` → `fund` / 분기 `single` / 선행 `없음`
  - Wave 2 / `candidate_calculation` → `fund` / 분기 `single` / 선행 `product_search`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe deposit_allocation`

### `loan_eligibility` — 전세/기타 대출 자격 검토

- 예시: 전세보증금 1억원이고 자기자금 4000만원이야. 전세 대출 추천해줘.
- 실행 방식: `recipe_guided`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.employment_status`, `financial_profile.monthly_net_income_krw`, `basic_profile.owns_home`, `basic_profile.region_sido`, `basic_profile.region_sigungu`, `financial_profile.annual_gross_income_krw`, `financial_profile.liabilities`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 전세보증금 (`jeonse_deposit_krw`), 전세에 사용할 자기자금 (`own_funds_krw`)
- 사전 준비된 연결:
  - Wave 1 / `loan_search` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 1 / `loan_need` → `fund` / 분기 `single` / 선행 `없음`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe loan_eligibility`

### `policy_eligibility` — 정책 검색·자격 판단

- 예시: 나에게 맞는 청년 지원정책 알려줘.
- 실행 방식: `direct_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.region_sido`, `basic_profile.region_sigungu`, `basic_profile.employment_status`, `basic_profile.household_size`, `financial_profile.annual_gross_income_krw`, `financial_profile.policy_benefits`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - Wave 1 / `policy_search` → `policy` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe policy_eligibility`

### `product_policy_combination` — 상품·정책 병행 활용

- 예시: 매달 30만원씩 1년 동안 저축하고 싶은데 적금과 청년 지원정책 함께 추천해줘.
- 실행 방식: `direct_if_validated`
- 시나리오: `complementary` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.employment_status`, `financial_profile.monthly_net_income_krw`, `basic_profile.region_sido`, `basic_profile.region_sigungu`, `basic_profile.household_size`, `financial_profile.annual_gross_income_krw`, `financial_profile.policy_benefits`, `financial_profile.holdings`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 월 신규 저축 가능액 (`monthly_contribution_krw`), 희망 저축 기간 (`term_months`)
- 사전 준비된 연결:
  - Wave 1 / `product_search` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 1 / `principal_check` → `fund` / 분기 `single` / 선행 `없음`
  - Wave 1 / `policy_search` → `policy` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 2 / `candidate_calculation` → `fund` / 분기 `single` / 선행 `product_search`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe product_policy_combination`

### `context_correction` — 이전 상담 설명·오해 정정

- 예시: 아까 그 정책 지원금과 적금 만기금은 같은 돈이야?
- 실행 방식: `protected_adaptive`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - load_verified_prior_advice_then_explain

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe context_correction`

### `multi_goal_planning` — 다중 목표 저축

- 예시: 매달 최대 100만원까지 저축할 수 있어. 모아둔 돈은 없어. 1년 뒤 여행자금 300만원, 2년 뒤 독립자금 2000만원을 모으고 싶어.
- 실행 방식: `direct_if_validated`
- 시나리오: `roadmap` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.employment_status`, `financial_profile.monthly_net_income_krw`, `basic_profile.goals`, `financial_profile.available_assets_krw`, `financial_profile.holdings`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 목표별 이름·금액·기한 (`goals`), 전체 월 저축 예산 (`monthly_budget_krw`), 목표에 배정 가능한 초기 저축액 (`initial_savings_krw`)
- 사전 준비된 연결:
  - Wave 1 / `goal_1_search` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 1 / `goal_2_search` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 2 / `goal_1_fund` → `fund` / 분기 `single` / 선행 `goal_1_search`
  - Wave 2 / `goal_2_fund` → `fund` / 분기 `single` / 선행 `goal_2_search`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe multi_goal_planning`

### `maintain_and_add` — 기존 계약 유지 및 추가 가입

- 예시: 기존 가상 정기적금에 월 30만원씩 납입하고 있어. 그대로 유지하고 추가로 매달 20만원 더 저축할 수 있어.
- 실행 방식: `direct_if_validated`
- 시나리오: `complementary` / 경제 전략 분기 없음
- Profile: `financial_profile.holdings`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 기존 계약 상품명 (`contract_name`), 현재 납입 원금 (`contract_principal_krw`), 기존 계약 전체 기간 (`contract_term_months`), 이미 납입한 기간 (`contract_elapsed_months`), 기존 월 납입액 (`contract_monthly_krw`), 추가 월 저축 가능액 (`additional_monthly_krw`)
- 사전 준비된 연결:
  - Wave 1 / `existing_keep` → `fund` / 분기 `single` / 선행 `없음`
  - Wave 1 / `new_search` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 2 / `new_candidate` → `fund` / 분기 `single` / 선행 `new_search`
- 미리보기 전용 보충 fixture: contract_principal_krw, contract_term_months, contract_elapsed_months

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe maintain_and_add`

### `contract_switch` — 적금 유지 vs 해지 후 전환

- 예시: 기존 가상 정기적금을 해지하고 갈아탈지 앞으로 1년 동안 유지할지 비교해줘.
- 실행 방식: `direct_if_validated`
- 시나리오: `strategy_compare` / 기존 계약 유지, 해지 후 재운용
- Profile: `financial_profile.holdings`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 기존 계약 상품명 (`contract_name`), 현재 납입 원금 (`contract_principal_krw`), 기존 계약 전체 기간 (`contract_term_months`), 이미 납입한 기간 (`contract_elapsed_months`), 기존 월 납입액 (`contract_monthly_krw`), 비교 기간 (`horizon_months`)
- 사전 준비된 연결:
  - Wave 1 / `keep_projection` → `fund` / 분기 `keep` / 선행 `없음`
  - Wave 1 / `early_terms` → `product` / 분기 `switch` / 선행 `없음`
    - 검색 모드: `facts`
  - Wave 1 / `replacement_deposit` → `product` / 분기 `switch` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 1 / `replacement_saving` → `product` / 분기 `switch` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 2 / `switch_projection` → `fund` / 분기 `switch` / 선행 `early_terms + replacement_deposit + replacement_saving`
- 미리보기 전용 보충 fixture: contract_principal_krw, contract_term_months, contract_elapsed_months, contract_monthly_krw

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe contract_switch`

### `deposit_switch` — 예금 유지 vs 해지 후 재예치

- 예시: 기존 가상 정기예금을 유지할지 해지 후 다시 예치할지 비교해줘.
- 실행 방식: `recipe_guided`
- 시나리오: `strategy_compare` / 기존 계약 유지, 해지 후 재운용
- Profile: `financial_profile.holdings`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 기존 계약 상품명 (`contract_name`), 현재 납입 원금 (`contract_principal_krw`), 기존 계약 전체 기간 (`contract_term_months`), 이미 납입한 기간 (`contract_elapsed_months`), 비교 기간 (`horizon_months`)
- 사전 준비된 연결:
  - Wave 1 / `keep_projection` → `fund` / 분기 `keep` / 선행 `없음`
  - Wave 1 / `early_terms` → `product` / 분기 `switch` / 선행 `없음`
    - 검색 모드: `facts`
  - Wave 1 / `replacement_deposit` → `product` / 분기 `switch` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 2 / `switch_projection` → `fund` / 분기 `switch` / 선행 `early_terms + replacement_deposit`
- 미리보기 전용 보충 fixture: contract_principal_krw, contract_term_months, contract_elapsed_months, horizon_months

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe deposit_switch`

### `policy_switch` — 기존 계약 vs 정책금융 전환

- 예시: 기존 적금을 정책금융상품으로 전환할지 비교해줘.
- 실행 방식: `recipe_guided`
- 시나리오: `strategy_compare` / 기존 계약 유지, 정책금융상품으로 전환
- Profile: `financial_profile.holdings`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`, `basic_profile.birth_date`, `basic_profile.region_sido`, `basic_profile.region_sigungu`, `basic_profile.employment_status`, `basic_profile.household_size`, `financial_profile.annual_gross_income_krw`, `financial_profile.policy_benefits`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 기존 계약 상품명 (`contract_name`), 현재 납입 원금 (`contract_principal_krw`), 기존 계약 전체 기간 (`contract_term_months`), 이미 납입한 기간 (`contract_elapsed_months`), 기존 월 납입액 (`contract_monthly_krw`), 비교 기간 (`horizon_months`)
- 사전 준비된 연결:
  - Wave 1 / `keep_projection` → `fund` / 분기 `keep` / 선행 `없음`
  - Wave 1 / `early_terms` → `product` / 분기 `switch` / 선행 `없음`
    - 검색 모드: `facts`
  - Wave 1 / `replacement_policy` → `policy` / 분기 `switch` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 2 / `switch_projection` → `fund` / 분기 `switch` / 선행 `early_terms + replacement_policy`
- 미리보기 전용 보충 fixture: contract_name, contract_principal_krw, contract_term_months, contract_elapsed_months, contract_monthly_krw, horizon_months

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe policy_switch`

### `loan_repayment` — 대출 유지 vs 조기 상환

- 예시: 남은 대출 원금 1000만원인데 여유자금 300만원으로 조기상환할까?
- 실행 방식: `recipe_guided`
- 시나리오: `strategy_compare` / 기존 상환 유지, 조기상환
- Profile: `financial_profile.liabilities`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`, `financial_profile.monthly_debt_payment_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 남은 대출 원금 (`loan_balance_krw`), 상환에 사용할 자금 (`repayment_budget_krw`), 비교 기간 (`horizon_months`)
- 사전 준비된 연결:
  - Wave 1 / `baseline_fund` → `fund` / 분기 `baseline` / 선행 `없음`
  - Wave 1 / `alternative_fund` → `fund` / 분기 `alternative` / 선행 `없음`
- 미리보기 전용 보충 fixture: horizon_months

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe loan_repayment`

### `loan_refinance` — 대출 유지 vs 대환

- 예시: 대출잔액 1000만원인데 대환 대출이 나을까?
- 실행 방식: `recipe_guided`
- 시나리오: `strategy_compare` / 기존 대출 유지, 대환 대출
- Profile: `financial_profile.liabilities`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`, `financial_profile.monthly_debt_payment_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 남은 대출 원금 (`loan_balance_krw`), 비교 기간 (`horizon_months`)
- 사전 준비된 연결:
  - Wave 1 / `baseline_fund` → `fund` / 분기 `baseline` / 선행 `없음`
  - Wave 1 / `alternative_search` → `product` / 분기 `alternative` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 2 / `alternative_fund` → `fund` / 분기 `alternative` / 선행 `alternative_search`
- 미리보기 전용 보충 fixture: horizon_months

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe loan_refinance`

### `debt_vs_savings` — 부채 상환 vs 저축

- 예시: 매달 50만원까지 저축 가능해. 부채 상환과 적금 중 무엇이 나을까?
- 실행 방식: `recipe_guided`
- 시나리오: `strategy_compare` / 저축 우선, 부채 상환 우선
- Profile: `financial_profile.liabilities`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`, `financial_profile.monthly_debt_payment_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 월 여유자금 (`monthly_budget_krw`), 비교 기간 (`horizon_months`)
- 사전 준비된 연결:
  - Wave 1 / `baseline_search` → `product` / 분기 `baseline` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 1 / `alternative_fund` → `fund` / 분기 `alternative` / 선행 `없음`
  - Wave 2 / `baseline_fund` → `fund` / 분기 `baseline` / 선행 `baseline_search`
- 미리보기 전용 보충 fixture: horizon_months

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe debt_vs_savings`

### `financial_goal` — 단일 금융 목표 계획

- 예시: 목표금액 1000만원을 2년 안에 모으고 싶어.
- 실행 방식: `recipe_guided`
- 시나리오: `roadmap` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.employment_status`, `financial_profile.monthly_net_income_krw`, `basic_profile.goals`, `financial_profile.available_assets_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 목표 금액 (`target_amount_krw`), 목표까지 남은 기간 (`horizon_months`), 목표에 사용할 현재 저축액 (`initial_savings_krw`)
- 사전 준비된 연결:
  - Wave 1 / `goal_plan` → `fund` / 분기 `single` / 선행 `없음`
- 미리보기 전용 보충 fixture: initial_savings_krw

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe financial_goal`

### `liquidity_crisis` — 긴급 유동자금 마련

- 예시: 급하게 300만원이 필요해. 현금과 계약 해지 중 뭘 할까?
- 실행 방식: `recipe_guided`
- 시나리오: `strategy_compare` / 가용 현금 사용, 기존 계약 해지 등 자금 마련
- Profile: `financial_profile.holdings`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`, `financial_profile.liabilities`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`, `financial_profile.monthly_debt_payment_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 필요한 긴급 자금 (`target_amount_krw`)
- 사전 준비된 연결:
  - Wave 1 / `baseline_fund` → `fund` / 분기 `baseline` / 선행 `없음`
  - Wave 1 / `alternative_fund` → `fund` / 분기 `alternative` / 선행 `없음`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe liquidity_crisis`

### `contract_maturity` — 만기 후 재운용

- 예시: 기존 가상 정기예금 만기 후 재운용할 방법 알려줘.
- 실행 방식: `recipe_guided`
- 시나리오: `strategy_compare` / 만기 후 유동자금 보관, 만기 후 재예치
- Profile: `financial_profile.holdings`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 만기 대상 계약 (`contract_name`), 재운용 기간 (`horizon_months`)
- 사전 준비된 연결:
  - Wave 1 / `baseline_fund` → `fund` / 분기 `baseline` / 선행 `없음`
  - Wave 1 / `alternative_search` → `product` / 분기 `alternative` / 선행 `없음`
    - 검색 모드: `recommendations`
  - Wave 2 / `alternative_fund` → `fund` / 분기 `alternative` / 선행 `alternative_search`
- 미리보기 전용 보충 fixture: contract_name, horizon_months

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe contract_maturity`

### `budget_reallocation` — 소득·지출 변화와 재배분

- 예시: 소득이 줄어서 기존 적금과 월 예산을 재배분하고 싶어.
- 실행 방식: `recipe_guided`
- 시나리오: `strategy_compare` / 기존 계약 유지, 허용 범위 내 납입·예산 조정
- Profile: `financial_profile.holdings`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`, `financial_profile.liabilities`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`, `financial_profile.monthly_debt_payment_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 현재 월 가용자금 (`monthly_budget_krw`), 비교 기간 (`horizon_months`)
- 사전 준비된 연결:
  - Wave 1 / `baseline_fund` → `fund` / 분기 `baseline` / 선행 `없음`
  - Wave 1 / `alternative_fund` → `fund` / 분기 `alternative` / 선행 `없음`
- 미리보기 전용 보충 fixture: monthly_budget_krw, horizon_months

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe budget_reallocation`

### `policy_portfolio` — 복수 정책 활용

- 예시: 받을 수 있는 여러 청년 지원정책과 중복수혜 조건 확인해줘.
- 실행 방식: `recipe_guided`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.region_sido`, `basic_profile.region_sigungu`, `basic_profile.employment_status`, `basic_profile.household_size`, `financial_profile.annual_gross_income_krw`, `financial_profile.policy_benefits`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - Wave 1 / `policy_search` → `policy` / 분기 `single` / 선행 `없음`
    - 검색 모드: `recommendations`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe policy_portfolio`

### `profile_update` — 프로필 변경 요청

- 예시: 세후 월급 300만원으로 프로필을 수정해줘.
- 실행 방식: `protected_adaptive`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: `basic_profile.birth_date`, `basic_profile.employment_status`, `financial_profile.monthly_net_income_krw`, `financial_profile.holdings`, `financial_profile.available_assets_krw`, `financial_profile.monthly_net_income_krw`
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - prepare_profile_change_then_approval

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe profile_update`

### `custom` — 비정형·혼합 상담

- 예시: 상황에 따라 예금, 부채, 목표 등 전체 전략을 다시 검토하고 싶어.
- 실행 방식: `protected_adaptive`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 필요 시 관련 기억 조회
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - adaptive_planning_required

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe custom`

### `simple_calculation` — 입력 조건으로 적금·예금 이자 계산

- 예시: 5만원씩 3%에 1년 적금하면 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 월 납입액 또는 일시 예치금 (`calculation_amount_krw`), 계산 기간 (`term_months`), 적용할 연이율(%) (`calculation_rate_pct`), 적금 또는 예금 (`calculation_kind`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_savings_maturity`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe simple_calculation`

### `savings_principal` — 적금 원금 계산

- 예시: 매달 5만원씩 1년 모으면 원금은 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 월 납입액 (`monthly_contribution_krw`), 계산 기간 (`term_months`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_savings_principal`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe savings_principal`

### `deposit_allocation_calculation` — 보유금과 비상금 분리 계산

- 예시: 보유자금 1000만원에서 비상금 300만원 빼면 예치금 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 운용할 전체 보유자금 (`deposit_total_krw`), 남길 비상금 (`emergency_reserve_krw`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_deposit_allocation`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe deposit_allocation_calculation`

### `loan_payment_calculation` — 가정 대출의 상환액 계산

- 예시: 대출 1000만원 연 5% 3년 원리금균등 상환하면 월 상환액 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 대출 원금 (`loan_principal_krw`), 계산 기간 (`term_months`), 적용할 연이율(%) (`calculation_rate_pct`), 상환 방식 (`repayment_method`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_loan_schedule`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe loan_payment_calculation`

### `cashflow_calculation` — 월 현금흐름 계산

- 예시: 월 실수령액 300만원 생활비 150만원 월 대출상환액 30만원이면 월 여유자금 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 월 실수령액 (`monthly_net_income_krw`), 월 생활비 (`monthly_living_expenses_krw`), 월 부채 상환액 (`monthly_debt_payment_krw`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_cashflow`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe cashflow_calculation`

### `net_worth_calculation` — 순자산 계산

- 예시: 총자산 3000만원 총부채 1000만원이면 순자산 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 총자산 (`total_assets_krw`), 총부채 (`total_debt_krw`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_net_worth`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe net_worth_calculation`

### `debt_burden_calculation` — 월 부채 상환 부담률 계산

- 예시: 월 실수령액 300만원 월 대출상환액 60만원이면 부채 부담률 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 월 실수령액 (`monthly_net_income_krw`), 월 부채 상환액 (`monthly_debt_payment_krw`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_debt_burden`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe debt_burden_calculation`

### `housing_gap_calculation` — 전세보증금 부족액 산술 계산

- 예시: 전세보증금 1억원 자기자금 4000만원이면 부족액 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 전세보증금 (`jeonse_deposit_krw`), 투입할 자기자금 (`own_funds_krw`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_housing_funding_gap`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe housing_gap_calculation`

### `goal_gap_calculation` — 목표자금 부족액 계산

- 예시: 목표금액 2000만원 현재자금 500만원이면 부족액 얼마야?
- 실행 방식: `fund_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 목표 금액 (`target_amount_krw`), 현재 목표에 사용할 자금 (`available_assets_krw`)
- 사전 준비된 연결:
  - Wave 1 / `calculation` → `fund` / 분기 `single` / 선행 `없음`
    - Fund 도구: `calculate_funding_gap`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe goal_gap_calculation`

### `fixed_rate_comparison` — 지정 금리 두 가지의 만기금 비교

- 예시: 매달 20만원씩 2년 적금 연 3%와 4% 만기금 비교해줘
- 실행 방식: `fund_only_if_validated`
- 시나리오: `strategy_compare` / 금리 A, 금리 B
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 월 납입액 또는 일시 예치금 (`calculation_amount_krw`), 계산 기간 (`term_months`), 첫 번째 연이율(%) (`rate_a_pct`), 두 번째 연이율(%) (`rate_b_pct`), 적금 또는 예금 (`calculation_kind`)
- 사전 준비된 연결:
  - Wave 1 / `rate_a_calculation` → `fund` / 분기 `rate_a` / 선행 `없음`
    - Fund 도구: `calculate_savings_maturity`
  - Wave 1 / `rate_b_calculation` → `fund` / 분기 `rate_b` / 선행 `없음`
    - Fund 도구: `calculate_savings_maturity`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe fixed_rate_comparison`

### `product_facts_lookup` — 특정 금융상품 공개 조건 조회

- 예시: 상품 "e-정기예금"의 금리와 가입조건 알려줘
- 실행 방식: `product_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - Wave 1 / `public_facts` → `product` / 분기 `single` / 선행 `없음`
    - 검색 모드: `facts`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe product_facts_lookup`

### `policy_facts_lookup` — 특정 정책 공개 내용 조회

- 예시: 정책 "청년 지원사업"의 신청기간과 신청방법 알려줘
- 실행 방식: `policy_only_if_validated`
- 시나리오: `single` / 경제 전략 분기 없음
- Profile: 조회하지 않음
- Memory: 조회하지 않음
- 사용자 필수 입력: 템플릿 공통 필수 입력 없음
- 사전 준비된 연결:
  - Wave 1 / `public_facts` → `policy` / 분기 `single` / 선행 `없음`
    - 검색 모드: `facts`

상세 명령 JSON: `python backend/agent/supervisor/supervisor_main.py --describe policy_facts_lookup`


## 단순 정보 요청 템플릿 (6종)

`info_catalog.py`의 정보 요청 템플릿은 담당 Agent와 순서만 고정한다. 의미 분류 결과의 슬롯은 서버가 원문 근거로 채택하며(`verify_info`), 검색어·검색 전략은 담당 Agent가 스스로 계획한다(위임형 `search_spec`, `planning: "agent"`).

| 템플릿 ID | 예시 | 연결 |
|---|---|---|
| `product_lookup` | 카카오뱅크 자유적금 알려줘 | Product facts |
| `product_search` | 이자 많이 주는 적금 3개 | Product recommendations |
| `institution_products` | 카카오뱅크 적금 종류 | Product recommendations |
| `policy_lookup` | 청년도약계좌 알려줘 | Policy facts |
| `policy_search` | 청년 취업 지원 정책 | Policy recommendations |
| `info_compare` | 두 상품의 가입조건 비교 | 도메인별 facts → Final Advice 종합 |
