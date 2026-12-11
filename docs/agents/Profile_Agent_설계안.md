# Profile Agent 설계안

> **설계 상태:** 목표 책임 및 구현 전환 계약. 기준 소스: main `9bb00fb5`. 본 문서의 개편 내용은 아직 코드에 적용되지 않았다.
> 상세 프로필 필드: [Profile State](Profile_State_설계안.md) · 내부 상담 기억 서비스: [Memory 설계안](Memory_설계안.md).

## 1. 목적

Profile Agent는 Supervisor 내부에서 호출되는 독립 전문 Agent로서 **사용자 정보의 확보·관리·확인 요청 및 상담 기억 관리**를 통합하여 담당한다. 기존 Profile 도구와 Memory Retrieval/Writer 기능을 논리적으로 흡수한다. 별도 Memory Agent 또는 상위 Memory 실행 단계를 두지 않는다. 인증된 DB 및 기존 Memory 저장 서비스는 물리적으로 분리되어 있어도 된다.

Supervisor는 상담 목적에 필요한 필수/추가 정보의 범위를 판단한다. Profile은 사용자 발화, 인증된 현재 프로필, 과거 상담 및 계약 참조를 확인하여 업무별 필요한 정보만 준비한다. 금융상품·정책 검색, 금융 계산 및 실제 거래는 하지 않는다.

## 2. 책임 범위

| 담당 | 책임 |
|---|---|
| Supervisor | 요청 의도, 작업 목적·필수/추가 정보 요구사항·호출 여부, 실행 계획·시나리오·예산 및 승인 대기 경로 확정 |
| Profile Agent | 현재 정보 조회·발화 추출·정규화·충돌 및 누락 검증, 상담 기억 조회·관리, 필요한 질문 작성·답변 해석, 계약 기준 스냅샷·변경 후보 준비, 업무별 Context 제공 |
| Dispatcher | 인증된 준비 결과와 요청 가정의 목적별 Field Set 투영, 작업/시나리오별 참조 전달 |
| 인증·저장 서비스 | 사용자 권한·명시 승인·버전·change_id 검사, 실제 영속 변경·재조회, Memory/결과 Snapshot의 안전한 저장 |
| Product / Policy / Fund | 공개 상품·정책 조사 및 관련 계산, 자기 결과의 검증. 필요한 도메인 입력을 구조적으로 요청하며 Profile을 직접 조작하지 않음 |

Supervisor가 사용자 DB를 직접 관리하거나 질문 문구를 직접 생성하는 것을 기본 경로로 사용하지 않는다. Profile은 최종 작업 계획 또는 시나리오를 직접 확정하지 않는다. 서버가 승인/쓰기/재개 상태를 소유하며 Profile이 저장 성공이나 사용자 승인 완료를 임의로 선언할 수 없다.

## 3. 입출력 계약

### 3.1 입력

기존 `agent/supervisor/contracts.py` 및 `tools/ports.py`의 ProfileRequest 공개 계약을 우선 재사용한다. 기존 `inspect`/`prepare`는 유지하거나 호환 어댑터로 계승한다. 다음은 추가할 논리적 정보 요구 계약이며 실제 필드명은 기존 포트와 충돌하지 않도록 연동 시 확정한다.

| 입력 | 의미 |
|---|---|
| `instruction`, `operation`, `is_temporary` | 기존 조회/준비 작업 및 일회성/영속/가상 구분 |
| `required_fields` | 현재 목적 또는 특정 작업 진행에 필수인 정보 경로 |
| `optional_fields` | 정확도·개인화 개선에 도움이 되지만 없다고 독립 작업을 중단하지 않는 정보 경로 |
| 요청/대상 참조 | `consultation_id`, `turn_id`, 관련 작업·시나리오·목표/계약/이전 답변 참조. 실제 서버가 주입한 값만 사용 |
| `current_profile`, 현재 사용자 메시지 | 인증 조회 결과 및 사용자의 명시 진술. 서버가 최소 범위를 주입 |
| 변경·조회 목적 | 기존 `change_requested`, 이전 상담 참조, 승인 필요 여부 등 |

필수 여부는 Supervisor가 목적별로 판단하며 Profile은 보유 여부·신뢰 상태·질문 필요성을 확인한다. 전문 Agent가 실행 중 발견한 `needed_fields`는 Supervisor/기존 상위 제어를 통해 목적과 필수도를 확인한 후 Profile에 전달한다. 일반 조회와 일부 조건부 후보 검색은 개인정보 없이 진행할 수 있다.

`inspect`는 읽기 전용 인증 포트에서 필요한 canonical 필드를 조회하고 직접 변경 후보를 만들지 않는다. `prepare`는 사용자 진술의 정규화와 누락/변경 후보 준비에 사용한다. 계약 비교의 `baseline_ref`는 인증된 계약 스냅샷 서비스만 발급한다. LLM이 인증 사용자 ID를 지정하거나 임의 DB 질의를 실행할 수 없다.

### 3.2 출력

기존 ProfileResult 및 필드 상태 의미를 유지하고 기억·질문·정보 확보 상태를 최소한으로 확장한다. 아래는 논리적 계약 예시다.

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
    # 목표 확장 항목: 기존 observations / pending_input / memory와 연동
    memory_context: NotRequired[dict[str, Any]]
    required_missing: NotRequired[list[dict[str, Any]]]
    optional_missing: NotRequired[list[dict[str, Any]]]
    clarification_drafts: NotRequired[list[dict[str, Any]]]
```

`profile`은 정규 nested profile 또는 추출 delta다. `missing_info`는 정규 경로, `field_status`는 미로딩·미확인·실패·권한 거부·모호함 등의 기존 의미를 보존한다. `changes`는 실제 저장 변경 후보이며 승인 상태는 서버 소유다. `baseline_ref`는 서버가 확인한 동일 기준 계약 참조, `branch_specs`는 준비 결과이지 확정 시나리오가 아니다. `verified_read/verified_fields`는 인증 포트의 실제 검증 결과에서만 생성한다.

질문 후보에는 대상 canonical 필드, 해당 목적/작업·시나리오, 누락 사유, 필수 여부, 이해하기 쉬운 질문을 연결한다. 기존 `pending_input`의 `id`, `question`, `fields`, `target`, `scenario_id`, `status`를 유지한다. 서버가 질문 ID와 재개 상태를 확정한다. 사용자에게 보여줄 질문의 본문과 필요한 확인 항목은 Profile이 작성한다.

`memory_context`는 실제 필요한 과거 상담/추천/결정/선호의 최소 참조와 조회 상태만 포함한다. 전체 장기기억을 MainState 또는 LLM 프롬프트에 복제하지 않는다. 기존 MainState의 `memory`, `memory_candidates`, `basic_profile`, `financial_profile` 및 내부 observations를 재사용하며 최상위 State 키의 추가를 전제하지 않는다.

## 4. 내부 처리 설계

```mermaid
flowchart TD
    S[Supervisor: 목적과 정보 요구사항] --> P[Profile Agent]
    P --> C[현재 발화 및 확인된 프로필 조회]
    P --> M[필요한 상담 기억 조회]
    C --> R[Resolver: 출처·현재성·실제/가상 구분]
    M --> R
    R --> V[정규화 / 충돌·누락 확인]
    V --> Q{정보 충족?}
    Q -->|충족| X[최소 Context / 계약 참조]
    Q -->|필수 누락| A[대상 작업의 질문 후보]
    Q -->|추가 누락| O[선택적 조건 / 필요한 확인 사항]
    X --> F[Supervisor 계획 / Dispatcher]
    A --> F
    O --> F
```

### 4.1 Resolver 및 출처 관리

| 유형 | 예시 | 처리 |
|---|---|---|
| 일회성 상담 정보 | 세후 월급 300만 원으로 계산 | 현재 상담에만 적용, 출처 구분 |
| 실제 저장 요청 | 실제 가입한 적금 금리 3% 등록 | 대상 ID·기존 목록 확인, 승인 변경 후보 |
| 가상 시뮬레이션 | 내년 월급 350만 원 / 적금 해지 가정 | 임시 가정, 실제 저장 금지 |
| 특정 계약/정책 수혜 조회 | 내가 가입한 적금 / 받고 있는 지원금 | 인증 조회 및 동일 기준 계약 스냅샷 |
| 이전 상담 | 지난번 추천한 상품·목표·선택 | `advice_ref`·기존 참조 복원, 최신성 구분 |
| 사용자 선호/결정 | 위험 회피, 이전 추천 거절 | 기억으로 관리, 실제 계약 사실로 확정 금지 |

현재 발화의 명확한 값, 인증 조회 결과, 기존 상담 기억, 이번 가정을 출처별로 구분한다. 충돌이 있으면 덮어쓰지 않고 해당 목적에 필요한 확인을 요청한다. 명확한 금액/ID/상태는 공통 파서와 Python 규칙을 사용하고 모호한 발화의 의미적 정리에만 필요한 LLM을 활용한다. 사용자 필드마다 모델을 호출하는 루프는 만들지 않는다.

### 4.2 Missing Info Checker / 정보 요청

1. Supervisor가 전달한 목적별 필수/추가 필드를 확인한다.
2. 현재 요청에서 이미 확인한 사용자 진술, 인증 조회, 재사용 가능한 이전 상담 참조를 활용한다. 동일 조회의 성공·실패를 요청 내에서 재사용한다.
3. 사용자가 이미 제공한 정보는 다시 묻지 않는다. 모호함, 서로 충돌하는 값, 최신성 문제는 해당 필드와 이유를 구분한다.
4. 필수 누락으로 영향을 받는 작업만 보류한다. 독립적으로 가능한 검색·계산·부분 답변은 진행할 수 있다. 선택 필드의 누락만으로 전체 상담을 중단하지 않는다.
5. 필요한 질문을 중복 제거하고 구체적인 질문 후보를 반환한다. Profile이 질문·응답 해석을 소유하고 기존 상위 `ask_user`가 UI 전달 및 `turn_id` 재개를 담당한다. 새 자체 interrupt 루프를 만들지 않는다.
6. 사용자 응답은 원래 질문 및 대상 작업·시나리오에 연결하고 검증한다. 동일 사실을 분기별로 반복해서 묻지 않는다. 사용자 정보 부족과 검색 원본에 없는 조건은 구분한다. 공시 자체의 결함은 사용자에게 재질문하거나 임의 추정하지 않는다.

`null`과 `0`, 미로딩 키와 빈 목록, 미확인과 권한 거부를 구분한다. 상세 목록은 모든 자산·부채를 증명하지 않는다. 기존 `ProfileDBService.get_profile_fields`의 인증 UUID·PostgreSQL 읽기 및 허용 필드 규칙을 재사용한다. 실제 DB 컬럼은 확인 후 변경한다. `holdings`, `liabilities`, `policy_benefits`와 계약 `baseline_ref`는 기존 상세 설계를 따른다.

### 4.3 Change Builder 및 저장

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

기존 `domain=basic/financial` 및 `*_profile_changes` 채널을 유지한다. 보유상품·부채·수혜 목록은 명시적 등록/수정 요청에 한해 기존 목록 전체를 확인한 후 안정 ID로 병합한다. 다른 레코드와 속성은 보존한다. 부분 로딩 상태에서 전체 목록을 저장하지 않는다. 실제 쓰기는 인증·명시 승인·버전 검증·멱등성 확인 후 저장 서비스가 수행한다. 실패를 성공으로 표시하지 않으며 가상 `holding_actions`/`liability_actions`는 저장 후보가 아니다. 추천 수락, 목표 반영, 실제 가입/신청은 별개 행위다.

### 4.4 Memory 기능 흡수

Memory Retrieval/Writer/Store는 Profile이 소유하는 내부 서비스 포트다. 독립 Agent나 상위 그래프 노드를 새로 두지 않는다. 기존 `agent/memory/` 저장/조회 코드와 스키마는 재사용할 수 있으며, 논리적 소유권 통합이 물리적 DB 병합을 뜻하지 않는다.

- 필요한 상담 기억, 이전 추천·결정 및 선호만 조회한다. 현재 계약/잔액/정책 수혜·판매 상태를 과거 기억으로 확정하지 않는다.
- `memory.retrieval_status`의 기존 상태(`not_requested/found/no_match/failed/access_denied`)와 `last_advice_ref`를 유지한다. 조회 실패는 실제 기억을 확보한 것으로 처리하지 않는다.
- 답변 전달 성공을 확인한 후 기존 후처리 포트와 연결한다. 실제 전달한 답변·원본 참조·사용자 명시 결정만 저장 후보로 삼으며 저장 실패는 첫 답변을 막지 않는다.
- 과거 상담의 수정/삭제, 접근권한, 저장 최소화, 중복 방지, 원본 참조 및 정정 전파는 [Memory 설계안](Memory_설계안.md)의 내부 서비스 계약을 따른다.

## 5. 데이터 안전 규칙

- 서버가 인증한 사용자만 자기 프로필·계약·수혜·기억을 조회한다. 인증 사용자 ID·비밀번호·토큰·계좌번호 전체를 LLM에 보내지 않는다.
- 인증된 실제 계약의 금리와 공개 신규 카탈로그 금리를 혼합하거나 덮어쓰지 않는다. 실제 계약과 가상 행동을 구분한다.
- 저장 목표 `goal_id`, 보유 `holding_id`, 부채 `liability_id`, 수혜 `enrollment_id` 및 카탈로그 ID를 구별한다. `baseline_ref`는 유효한 동일 기준 참조만 사용한다.
- 사용자가 말한 사실, 인증 조회로 확인된 값, 과거 기억, 추정·가정을 분리한다. 미확인 값을 실제 사실이나 0으로 치환하지 않는다.
- 저장 변경은 명시 승인, `change_id` 멱등성, 권한·버전 및 무손실 검사를 거친다. 불필요한 기억 저장·민감정보 노출·타인 정보 조회를 금지한다.
- 업무별 최소 Context를 전달하며 전체 프로필/장기기억을 모든 전문 Agent에 일괄 제공하지 않는다. Dispatcher의 허용 목록과 기존 Field Set을 유지한다.

## 6. 테스트 및 완료 기준

| ID | 사례 | 핵심 기대 결과 |
|---|---|---|
| TC-01 | 세후 월급 300만 원 추출 | `monthly_net_income_krw=3000000`, 실제/가정 구분 |
| TC-02 | 저축 가능액 누락 | 필수 정보만 확인, Profile이 질문 작성 |
| TC-03 | 소득 실제 저장 요청 | 명시 변경 후보 및 승인 전 불변 |
| TC-04 | 미래 소득 가정 | 저장 후보 없음 |
| TC-05 | 비상금 목표 추가 | 기존 목표 보존 |
| TC-06 | 등록 적금 조회 | 인증 범위, baseline_ref, 기존 계약금리 보존 |
| TC-07 | 계약 등록/수정 | 목록 무손실, 승인·ID·버전·멱등성 |
| TC-08 | 가상 해지/대환 | 실제 저장 금지 |
| TC-09 | 정책 수혜 이력 | 신청/지급 구분, 미확인 값 보존 |
| TC-10 | 인증·DB·버전 오류 | 타 사용자/원본 변경 차단 |
| TC-11 | 선택 정보만 누락 | 독립 작업/조건부 안내 지속 |
| TC-12 | 기존 상담과 현재 진술 충돌 | 해당 필드 확인, 기존 기억으로 실제값 덮어쓰기 금지 |
| TC-13 | 이미 제공한 필수 정보 | 중복 재질문 없음 |
| TC-14 | 일부 작업 필수 누락 | 부분 결과와 대상 질문, 같은 turn 재개 |
| TC-15 | 이전 추천 참조 및 저장 실패 | 현재 자료 확인, 실제 전달 후 저장, 실패 격리 |
| TC-16 | 여러 분기에서 동일 사용자 사실 필요 | 한 번 확인하고 공통 참조 재사용 |

기존 추출·금액·누락·목표·계약 스냅샷·실제 저장·검색/Fund 연동 테스트를 보존한다. 실제 개인정보 보호, Memory 정정/삭제, 질문 재개, 잘못된 출처 및 API/DB 장애를 추가 검증한다.

## 7. 구현 상태 및 다음 단계

이 문서는 기존 Profile 도구/서비스의 경로를 바탕으로 정리한 목표 책임 계약이다. 기존 main에는 `profile_agent.py`, `profile_validation.py`, `profile_change_policy.py`, 인증 PostgreSQL 조회·변경 서비스와 Memory 포트, Supervisor의 필드/질문 판단 코드가 존재한다. 새 책임 배분과 통합 Agent가 적용되었다는 의미는 아니다.

개발 순서: 기존 공개 Profile/Memory 포트 및 사용자 정보 출처 분석 → 목적별 필수/추가 요구 계약 정리 → Profile의 조회·질문·응답 관리 통합 → Supervisor/Dispatcher 및 후처리 연결 정리 → 기존 승인/저장/개인정보 보호 회귀 → 실제 운영 환경 검증. 독립 Memory 실행 경로는 이관이 확인된 뒤 제거하고 저장 서비스 자체를 삭제하지 않는다. 다른 담당자가 진행 중인 Supervisor 변경과는 공통 계약으로 맞춘다. 새로운 DB 스키마, 복수 저장소, Agent 서브그래프 또는 의존성을 불필요하게 추가하지 않는다.

## 8. 관련 문서

[멀티에이전트 설계안](../architecture/멀티에이전트_설계안.md) · [State 설계안](../architecture/State_설계안.md) · [Profile State](Profile_State_설계안.md) · [Memory 내부 서비스](Memory_설계안.md) · [Search Agents](Search_Agents_설계안.md)
