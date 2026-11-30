# Profile Agent 변경 요청서 — 팀원 전달용 (v4)

> 2026-11-30 · 개발 요청안(미구현)
> 대상: Profile Agent, 사용자 프로필 저장/조회 서비스 담당자. 기준 main `ec0d0c8` 및 기존 `Profile_State_설계안.md`, `Profile_Agent_설계안.md`.
> 목적: 기존에 가입한 금융상품·부채·정책 수혜 이력을 Supervisor 및 검색/Fund 작업에서 **필요한 범위만 알고리즘으로** 활용하도록 연동한다. 기존 소득·목표 기능 및 20개 MainState Key는 유지한다.

## 1. 왜 변경하는가 / 현재 상태

| 기능 | 현재 main 확인 | 요청 |
|---|---|---|
| `financial_profile.holdings`, `liabilities` | 허용 필드와 기록 검증 존재 | 필드 보강 및 실제 읽기/등록 연결 |
| `ProfileDBService.get_profile_fields` | 인증 UUID, PostgreSQL 테이블 reflection, SELECT만 수행 | 실제 컬럼/레코드 스키마 확인 및 필요한 목록 조회 |
| `baseline_ref` | Supervisor의 기존 보유상품 keep/terminate 검증에 필요 | 조회 포트가 유효한 참조를 발급하고 이미 로드된 경우에도 검증 가능하게 연결 |
| `run_profile_agent` | 규칙 기반 소득 추출, 비상금 목표, 필드 검증 | 보유상품/대출/정책 수혜 등록·수정 후보 준비 |
| `normalize_change_proposals` | 허용 필드의 value 검증, 승인 상태는 서버 소유 | 목록 병합/삭제·버전·승인 검사와 실제 저장 서비스 연결 |
| 정책 수혜 이력 | 허용 필드 없음 | 선택적 `financial_profile.policy_benefits` 추가 |
| 기본 workflow | 인증 포트/검색 Agent 자동 연결 없음 | API/상위 그래프 담당과 요청별 인증된 포트 연동 |

실제 PostgreSQL 운영 테이블/마이그레이션·사용자 데이터는 접속 확인하지 못했다. 저장소에서 확인한 ORM은 `User` 중심이며, ProfileDBService는 `basic_profiles`, `financial_profiles`를 기존 테이블로 전제한다. 컬럼 유무·타입·물리 설계는 담당자가 확인한다. **사용자 계약과 개인 프로필의 정본은 인증 사용자 저장 서비스(PostgreSQL 연동 기준), Neo4j는 공개 금융상품·정책 카탈로그**로 역할을 구분한다. 기존 다른 사용자 계약 서비스가 있다면 중복 원장을 만들지 않고 연결한다.

## 2. 필드 계약: 기본 프로필은 그대로, 금융 프로필만 보강

`basic_profile`의 기존 키 및 목표(`goals`) 계약 변경 없음. `financial_profile`의 소득·자산·지출·부채 대표값 유지. 날짜는 ISO date, `snapshot_at`은 timezone-aware ISO datetime, 금액은 KRW 정수, 금리는 연 % 수치(3.0 = 연 3%). 누락 가능 필드는 선택 또는 null. bool을 숫자로 인정하지 않는다. 기존 등록 데이터에 없는 신규 필드는 필수로 강제하지 않는다.

### 2.1 Holding (`financial_profile.holdings[]`)

| 기존 필드 | 의미 |
|---|---|
| `holding_id`* | 사용자 계약 고유 ID (서버 발급), `holding_ref`와 동일 |
| `product_type`* | 기존 `installment_savings`, `deposit`, `investment`, `other` 등. 검색 시 `installment_savings`/`savings` → 카탈로그 `savings`로 매핑 |
| `product_ref` | 실제 Neo4j `FinancialProduct.product_id` 또는 null |
| `balance_krw` | 현재 확인된 잔액 |
| `monthly_contribution_krw` | 월 납입액 |
| `annual_rate_pct` | 실제 개인 계약 연이율(공시 최고금리 아님) |
| `opened_at`, `maturity_date` | 가입일/만기일 |
| `status`* | `active`, `matured`, `closed` |

| 추가 필드 (선택) | 타입 / 목적 | 우선순위 |
|---|---|---|
| `product_name` | str/null, 카탈로그 미매칭 시에도 상품 식별 | P0 |
| `institution_name` | str/null, 동명이 상품 구분 | P0 |
| `rate_option_ref` | str/null, 확인된 실제 `RateOption.rate_option_id` | P0 |
| `rate_type` | str/null, simple/compound 등 검증된 금리 방식 | P1 |
| `principal_krw` | int/null, 기납입 원금(현재 평가잔액과 구분) | P0 |
| `contract_snapshot_ref` | str/null, 실제 가입 당시 계약자료 참조(공시 ID와 별개) | P0 |
| `early_termination_terms` | str/null, 확인된 계약 원문/요약(기준일·근거는 상세 서비스) | P1 |

`*`는 저장 레코드 기존 필수 식별/유형/상태. 신규 가입/중도해지 실제 거래를 실행하는 기능이 아니다. 적금이 만기 또는 해지되면 상태와 기준일을 변경하되 금리 이력은 덮어쓰지 않는다. 현 잔액을 해지 환급액으로 단정하지 않는다.

### 2.2 Liability (`financial_profile.liabilities[]`)

| 기존 필드 | 의미 |
|---|---|
| `liability_id`* | 사용자 부채 고유 ID, `liability_ref`와 동일 |
| `liability_type`* | `credit_loan`, `rent_loan`, `mortgage`, `installment`, `other` 등 |
| `balance_krw` | 남은 원금 |
| `annual_rate_pct` | 개인 적용 연이율 |
| `monthly_payment_krw` | 현재 월 상환액 |
| `repayment_method` | 상환 방식 |
| `maturity_date` | 만기일 |
| `status`* | `active`, `paid_off` |

| 추가 필드 (선택) | 타입 / 목적 | 우선순위 |
|---|---|---|
| `product_ref`, `product_name`, `institution_name` | str/null 각각, 대출 카탈로그 ID·이름·금융기관 | P0 |
| `rate_option_ref` | str/null, 확인된 상품 금리 옵션 | P1 |
| `original_principal_krw` | int/null, 최초 대출원금 | P1 |
| `opened_at` | date/null, 대출 실행일 | P0 |
| `rate_type` | str/null, fixed/variable 등 | P0 |
| `contract_snapshot_ref` | str/null, 개인 대출계약 참조 | P0 |
| `early_repayment_terms` | str/null, 실제 중도상환수수료/조건의 확인된 원문·요약 | P1 |

`rent_loan`은 현재 Neo4j의 `loan`(전세자금대출)으로 매핑한다. `credit_loan`, `mortgage`, `installment` 등은 사용자 기록에 허용하되 현 카탈로그에 없을 수 있으므로 상품 참조를 임의 채우지 않는다.

### 2.3 PolicyBenefit (`financial_profile.policy_benefits[]`, 선택)

| 필드 | 타입 / 의미 |
|---|---|
| `enrollment_id`* | str, 사용자 신청/수혜 레코드 안정 ID |
| `policy_ref` | str/null, 실제 `YouthPolicy.policy_id` |
| `benefit_ref` | str/null, 실제 `Benefit.benefit_id` |
| `policy_name` | str/null, 미연결 정책의 식별 정보 |
| `status`* | `applied`, `approved`, `receiving`, `ended`, `rejected`, `withdrawn`, `unknown` |
| `benefit_type` | str/null, cash_support/matching_contribution/interest_support 등, 원문 확인 가능한 경우만 |
| `amount_krw` | int/null, 해당 지급 단위에서 확인된 개인 혜택 금액(정책 공시 최대액 아님) |
| `payment_frequency` | str/null, once/monthly/quarterly/annual/other |
| `start_date`, `end_date` | date/null, 수혜 기간 |
| `contract_snapshot_ref` | str/null, 승인/지급자료 또는 확인 가능한 수혜 기록 참조 |

신청/승인/실제 지급 상태를 분리한다. 수혜 내역이 없어도 정책 검색 가능. 정책 ID가 같아도 지원 기간/혜택이 다를 수 있으므로 중복 검증은 `enrollment_id` 및 적용 범위로 한다. 정책 원문의 수혜 조건 및 중복수혜 허용은 Policy Agent가 검토한다. 신청했거나 추천안을 수락했다는 말만으로 `receiving`을 확정하지 않는다. 정책 수혜금이 월소득·자산에 이미 포함되었는지 Fund가 확인하도록 한다.

### 2.4 데이터 정본과 null 규칙

- 키 없음=이번 상담 미로딩, null=미확인/등록되지 않음, []=등록된 상세 항목 없음, 0=확인된 0. 상세 []가 자산·부채·수혜 총액 0을 뜻하지 않는다.
- 개인 계약의 실제 금리/원금/잔액/납입일·상환조건은 사용자 계약 서비스에 유지한다. 공개 Neo4j `ProductDisclosure`/`RateOption`의 최신 금리로 계약금리를 갱신하지 않는다.
- `product_ref`, `policy_ref`, `benefit_ref`, `rate_option_ref`는 실제 카탈로그 일치 확인 후 저장. 이름이 모호하면 사용자 확인, 매칭이 없으면 null. 가짜 ID로 채우지 않는다.
- 근거/이력은 필요 시 `contract_snapshot_ref`로 조회한다. 사용자 진술(`user_reported`)과 기관/문서 확인(`verified`)을 구분하며, 사용자 소유의 등록 레코드라는 사실과 해당 금융기관이 계약을 검증했다는 사실도 구분한다. 상세 조회 결과의 각 중요 수치에 출처·기준일/근거를 연결한다. 원장/계좌번호/인증토큰을 공용 State나 LLM에 담지 않는다.

## 3. 필요한 조회 API와 Supervisor 연결 (P0)

기존 `ProfileDBService.get_profile_fields(fields: list[str])`를 유지한다. `validate_read_fields`, `validate_profile`에 신규 허용 필드를 함께 반영한다. 목록 조회는 정규 경로(`financial_profile.holdings`, `.liabilities`, `.policy_benefits`)를 사용하며 세부 대상 필터는 서버에서 수행한다. 인증 사용자는 세션/서버 Dependency로 고정하고 LLM이 user_id를 정하지 못한다. 이미 읽은 필드는 같은 요청 내 재사용한다.

### 3.1 조회 계약

기존 nested profile 반환도 대표값 조회에는 허용한다. 계약 비교에 사용하는 조회는 아래 ProfileResult envelope를 지원하도록 확장한다. 현재 구현은 plain dict를 반환하므로, 기존 `inspect_fields`와 함께 변경해야 한다.

```json
{
  "profile": {
    "financial_profile": {
      "holdings": [{
        "holding_id": "h1", "product_type": "installment_savings",
        "product_ref": null, "product_name": "사용자 등록 적금",
        "annual_rate_pct": 3.0, "balance_krw": 3000000,
        "monthly_contribution_krw": 500000, "status": "active"
      }]
    }
  },
  "field_status": {"financial_profile.holdings": "available"},
  "missing_info": [],
  "baseline_ref": "server_issued_snapshot_ref"
}
```

가상 데이터 예시. 서버가 실제 발급한 참조만 반환한다. `profile_inspection.py`가 현재 필요한 조회값을 검증한 뒤 `verified_read`, `verified_fields`를 내부 생성하도록 기존 규칙 유지. 읽기 결과에 changes, branch_specs, 소득 추출 메타데이터를 섞지 않는다. 요청하지 않은 개인 필드 반환 금지. 기존 `field_status` 상태·권한·실패 계약 유지(권한 거부/실패를 미등록으로 바꾸지 않음).

### 3.2 계약 스냅샷 및 상세

제안 서비스 함수(실제 API 경로 이름은 담당자 합의; HTTP 공개 API 추가가 필수는 아님):

```python
# 서비스 인스턴스는 인증된 사용자 UUID에 바인딩되어 있어야 한다.
get_contract_snapshot(fields, as_of) -> ProfileResult
get_contract_facts(baseline_ref, entity_refs, fact_fields) -> list[SearchFact]
```

기존 문서의 `get_holdings_snapshot` / `get_contribution_history`는 위 함수의 호환 래퍼로 구현 가능. `get_contract_snapshot`은 동일 기준일·프로필 버전에서 필요한 보유/부채/수혜 목록을 읽고 불변 또는 버전 고정된 `baseline_ref`를 발급한다. 해당 참조로 조회할 수 있는 사실, 인증 소유권, 버전/시각, 범위를 서버가 검증한다. 과거 스냅샷을 지원하지 않는 서비스는 현재 기준일만 허용하고 과거 내역을 추정하지 않는다. `get_contract_facts`는 원금/납입 이력 요약/개인 해지·상환 특약/정책 지급 내역의 요청된 값만 반환한다. `SearchFact`는 검색 설계 §7의 공통 사실 계약이며 프로필 담당은 `contract_snapshot`/`user_report` 출처 사실만 반환한다. 상품 카탈로그 조사·정책 원문 검토는 검색 담당이다.

**중요한 현재 연결 문제:** `profile_inspection.py`는 새로 조회한 `holdings`가 available일 때만 `baseline_ref`를 가져온다. 이미 State에 holdings가 있거나 liabilities만 조회하면 참조가 없을 수 있다. 계약 작업에서는 기존 유효한 참조를 재사용하거나 스냅샷을 1회 명시 조회하여 기준/값 일치를 검사한다. 기존 값과 새 스냅샷이 다르면 조용히 덮어쓰지 않고 Context Loader refresh/재계획한다. `baseline_ref`는 서버가 발급하며, LLM/기억/사용자 입력의 임의 문자열을 신뢰하지 않는다.

## 4. 실제 등록/수정 변경 후보 (P0)

현재 `run_profile_agent`의 소득/비상금 목표 추출·검증·승인 흐름을 보존한다. 보유상품/대출/수혜 기록에 대해서도 사용자가 실제 등록/수정을 명시했을 때만 `changes`를 제안한다. **실제 저장은 인증·승인·버전 검증 서비스**가 담당한다.

최소 변경안은 기존 `ProfileResult.changes` 외피를 재사용한다.

```json
{
  "change_id": "server_generated_change_id",
  "domain": "financial",
  "field": "holdings",
  "value": [{"holding_id": "h1", "product_type": "installment_savings", "status": "active", "annual_rate_pct": 3.0}]
}
```

위는 기존 목록이 h1 한 건임을 완전히 확인한 경우의 형식 예시다. 실제 변경 시 기존 관련 레코드의 다른 필드와 다른 모든 레코드를 보존한다. `value`는 기존 전체 등록 목록에 ID 기반 병합을 적용한 완전한 목록으로만 사용한다. 부분 로딩된 목록으로 전체 덮어쓰기 금지. 신규 ID는 서버가 생성/예약하며 중복 방지. 기존 레코드는 `holding_id`/`liability_id`/`enrollment_id`로 대상 식별, 삭제/상태변경은 명시 요청만. 여러 등록이 있거나 이름만 모호하면 확인. 현재 `normalize_change_proposals`는 value 구조를 검사하지만 목록 병합·삭제 권한까지 보장하지 않으므로 담당 서비스가 검증한다.

`apply_profile_changes(changes, change_id, expected_version)`는 서버가 인증·승인된 요청만 호출. change_id 멱등성, 현재 version, 사용자 소유권, 요청 범위, 목록 무손실, 원본 값/제약 검사 후 트랜잭션 저장하고 재조회. 승인 거절·충돌·오류면 원본 유지, `applied` 선언 금지. 단순 기록 등록과 실제 금융거래/정책신청은 다른 개념이다.

- “적금을 가입하면?”, “대출을 갈아탄다면?”: 실제 저장 후보 없음.
- “현재 가입한 적금 금리 3%로 등록해 줘”: 기존 전체 목록 및 대상 확인, 사용자 보고 값으로 저장 후보, 승인 후 적용.
- “이 추천 상품이 좋아”: 추천 선택 또는 상담 목표일 뿐 실제 가입 확인 아님.
- 미등록 계약의 일회성 진술은 이번 작업의 조건부 계산 근거로만 사용한다. 검증된 기존 계약 ID 또는 baseline을 만들어내지 않는다. 정밀 구조화된 미등록 계약 비교가 필요하면 Supervisor와 별도 임시 계약 입력을 합의(이번 P0의 영속 스키마에 넣지 않음).

## 5. 가상 행동과 State 전달 (공동 작업)

Supervisor의 `scenario_state.assumptions.holding_actions` keep/terminate/subscribe 기존 계약 유지. `holding_ref`는 실제 active holding ID이며 확인된 동일 `baseline_ref`를 참조. 새 가입 목표는 가상 `target_criteria`로만 전달. 대출 상환/대환도 정확한 대출 ID를 참조하도록 Supervisor 담당이 `assumptions.liability_actions`를 추가한다(프로필 저장과 별개).

```json
{
  "liability_actions": [
    {"action": "repay", "liability_ref": "loan_01", "repay_all": true},
    {"action": "borrow", "target_criteria": {"liability_type": "rent_loan", "amount_krw": 10000000}}
  ]
}
```

가상의 대환 예시. `keep`/`repay`는 검증된 active `liability_id`; `repay`는 양의 `amount_krw` 또는 `repay_all=true` 중 하나. `borrow`는 기존 liability_ref 금지 및 신규 가상 조건. 상환액이 원금보다 클 수 있는 비용/수수료는 Fund에서 별도 검토. `holding_actions`와 `liability_actions`는 실제 Profile 목록을 직접 수정하지 않는다. 복수 분기는 동일 baseline과 기간 비교 기준을 공유한다. 정책의 신규 지원 가정은 Fund에 조건부 전달하며 실제 `policy_benefits`를 바꾸지 않는다.

검색 담당은 `search_spec`에서 필요한 레코드 ID와 목적을 지정한다. Dispatcher는 실제값→supplied_values→해당 overrides를 기존 helper로 합성하고, 해당 레코드·필요 사실·가상 행동만 `profile_view`로 전달한다. 일반 정책 안내/상품 비교에 전체 계약 목록을 로드하지 않는다. 계약 목록 필드는 `REPRESENTATIVE`/`SUPPLIED_FIELDS`에서 계속 제외하여 자연어 overlay로 전체 기록을 덮어쓸 수 없게 한다. 세부 필드별 조회/질문은 허용된 canonical 경로와 서버 타깃 선택을 사용한다.

## 6. 수정 파일 및 역할 분담

| 책임자 | 작업 |
|---|---|
| Profile 담당 (P0) | `backend/agent/profile/profile_db_service.py`: DB 실제 스키마 확인, 인증 범위 읽기/스냅샷/사실 API |
| Profile 담당 (P0) | `profile_agent.py`, `profile_validation.py`, `profile_change_policy.py`: 계약/부채/수혜의 식별·검증·변경 후보 준비 및 원본 보호 |
| Profile/DB 담당 (P0) | `services/models.py` 또는 실제 DB 스키마·migration, 승인 저장 서비스. JSONB/정규 테이블은 기존 물리 설계에 맞춤; 신규 필드 nullable, 기존 목록 보존 |
| Profile/상위 API 담당 (P0) | `profile_integration.py`, `api`/workflow 서비스: 인증된 요청별 포트 주입, 사용자 분리, read/commit 경계 |
| Supervisor 담당과 공동 (P0) | `supervisor/tools/profile_fields.py`: FIELDS/RECORD_FIELDS/읽기 경로·레코드/타입 검사, `policy_benefits` 포함/overlay 제외, 기존 Field Set 보존 |
| Supervisor 담당과 공동 (P0) | `profile_inspection.py`, `ports.py`, `scenarios.py`, LLM 스키마: baseline_ref/계약 범위·가상 대출 행동·레코드 검증 연결 |
| 검색 담당 | `financial_product_agent`, `policy_agent`, 공통 search: 카탈로그 ID 매칭 검증, 목적 기반 View/검색, 후보·facts 반환 |
| Fund 담당 | 계약·부채·정책 혜택 facts/가상 행동 입력 지원 및 금액 중복 방지, 실제/가정/미확인 구분 |

공용 스키마를 동시에 수정하는 파일은 사전에 담당자를 한 명 정하고, Profile 팀원은 필드/조회 계약 구현과 테스트를 먼저 공유한다. `profile_fields.py`와 LLM schema의 allowlist/검증을 함께 갱신해야 한다(필드만 DB에 넣으면 Supervisor가 거절할 수 있음). P1은 해지/상환 특약 원문·이력·금리 세분 보강. 실제 계약 특약 데이터가 없으면 P0에서 null/미확인 반환을 지원하면 된다.

## 7. 전달물 및 완료 기준

팀원 전달물: (1) 실제 DB 현재 스키마/마이그레이션 또는 적용 계획 (2) 샘플 입출력(가상 사용자) (3) Profile Agent/DB read/write 테스트 및 명령 (4) Supervisor 연동 방법과 미구현 항목. 개인 실제 데이터/DB 접속 정보는 공유하지 않는다.

| ID | 검증 항목 | 합격 기준 |
|---|---|---|
| P01 | 기존 holdings/liabilities 로드 | 기존 필드와 optional 신규 필드 호환, 0/null/[]/미로딩 구분 |
| P02 | 조회 권한 | 사용자 A가 B 계약/참조 조회 불가; LLM 사용자 ID 주입 불가 |
| P03 | 같은 기준일 계약 | 서버 baseline_ref 생성, 이미 로드된 경우도 유효 참조 확보, 다른 버전 비교 차단 |
| P04 | 실제 적금 등록/수정 | ID 병합·다른 상품 보존, 명시 승인 전 DB 불변, 동일 change_id 재시도 멱등 |
| P05 | 가상 해지/가입 | 실제 저장 후보 없음, 기존 active 계약 검증 후 시나리오만 생성 |
| P06 | 대출 참조/대환 | liability_ref 확인, 현재 적용금리/현재 공시 차이 보존 |
| P07 | 정책 수혜 | 신청/승인/지급 상태·실제 혜택 구분, 중복 기록 방지 |
| P08 | 카탈로그 누락/동명이 | ID 생성 금지, 사용자 등록 이름 유지 및 조건부 조회 |
| P09 | 누락 계약조건 | null 유지, 사용자 진술/문서 검증 구분, 타 사용자 자료·현재 공시로 대체 금지 |
| P10 | 저장 충돌/실패/부분 조회 | 다른 기록 유실·applied 허위 표시 금지, 최신 스냅샷 재조회 |
| P11 | 기존 소득·목표 | 기존 test_profile_agent 및 Supervisor 계약 테스트 회귀 없음 |
| P12 | 전체 통합 | 적금 유지 vs 교체 / 대출+적금 / 정책 중복수혜에서 필요한 필드만 전달, 실제 저장 없이 수행 |

실제 운영 DB에서 데이터가 존재한다는 가정으로 테스트를 통과시키지 않는다. DB 없는 단위 테스트, 모의 포트, 인증된 테스트 DB, 전체 그래프 순으로 검증한다. 변경 요청서의 P0/P1은 구현 우선순위 제안이며 담당자와 물리 DB 설계는 합의가 필요하다.
