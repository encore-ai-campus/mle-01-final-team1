# 시나리오 분기 템플릿

이 폴더는 경제적 전략 분리 규칙만 담당합니다. Agent 선택·검색 조건·작업 의존성은 `../node_planning/`이 담당합니다. 모든 전략은 실제 계약 변경이 아닌 상담 계획입니다. 상품별 후보 비교는 단일 전략 내 후보 Fan-out을 사용합니다.

| ID | 유형 | 분기 |
|---|---|---|
| `contract_switch` | `strategy_compare` | keep: 기존 계약 유지 / switch: 해지 후 재운용 |
| `deposit_switch` | `strategy_compare` | keep: 기존 계약 유지 / switch: 해지 후 재운용 |
| `policy_switch` | `strategy_compare` | keep: 기존 계약 유지 / switch: 정책금융상품으로 전환 |
| `loan_repayment` | `strategy_compare` | baseline: 기존 상환 유지 / alternative: 조기상환 |
| `loan_refinance` | `strategy_compare` | baseline: 기존 대출 유지 / alternative: 대환 대출 |
| `debt_vs_savings` | `strategy_compare` | baseline: 저축 우선 / alternative: 부채 상환 우선 |
| `liquidity_crisis` | `strategy_compare` | baseline: 가용 현금 사용 / alternative: 기존 계약 해지 등 자금 마련 |
| `contract_maturity` | `strategy_compare` | baseline: 만기 후 유동자금 보관 / alternative: 만기 후 재예치 |
| `budget_reallocation` | `strategy_compare` | baseline: 기존 계약 유지 / alternative: 허용 범위 내 납입·예산 조정 |
| `fixed_rate_comparison` | `strategy_compare` | rate_a: 금리 A / rate_b: 금리 B |
| `multi_goal_planning` | `roadmap` | 독립 경제 전략 분기 없음 |
| `financial_goal` | `roadmap` | 독립 경제 전략 분기 없음 |
| `product_policy_combination` | `complementary` | 독립 경제 전략 분기 없음 |
| `maintain_and_add` | `complementary` | 독립 경제 전략 분기 없음 |

## 분기별 조건

### `contract_switch`
- 모드: `strategy_compare`
- `keep` (기존 계약 유지): 비교시점까지 기존 계약 유지
- `switch` (해지 후 재운용): 해지 환급금과 미래 월납입금 분리 재운용
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지
- 검증: 실제 해지 실행 없음
- 검증: 기존 약정금리를 해지율로 대체 금지

### `deposit_switch`
- 모드: `strategy_compare`
- `keep` (기존 계약 유지): 만기 이후 현금 가정 명시
- `switch` (해지 후 재운용): 환급금을 동일 기간 재예치
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지

### `policy_switch`
- 모드: `strategy_compare`
- `keep` (기존 계약 유지): 기존 조건 보호
- `switch` (정책금융상품으로 전환): 정책 자격·중복·기여금 손실 확인
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지

### `loan_repayment`
- 모드: `strategy_compare`
- `baseline` (기존 상환 유지): 기존 상환 일정 유지
- `alternative` (조기상환): 상환수수료·잔여 현금 포함
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지

### `loan_refinance`
- 모드: `strategy_compare`
- `baseline` (기존 대출 유지): 기존 조건 유지
- `alternative` (대환 대출): 실효 금리와 수수료 검증
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지

### `debt_vs_savings`
- 모드: `strategy_compare`
- `baseline` (저축 우선): 동일 가용 예산
- `alternative` (부채 상환 우선): 동일 가용 예산
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지

### `liquidity_crisis`
- 모드: `strategy_compare`
- `baseline` (가용 현금 사용): 비상금 영향 확인
- `alternative` (기존 계약 해지 등 자금 마련): 해지 조건 확인
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지

### `contract_maturity`
- 모드: `strategy_compare`
- `baseline` (만기 후 유동자금 보관): 만기 후 현금 보관
- `alternative` (만기 후 재예치): 재예치 기간과 한도 확인
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지

### `budget_reallocation`
- 모드: `strategy_compare`
- `baseline` (기존 계약 유지): 현 예산 검증
- `alternative` (허용 범위 내 납입·예산 조정): 실제 변경 없음
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지

### `fixed_rate_comparison`
- 모드: `strategy_compare`
- `rate_a` (금리 A): 사용자가 지정한 첫 번째 금리
- `rate_b` (금리 B): 사용자가 지정한 두 번째 금리
- 검증: 동일 비교 시점·투입금·과세 기준
- 검증: 시나리오별 독립 실행; 종합 전 결과 혼용 금지
- 검증: 동일 이자방식 및 납입시점 가정
- 검증: 상품 추천이나 실제 적용금리 아님

### `multi_goal_planning`
- 모드: `roadmap`
- 검증: 목표별 자금·기한 분리
- 검증: 공통 예산 중복 배정 금지

### `financial_goal`
- 모드: `roadmap`

### `product_policy_combination`
- 모드: `complementary`
- 검증: 상품과 정책은 경쟁 대안이 아님

### `maintain_and_add`
- 모드: `complementary`
- 검증: 기존 계약 보호
- 검증: 신규 예산 독립

## 공통 원칙

- 등록되지 않은 일반 질문은 `single`로 처리합니다.
- 목표 로드맵은 독립 목표의 예산 배분이며 서로 대체되는 경제 전략이 아닙니다.
- 상품·정책 결합과 기존 계약 유지+신규 계약은 상호보완 작업입니다.
- 비교 전략마다 동일 비교 기간을 적용하고 전문 노드 간 교차 의존성을 금지합니다.
- 별도의 계약 스냅샷 및 원본 검증기는 기존 `tools/scenarios.py`가 담당합니다.
