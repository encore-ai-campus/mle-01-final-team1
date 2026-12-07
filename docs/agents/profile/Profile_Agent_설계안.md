# Profile Agent 설계안 — v4 연동 개정안

> 작성 기준 2026-11-30 · main `ec0d0c8` 기준 현재 구현 확인 및 다음 개발 계약. 새 기능은 아직 구현되지 않았다.
> 프로필 상세 정본: [Profile State](Profile_State_설계안.md). 팀원 작업 세부: [Profile Agent 변경요청서](Profile_Agent_변경요청서.md).

## 1. 목적

사용자 발화와 인증된 기존 프로필에서 필요한 사실, 누락 상태, 실제 저장 변경 후보를 준비한다. 보유상품·부채·정책 수혜 이력을 기존 금융 프로필의 선택 필드로 활용하며, 검색 에이전트나 Fund에게는 작업에 필요한 일부 데이터만 제공한다. 실제 금융 거래·정책 신청을 수행하지 않는다.

## 2. 책임 범위

| 담당 | 책임 |
|---|---|
| Profile Agent / 서비스 | 조회(인증 포트), 검증, 발화 추출, 실제/가상 구분, 변경 후보, 필요 계약 스냅샷 및 사실 제공 |
| Supervisor | 호출 여부·필요 필드 판단, 승인 대기, 질문, 가상 분기 및 작업 계획 확정 |
| Dispatcher | 기존 프로필/일회성 입력/가상 가정 병합, 목적별 Field Set 투영, 필요한 계약 ID 선택 |
| 저장 서비스 | 인증·승인·버전·change_id 검사, 실제 영속 변경, 재조회 |
| Product / Policy / Fund | 공개 상품·정책 조사 및 관련 계산. Profile은 직접 호출하지 않음 |

## 3. 입출력 계약

### 3.1 입력

`agent/supervisor/contracts.py`와 `tools/ports.py`의 ProfileRequest를 유지한다. 실제 조회와 임시 정보 준비를 구분한다.

| operation | 입력 및 제약 |
|---|---|
| `inspect` | `instruction`, `is_temporary=true`, `fields`(canonical 정규 경로 목록); 서버 인증 읽기 포트. 직접 변경 후보 금지 |
| `prepare` | `instruction`, `is_temporary`, `required_fields?`, `change_requested?`; `current_profile`은 서버가 주입. DB 임의 조회·저장 금지 |

계약 비교에서 필요한 `baseline_ref`를 확보하는 스냅샷 및 상세 사실 API는 인증 서비스에 연결한다. 자세한 제안 시그니처는 변경요청서 §3. LLM이 인증 사용자 ID를 지정할 수 없다.

### 3.2 출력

```python
from typing import Any, NotRequired, TypedDict

class ProfileResult(TypedDict):
    profile: dict[str, Any]
    missing_info: list[str]
    changes: NotRequired[list[dict[str, Any]]]
    baseline_ref: NotRequired[str]
    field_status: NotRequired[dict[str, str]]
    branch_specs: NotRequired[list[dict[str, Any]]]
    missing_inputs: NotRequired[list[str]]
    extracted_info: NotRequired[list[dict[str, Any]]]
    ambiguities: NotRequired[list[dict[str, Any]]]
```

`profile`은 조회한 정규 nested profile 또는 prepare의 추출 delta. `missing_info`는 정규화된 누락 경로이며, 미로딩·미확인·실패·권한 거부·모호함은 기존 `field_status` 규칙으로 구분한다. `changes`는 실제 저장 변경 후보(승인 상태는 서버 소유), `baseline_ref`는 서버가 발급한 동일 기준 계약 스냅샷 참조. `branch_specs`는 검증된 준비 정보가 필요한 경우에만 사용하며 최종 시나리오가 아니다. 소득 추출 메타데이터는 기존 계약 유지. `verified_read/verified_fields`는 Supervisor의 읽기 검증 단계가 생성하는 내부 표시이며 Profile이 임의로 사실을 확정하지 않는다.

## 4. 내부 처리 설계

### 4.1 Resolver

| 유형 | 예시 | 처리 |
|---|---|---|
| 일회성 상담 정보 | 세후 월급 300만 원으로 계산 | 이번 상담에만 |
| 실제 저장 요청 | 실제 가입한 적금 금리 3%를 등록 | 대상과 기존 목록 확인, 변경 후보 |
| 가상 시뮬레이션 | 내년에 월급이 350만 원이면 / 적금을 해지한다면 | 임시 가정만, 저장 후보 없음 |
| 특정 계약/정책 수혜 조회 | 내가 가입한 적금 / 받고 있는 지원금 | 인증 조회 및 동일 기준 스냅샷 |

기존 소득 추출·목표 처리 보존. 명확한 숫자/ID/상태 검증은 Python; 모호한 발화 해석은 Supervisor의 기존 판단을 사용. 새 LLM 호출을 프로필 필드마다 실행하지 않는다. 상품명만으로 특정 개인 계약을 추정하지 않는다.

### 4.2 Missing Info Checker / 조회

이미 조회한 성공·실패는 같은 요청에서 재사용하고 필요한 값만 일괄 조회한다. 일반 정보 안내에는 개인정보 불필요. `null`과 `0`, 미로딩 키와 빈 목록 구분. 목록은 저장된 상세 레코드만 나타내므로 전체 자산/부채 0으로 해석하지 않는다. 진행을 막는 경우에만 Supervisor가 추가 질문을 결정한다.

현재 `ProfileDBService.get_profile_fields`의 인증 UUID와 PostgreSQL 읽기 방식을 유지한다. `holdings`, `liabilities`, `policy_benefits` 및 신규 레코드 필드를 허용 목록과 DB에 일치시킨다. 실제 DB 컬럼/물리 구조는 확인 후 변경. 계약 유지/해지/상환 시 동일 기준일·버전 `baseline_ref`를 발급/검증하며, 이미 State에 로드된 레코드에도 유효한 참조가 필요하다. 개인 계약 사실과 공개 Neo4j 상품 금리/정책 최대 혜택을 구분한다.

### 4.3 Change Builder

```json
{
  "profile": {},
  "missing_info": [],
  "changes": [{
    "change_id": "change_001",
    "domain": "financial",
    "field": "monthly_net_income_krw",
    "value": 3500000
  }]
}
```

기존 `domain=basic/financial` 및 `*_profile_changes` 채널 유지. 보유상품/부채/수혜 목록은 명시 등록·수정 요청에 한해 기존 전체 목록을 확인하고 안정 ID로 병합한 `value`만 제안. 다른 레코드/속성 무손실. 부분 로딩 상태에서는 전체 목록 저장을 금지한다. 실제 쓰기는 승인 및 버전 검사 후 별도 저장 서비스가 처리한다. 가상 `holding_actions`/`liability_actions`는 저장 변경 후보가 아니다.

## 5. 데이터 안전 규칙

- 인증된 사용자만 자신의 계약·수혜를 조회. 동일한 실제 baseline과 출처를 비교 분기에서 재사용한다.
- 조회된 실제 개인 계약금리는 신규 카탈로그 금리로 덮어쓰지 않는다. 미확인 ID/특약/수혜 상태는 생성하지 않는다.
- 사용자 진술과 확인된 계약자료 구분. 승인 대기·실제 등록·가상 행동을 혼동하지 않는다.
- 목표는 `goal_id`, 계약은 `holding_id`, 부채는 `liability_id`, 수혜는 `enrollment_id`로 식별. 카탈로그 ID와 별개.
- 실제 저장은 명시 승인, change_id 멱등성, 버전, 권한 및 원본 무손실 검사 필수. 실패를 성공 표시하지 않는다.
- 전체 계약 원장·계좌번호·인증정보를 LLM 또는 MainState에 포함하지 않는다.

## 6. 단위 테스트 설계

| ID | 테스트 | 핵심 기대 결과 |
|---|---|---|
| TC-01 | 세후 월급 300만 원 추출 | monthly_net_income_krw=3000000 |
| TC-02 | 저축 가능 금액 문의 | 필요한 누락 정보만 보고 |
| TC-03 | 월급 350만 원 실제 저장 요청 | 소득 기준이 명확할 때 변경 후보 |
| TC-04 | 내년 월급 350만 원 가정 | 실제 저장 후보 없음 |
| TC-05 | 비상금 목표 추가 | 기존 목표 보존 |
| TC-06 | 등록 적금 조건 조회 | 인증 범위 및 baseline_ref, 계약금리 보존 |
| TC-07 | 실제 적금 등록/수정 | 승인 전 불변, 목록 무손실, ID·버전 검사 |
| TC-08 | 가상 해지/대환 | 저장 후보 없음, 검증 계약 참조만 |
| TC-09 | 수혜 이력 | 신청/지급 구분, 중복 검증, 미확인 값 보존 |
| TC-10 | 인증·DB·버전 오류 | 다른 사용자/원본 변경 차단, 상태 구분 |

평가 기준은 기존 추출/금액/누락/변경 후보/실제·가상/목표 보존을 유지하고 스냅샷, 자료 근거, 저장 멱등성, 카탈로그 매칭 및 검색/Fund 연동을 추가한다. 세부 P01~P12 수용 테스트는 변경요청서 §7.

## 7. 구현 상태 및 다음 단계

현재 확인: `profile_agent.py`의 소득·목표 규칙, `profile_validation.py`, `profile_change_policy.py`, PostgreSQL 읽기 서비스 및 인증 포트 생성, Supervisor의 필드/스냅샷 검증과 기존 테스트 코드 존재. 실제 PostgreSQL 운영 스키마·실 조회·쓰기·baseline 발급·신규 목록 등록·신규 수혜 필드·전체 서비스 실행은 미검증 또는 미구현이다.

우선순위: 기존 프로필 스키마와 DB 확인 → 계약/수혜 읽기 및 스냅샷 → 변경 후보/저장 서비스 → Supervisor/Dispatcher/Fund 연동 → 회귀/인증 테스트. 신규 필드와 P0/P1, 담당 파일은 [변경요청서](Profile_Agent_변경요청서.md)를 따른다. 본 문서는 개발 합의안이며 완료 보고가 아니다.

## 8. 관련 문서

[멀티에이전트 설계안](../../architecture/멀티에이전트_설계안.md) · [State 설계안](../../architecture/State_설계안.md) · [Profile State](Profile_State_설계안.md) · [Search Agents](../search/Search_Agents_설계안.md) · [Profile Agent 변경요청서](Profile_Agent_변경요청서.md)
