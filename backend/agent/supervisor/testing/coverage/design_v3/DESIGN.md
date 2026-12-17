# Supervisor 상담 범위 검토 및 확장 명세 v3

**상태: 설계 및 검수용. 실행 코드 교체본이 아니다.**

기존 47개 템플릿 ID, 16개 시나리오 정의, 29개 검수 사례 및 현재 운영 허용표를 보존했다. 이 파일과 `DESIGN_V2_BASE.md`를 함께 읽되, 변경된 상담 범위와 추가 후보에는 v3를 우선 적용한다. `templates.json`의 `existing_contract`와 `scenarios.json`의 `current_selectable_options`는 기존 코드 기준으로 유지한다. 신규 `coverage_extension_variants`, `candidate_templates`, `candidate_scenarios`, `proposed_variable_allowlist`는 구현 후보이며 운영 레지스트리를 대체하지 않는다.

## 1. 검토 기준

| 근거 | 확인 내용 |
|---|---|
| 첨부된 Supervisor 교체본 및 v2 설계 패키지 | 기존 업무 ID, 시나리오 분기, Profile 요구사항, 실행 레시피, 현재 연결 제한 |
| `results(10).json` (run `20261216T073701_982742Z_c6815c`, commit `7dd4357599d5aa86504e96e61cc3a93f1bf172b0`) | 기존 골든셋 115건의 기대 Route, 시나리오, 템플릿 및 가변 업무 |
| [프로젝트 README](https://github.com/encore-ai-campus/mle-01-final-team1/blob/main/README.md) | 청년정책, 예·적금, 전세자금대출 조회와 금융 목표 상담 |
| [금융상품 Agent 설계](https://github.com/encore-ai-campus/mle-01-final-team1/blob/main/docs/agents/Financial_Product_Agent_설계안.md) | 문서상 상품 검색 범위는 예금, 적금, 전세자금대출; 신용대출·주담대 지원으로 간주하지 않음 |
| [Fund Agent 설계](https://github.com/encore-ai-campus/mle-01-final-team1/blob/main/docs/agents/Fund_Agent_설계안.md) | 독립 금융 계산 및 기존 도구의 구조화 결과 계약 |
| [Fund 목표 연산](https://github.com/encore-ai-campus/mle-01-final-team1/blob/main/backend/agent/node_agents/fund_agent/tools/goals.py) | `calculate_goal_amount`, `solve_goal_period`, `solve_savings_goal`, `calculate_target_horizon` |
| [Fund 예적금 연산](https://github.com/encore-ai-campus/mle-01-final-team1/blob/main/backend/agent/node_agents/fund_agent/tools/deposits.py) | `calculate_early_termination`: 확인된 정산액에서 비용 차감. 약정금리로 실제 해지금 계산하지 않음 |
| [Fund 대출 연산](https://github.com/encore-ai-campus/mle-01-final-team1/blob/main/backend/agent/node_agents/fund_agent/tools/loans.py) | `calculate_early_repayment`, `solve_loan_capacity`; 실제 금융기관 승인 한도 아님 |
| [Fund 자산 전망](https://github.com/encore-ai-campus/mle-01-final-team1/blob/main/backend/agent/node_agents/fund_agent/tools/projection.py) | `project_future_assets`의 실제 입력·중복 효과·자산 이전 검증 |
| [Final Advice 설계](https://github.com/encore-ai-campus/mle-01-final-team1/blob/main/docs/agents/Final_Advice_Agent.md) | 개별 조언 전략 등록 및 명시적 template/task binding, 시나리오 종합 |

GitHub 문서는 조회 시점 main에서 확인했다. 전체 저장소나 실제 Neo4j 데이터에 대한 실행 검증은 하지 않았다. 기존 제출 코드의 기능과 문서의 목표가 다를 수 있으므로 실제 등록 및 adapter 계약이 최종 기준이다.

## 2. 기존 115건의 레지스트리 대조 결과

- 61건: PASS 및 일반 템플릿 기대값.
- 44건: 등록된 전략 시나리오 및 필요한 가변 템플릿 기대값.
- 10건: 범위 외 요청, 불명확한 분기, 복합 제한, 과거 상담 참조 등 제어/예외 기대값.
- 구체적인 기대값이 있는 105건의 템플릿 ID와 가변 분기 허용표가 모두 존재한다. 누락 ID 및 현행 허용표 불일치 0건이다.
- 단, 105건 안의 4건은 `goal_debt_allocation`, `goal_funding_comparison`에 해당하며 현재 `guidance_only`이다. 독립 복수 금융 범위 및 혼합 계산에도 기존 `locked_runtime`의 제한이 있다. 따라서 분류 카탈로그에 표현 가능하다는 결과이지 실행 성공률 또는 모델 정확도 100%가 아니다.
- 기존 골든셋은 수정하지 않는다. 기존에 clarify/adaptive를 정답으로 허용한 사례도 그대로 둔다. 새 구조에서 실행 범위를 확대할 때 변경된 정답은 신규 버전의 별도 검수 사례로 관리한다.

세부 대조: `baseline_115_coverage.csv`.

## 3. 보완된 상담 범위

| 유형 | 처리 방향 |
|---|---|
| 공개 정보/금리/상품·정책 조건 | 기존 lookup/search/info_compare 재사용. 금융상품 유형·지역·정책 주제는 검색 조건으로 처리 |
| 맞춤 예적금, 정책, 전세대출 | 기존 추천·자격 템플릿 재사용. 관련 부가 정보만 반영; 상품 및 정책 실제 자격·대출 승인 보장 금지 |
| 저축 목표 및 자금 배분 | `financial_goal` 목표 납입 역산, 목표 기간 역산, 가용예산 충족 검토, 명시 이자 반영, 날짜 목표 변형 추가 |
| 비상금과 확정 예치금 | 확정 예치금과 전체 보유자금을 구분. 비상금 차감이 요청되지 않았다면 임의 차감 또는 불필요한 질문 금지 |
| 실제 보유 계약 | 비교 없는 유지/해지 정산과 대출 조기상환 계산 신규 후보. 공식 계약과 사용자 가정 분리 |
| 대출 상환 여력 | 지정 월 상환액에서 가정 원금 역산 신규 후보. DSR·승인 한도와 구분 |
| 미래 자산 | 목표액 없는 자산·순자산·현금흐름 전망 신규 후보. 부채 일정 및 자금 중복 검사 |
| 전략 비교 | 기존 12개 전략 외 서로 다른 저축 대안, 월세/전세, 복수 계약 재배분 3개 후보 |
| 복합/연속 | 고정/가변 템플릿의 분기별 허용표, 템플릿 인스턴스, 변경분 영향 계산, 확인/승인 및 참조 복구 |
| 범위 밖 | 미지원 실상품 검색, 규제 판정, 금융거래 실행, 타 사용자 데이터 등은 안전한 안내/확인. 가짜 검색이나 계산 결과 금지 |

정책 세부 분야마다 템플릿을 생성하거나 상품 종류마다 금융 상담 목적을 복제하지 않는다. 특정 금리, 은행, 주거지, 지급 기간, 선호 및 제외 조건은 동일한 템플릿의 입력 또는 검증 조건이다.

## 4. 신규 일반 템플릿 후보 — 4개

| ID | 목적 | 구현 기반 / 차단 조건 |
|---|---|---|
| `existing_contract_projection` | 기존 예적금 유지 수령액 또는 단독 해지 정산 | 기존 유지 work unit 재사용; 해지 정산은 `calculate_early_termination`의 확인된 환급액·비용 필요 |
| `loan_prepayment_calculation` | 단독 조기상환 후 잔액·비용·절감액 | `calculate_early_repayment`; 원금만 질문하는 단순 경로는 적절한 산술 입력 계약 검증 필요 |
| `loan_capacity_calculation` | 월 상환 예산에서 가정 대출 원금 역산 | `solve_loan_capacity`; 금리·기간·상환방식·계산 상한 확인, 승인 한도/DSR 아님 |
| `asset_projection` | 미래 자산·현금흐름 전망 | `project_future_assets`; 모든 필수 구조화 값과 자산·부채·이벤트 범위 확인 |

기존 12개 ID에는 신규 선택 ID 대신 요구사항/레시피 변형을 추가했다. 각 후보의 입력, 업무, 활성화 조건, 도구 근거 및 Final Advice 매핑은 `templates.json`에 있다. 목표 기간 역산 등은 신규 ID로 만들 필요가 없고 기존 `financial_goal`의 세부 변형이다.

## 5. 신규 상위 시나리오 후보 — 3개

| ID | 고정 분기 | 주의점 |
|---|---|---|
| `savings_plan_comparison` | 명시한 저축 대안 A/B/(선택 C) | 가정 금리, 실제 상품 또는 목표 역산 모드를 먼저 확정. 기간·투입금이 다르면 단순 만기액으로 순위 금지 |
| `housing_cost_comparison` | 월세 유지 / 전세 전환 | 보증금은 자산 이전, 월세는 비용. 실제 대출 조건, 자기자금, 수수료, 지급 근거 확인 |
| `multi_contract_reallocation` | 사용자가 명시한 운용안 A/B/(선택 C) | 계약별 식별자·정산액·예산 분리. 임의 부분집합 최적화 및 자금 중복 배정 금지 |

총 고유 ID는 운영 기존 47개 + 신규 일반 후보 4개 + 신규 전략 후보 3개 = **제안 54개**이다. 시나리오 정의는 기존 16개 + 신규 3개 = **제안 19개**이다. 기존 16개에는 기존 47개와 중복되는 시나리오 ID가 포함되어 있으므로 두 숫자를 합산하지 않는다. 이 숫자는 후보를 모두 승인한 경우이며 현재 운영 개수는 그대로이다.

## 6. 두 단계 선택 및 이중포장 불변조건

1. Decision 1차가 시나리오 또는 PASS와 상담 관계를 선택한다. PASS는 일반 템플릿도 이 호출에서 확정한다.
2. 시나리오 고정 템플릿은 등록 명세에서 자동으로 펼친다. 명시적으로 요청된 추가 업무가 아직 남았을 때만 Decision 2차가 분기별 승인 허용표에서 가변 템플릿을 선택한다. 기본 계획과 상위 전략은 바꾸지 않는다.
3. 선정이 종료되면 고정·가변 템플릿 모두 동일한 실행 엔진의 입력이다. 선정된 ID, 소속 분기, 목적, 허용 업무, 의존성 규칙을 잠근다. Profile 반환 정보의 유효성은 기본/강화/보류 경로를 고를 뿐 새 목적이나 템플릿을 만들지 않는다.
4. 기존 Profile 요청/반환 계약을 유지하고 관련 정보를 소비자 scope별로 조립한다. 실행계획, 지시문 및 조건부 간선을 코드에서 결정한다. 사용자 한 턴의 Supervisor LLM 시도 최대 2회. 선정 이후 Planner/Instruction LLM 호출 0회. 예외도 전체 예산 내에서만 처리한다.
5. Final Advice가 템플릿 인스턴스별 개별 분석 → 분기별 분석 → 상위 시나리오 종합을 수행한다. 비교 가능한 검증 결과만 비교한다. PASS는 상위 전략 비교를 생성하지 않는다.

시나리오별 `proposed_variable_allowlist`는 새 후보 허용표이며 현재 운영 `current_selectable_options`를 덮어쓰지 않는다. 공개 사실, 공개 후보, 개인화, 금액 계산 각각의 승격 조건은 `execution_policy.json`에 있다. 시나리오 안에 전략 시나리오를 다시 넣지 않는다. 복수 전략이 독립적이면 별도 논리 그룹을 사용하고 동일 자금/전략 조합 비교는 scope 및 상위 graph 계약이 검증될 때까지 보류한다.

## 7. 연속 상담 및 외부 계약

- `new`, `continue`, `revise`, `extend`, `select_scenario`, `clarify`를 기존 의미와 함께 유지한다. 기존 승인/추가 질문 답변은 일치하는 요청 ID로 알고리즘 재개한다.
- 기존 상담 결과를 재사용하려면 유효한 대상, 시점, scope, revision/run, 승인 및 실제 재사용 계약이 필요하다. 이전 결과의 run ID만 바꾸거나 과거 금리를 현재 금리로 사용하지 않는다.
- 같은 ID라도 서로 다른 조건/목표이면 별도 template instance이다. 사용자 목적 변경은 새 Decision에서만 처리한다. 같은 ID 반복 선택과 서로 다른 업무 범위는 기존 selector·Profile adapter·Dispatcher의 표현 한계를 확인해야 한다.
- `goal_debt_allocation`, `goal_funding_comparison`은 분기별 배정과 부족액 전달을 검증하기 전 `guidance_only` 유지. 미지원 계산 및 다중 scope를 안전 제한 제거만으로 승격하지 않는다.
- 원래의 Profile 요청·반환 형식 및 전체 LangGraph 노드 구성은 최대한 유지한다. 신규 계산 의미 필드는 현행 scope/입력 계약으로 표현 가능할 때만 추가한다. 불가능한 경우 최소 범위의 호환 확장을 별도로 검토한다. Final Advice의 기존 47개 ID 매핑에도 신규 후보를 등록하고 `advice_template_bindings`를 검증해야 한다.

## 8. 추가 검수

`coverage_cases.csv` / `coverage_cases.json`에 실제 서비스 목적을 기준으로 신규 검수 사례 86개를 작성했다. 이는 기존 29개 설계 검수 사례 및 기존 115개 골든셋과 별도이다. CSV의 `coverage_status`는 설계 검토 유형이며 모델 합격 여부가 아니다.

| 상태 | 수량 | 의미 |
|---|---:|---|
| `existing_design` | 25 | 기존 ID/명세로 표현 가능; 실제 실행은 별도 |
| `expanded_variant` | 17 | 기존 ID 내 요구조건/레시피 보완 |
| `new_template_candidate` | 6 | 신규 일반 템플릿 후보 필요 |
| `new_scenario_candidate` | 4 | 신규 상위 시나리오 후보 필요 |
| `binding_required` | 16 | 현재 scope/허용표/계약/재사용 검증 필요 |
| `control` | 15 | 확인, 승인, 참조, 거절 등 제어 처리 |
| `out_of_catalog` | 3 | 현재 검색 범위를 넘어서는 실상품 요청 |

기존 115건과 이전 29건, 신규 86건의 목적은 서로 다르므로 합쳐 정확도를 산출하지 않는다. 신규 검수 사례를 승인한 뒤 Decision 1차, 필요 시 2차, 전달문 품질을 분리 평가한다. 알고리즘·DAG·입력 존재 및 예외·호출 한도는 가벼운 단위 테스트로 확인하며 Profile의 실제 품질과 분리한다.

## 9. 구현 우선순위

1. 기존 12개 ID의 변형과 현재 카탈로그 범위/제어 처리부터 정교화. 기존 gold 및 기존 회귀 보존.
2. 두 단계 선택의 호출 한도·잠금·기존 fallback 대체 및 전달문 조립.
3. Fund에 근거가 있는 독립 계산 신규 후보 4개를 입력/출력 및 Final Advice 계약 단위로 승격.
4. 분기별 가변 허용표 및 연속 상담을 typed instance binding과 함께 승격. 다중 자금·목표·이전 결과 공유는 안전 게이트 유지.
5. 기존 guidance-only 2개 및 신규 전략 3개를 실제 계산/Graph 전달/비교 검증 후 단계별 승격.

## 10. 파일 및 검증

- `templates.json`, `scenarios.json`: 기존 명세 및 신규 후보/변형, 분기별 허용표
- `execution_policy.json`: 호출 제한, 실행 잠금, 서비스 범위, 가변 허용 및 연속성 규칙
- `baseline_115_coverage.csv`: 기존 기대값을 레지스트리와 대조한 결과
- `acceptance_cases.json`: 기존 설계 검수 29개 보존
- `coverage_cases.csv`, `coverage_cases.json`: 신규 86개 검수용 예상 질문/판정 기준
- `coverage_summary.json`: 수량 요약
- `verify_design.py`, `verify_coverage.py`: Python 표준 라이브러리 정적 검사

실행: `python verify_coverage.py` (DB/LLM/외부 라이브러리 필요 없음). 이 검사는 정적 ID·허용표·참조·DAG·호출 제한 명세 검증이지 실제 Supervisor 모델 정확도, 런타임 연결 및 금융 계산 성능의 검증이 아니다. 전체 질문의 무제한 대응을 보장하지 않으며 해당 서비스 범위 안의 대표적 업무와 예외를 검수 대상으로 삼는다.
