# Supervisor 안정화 v31 — 구조화 출력과 Profile 연동

> **v33 최신 정본:** [Supervisor 안정화 v33](Supervisor_안정화_v33.md). 아래 문서는 개발 이력이다. v33에서는 `backend/agent/profile/`을 수정하지 않으며, 이전 문서의 Profile 본체·DB 서비스 수정 지시는 적용하지 않는다.

- 기준 GitHub main: `3b888fd9543e031bd2606891b464e43fde972d0b` (2026-12-02 조회)
- 기존 정본: [Supervisor 검색 연동 개정안 v30](Supervisor_개정안_v30.md), [Supervisor 개발 가이드](../agents/supervisor/Supervisor_Developer_Guide.md)
- 적용 범위: Supervisor LLM 출력, 인증 Profile 읽기 포트, Profile 준비 결과, 관련 테스트. 이 문서는 v30에서 변경되는 항목만 다룬다.

## 1. 변경하지 않는 계약

MainState 및 AgentInput/AgentOutput, 실행 노드 ID `product`, `policy`, `fund`, Reason → Tools/Plan → Finalize, 상위 Validator/Dispatcher/Collector, 시나리오와 의존성, 후보 예산, Evidence/Reflection/Final 연결을 유지한다. 신규 State key를 만들지 않는다. 승인된 실제 프로필 변경은 기존 승인 서비스만 수행한다. 신규 API 호출/LLM 호출을 추가하지 않는다.

## 2. LLM 출력 계약

현재 v30의 `agent/contracts/search_spec.py::normalize_spec()`를 정본으로 사용한다. `supervisor/llm/schema_constraints.py`는 기존 `spec_schema()`와 도메인 상수를 사용해 모델 노출 스키마를 분리한다. `adapter.py`의 Product/Policy/Fund 작업 모델과 PlanDraft의 union은 모델이 올바른 분기를 선택하도록 한다. Product/Policy는 검색 명령 필수, Fund는 검색 명령 금지. Product의 `semantic_query`는 값이 null이어도 거절한다. 금리, 필터, 사실 필드, value_ref 및 대출/적금 조합 등 런타임 제약은 기존 정본을 그대로 사용한다.

| 도메인 | recommendations | facts | mixed |
|---|---|---|---|
| Product | `product_types`, 정형 조건·정렬 | `targets`, `fact_fields` | 추천 조건 + 사실 조회 |
| Policy | `semantic_query`, 정책 조건·정렬 | `targets`, `fact_fields` | 의미 검색 + 사실 조회 |
| Fund | 검색 명령 없음 | 검색 명령 없음 | 검색 명령 없음 |

`facts`에는 `product_types`, `semantic_query`, `filters`, `sort`, `requested_limit`을 넣지 않는다. 추천 전용 스키마에서는 `targets`, `fact_fields`를 노출하지 않는다. 서버 정규화에서 허용하던 의미 없는 빈 목록 등의 레거시 입력까지 일괄 금지하는 변경은 아니다.

### 2.1 API 호출 경계

함수 이름 `supervisor_decision` 및 호출 방식은 유지한다. 모델에 노출되는 함수 인자만 `{ "decision": { ...기존 판단 객체... } }`로 감싸 최상위 object 아래에 종류별 `anyOf`를 구성한다. 이는 LLM 전송 전용 봉투이며 API 응답/MainState/전문 Agent 입력에는 포함되지 않는다. 기존 flat 응답도 읽을 수 있다.

```json
{
  "decision": {
    "kind": "submit_plan",
    "reason": "적금 후보 검색",
    "intent": {"purpose": "적금 추천", "operation": "new"},
    "execution_plan": {"tasks": [{
      "task_id": "savings_1",
      "agent": "product",
      "objective": "적금 후보 검색",
      "depends_on": [],
      "search_spec": {"mode": "recommendations", "product_types": ["savings"]}
    }]}
  }
}
```

`function_schema()`는 `kind`별, `tool_name`별 분기를 정의한다. `call_tool`의 Profile inspect/prepare, Memory, Scenario 입력 형태를 연결한다. `parse_decision()`은 Pydantic 검증과 기존 서버 계약으로 검증 후 flat dict를 반환한다. 잘못된 검색 명령은 수정을 위한 오류로 반환하며, 필드 삭제/조건 완화로 오류를 숨기지 않는다.

`strict=False`는 기존 API 모드 그대로 유지한다. 현재 선택 모델의 실제 API가 전체 nested schema를 받아들이는지는 실 API 시험 필요. 모델이 형식을 어겨도 서버 계약이 최종 방어선이다. 실제 API 오류를 Mock으로 대체하지 않는다.

## 3. Profile 명령과 응답

| 작업 | 실행 | 실제 프로필 반영 |
|---|---|---|
| inspect | 인증된 Profile DB read port, 지정 필드만 | 검증된 미로딩 값만 보충 |
| prepare | 서버가 실제 스냅샷을 주입한 Profile Agent | 추출 delta/모호함/변경 후보만, DB 저장 아님 |
| approve | 기존 승인 서비스 | 명시된 사용자 승인 이후 |

`is_temporary=true`와 `change_requested=true` 조합은 금지한다. 명시적으로 전달한 `change_requested=false`가 비상금 목표 추가 자연어 키워드보다 우선하며 실제 변경 후보는 만들지 않는다. 레거시 독립 호출에서 플래그를 아예 생략한 경우는 기존 추론을 보존한다. 가상 목표는 임시 delta로만 취급한다. 일회성 명확한 소득은 저장 요청이 없으면 추출 delta로 반환한다.

기존 적금 목록이 등록되어 있어도 신규 적금 계약 등록에 필요한 자료는 없을 수 있다. 이때 `financial_profile.holdings`를 미등록이라고 잘못 반환하지 않고 `missing_inputs=["holding_contract_details"]`로 별도 반환한다. 이 키는 기존 Supervisor 반환 정규화에서 이미 지원한다. 실제 계약 등록 기능/계약 ID 발급을 새로 구현하지 않는다.

`field_status`는 현재 스냅샷의 상태이며, `missing_info`는 실제 누락 필드, `missing_inputs`는 신규 작업 입력 부족, `extracted_info`/`ambiguities`는 추출 판단 자료이다. `0`, `false`, `[]`는 확인된 값이며 미등록으로 취급하지 않는다. DB 장애, 인증 실패, 미등록, 미로딩은 구분한다.

`normalize_profile_result()`는 기존 실제/임시 분리 계약을 유지한다. 잘못된 prepare 반환은 `profile_result_invalid` 관찰로 처리하여 원본/승인 상태를 보호한다. 기존 Supervisor Tools의 복구 경로와 호출 상한을 유지한다.

## 4. 인증 DB와 계약 스냅샷

Chat API → `bind_authenticated_ports()`와 Profile의 `build_profile_ports()`가 `build_profile_reader()`를 공통 사용한다. 기존 일반 조회 API `ProfileDBService.get_profile_fields()`의 외부 반환 형식은 유지한다. 인증된 성공 조회에서 Profile row가 없어 값이 반환되지 않는 경우 이 읽기 포트에서만 명시적 null로 표현한다. 실패를 누락으로 바꾸지 않는다.

- 요청에 holdings/liabilities/policy_benefits가 들어가면 해당 계약 필드를 한 스냅샷으로 조회한다(한 종류만 필요해도 지원).
- 동일 요청에 일반 필드가 있으면 별도로 요청한 필드만 읽고 도메인 단위가 아니라 필드 단위로 병합한다. 일반 필드는 계약 스냅샷과 같은 트랜잭션임을 보장하지 않는다.
- 계약 조회가 성공하면 `status`, `profile`, `field_status`, `missing_info`, 인증된 `baseline_ref`를 제공한다. 등록된 행 없음은 명시적인 `profile_not_registered` 코드로 식별한다.
- 같은 턴에 개별 계약을 각각 읽은 경우 두 스냅샷의 참조를 하나라고 가정하지 않는다. 필요한 계약 그룹을 한 번 함께 읽어 공통 baseline을 얻고 재사용한다. 이미 로드된 값과 달라지면 차단한다.
- 기존 DB 서비스는 실제 사용자 프로필을 수정하지 않지만 `profile_contract_snapshots`에 감사/참조용 스냅샷 레코드를 생성한다. 운영 DB에 테이블 및 권한 필요. 동일 스냅샷으로 확인할 수 없는 계약 비교는 확정하지 않는다.

## 5. State 전달

실제 프로필은 인증된 조회 또는 승인 서비스에 의해서만 보충/변경한다. 이번 상담에 제공한 실제 값은 `intent.supplied_values`, 가상값은 `scenario_state.scenarios[].overrides`, 저장 후보는 기존 `basic_profile_changes`/`financial_profile_changes`에 둔다. 기존 `source_with_reads()` / `attach_read_snapshot()` / `build_profile_view()`를 변경하지 않는다. Dispatcher에서 실제 → 일회성 → 해당 분기 순서로 필요한 필드만 투영한다. prepare의 추출 delta를 실제 프로필로 자동 쓰거나 모든 분기에 자동 복제하지 않는다. 명확한 값의 상담/가상 분류는 기존 Supervisor 결정 계약에 따른다.

## 6. 검증

프로젝트 루트에서 ZIP 적용 후 (Windows PowerShell):

```powershell
Set-Location backend
& .\.venv\Scripts\python.exe -m pytest -q tests/test_supervisor_v31_stability.py tests/test_profile_agent.py
& .\.venv\Scripts\python.exe -m pytest -q agent/supervisor/testing/test_contracts.py
```

첫 번째 명령은 신규 v31 회귀 테스트(모의 HTTP, 스키마 검증, 실제 프로필 prepare, 인증 읽기 Mock, 공통 baseline)를 실행한다. 두 번째는 이전 버전의 전체 계약 테스트이다. v30 이전 일부 테스트는 search_spec 및 후보 반환 fixture가 최신 계약과 일치하지 않으므로 별도 갱신이 필요할 수 있다. 검증을 통과시키기 위해 운영 검증기를 완화하지 않는다.

실제 API 테스트는 `OPENAI_MODEL`과 기존 .env의 접근 권한을 사용한다. 질문: "안녕하세요. 적금을 추천받고 싶어요.", "청년 지원금과 적금 추천", "매달 얼마 저축할 수 있어?", "세후 월급 300만 원으로 계산", "기존 적금 유지/해지 비교". 운영 개인정보 대신 테스트 계정/더미 데이터를 사용한다. `supervisor_test.py`의 기존 B-07 등 복합 테스트, 전체 API와 LangGraph 통합 테스트도 필요하다.

## 7. 연결부 점검 및 후속 협의

| 위치 | 판단 |
|---|---|
| `agent/contracts/search_spec.py` | 원본 변경 없음. 도메인 및 정규화 검증 그대로 사용. |
| `agent/graph/workflow.py` 및 검색 Agent | 기존 flat task/search_spec, 후보 상한, 실행 ID 유지. 코드 변경 필요 없음(실행 검증 별도). |
| Fund/Final/Reflection/Evidence | 공개 실행·결과 계약 변경 없음. 실 통합 회귀 필요. |
| Profile Agent/DB Port | 이 개정에 포함. 직접 호출에서 적금 등록 누락 정보는 missing_inputs로 소비해야 함. |
| `api/chat.py` | 인증 포트 연결은 공통 adapter를 통해 개선. 기존 `make_input(None, body.message)`는 다중 턴 State 복원하지 않으므로 API 담당자와 별도 협의. 이전 상담 복원/질문 답변 재개/승인 연결은 아직 구현 범위 밖. |
| 운영 PostgreSQL | snapshot 테이블/컬럼/사용자 권한 확인 필요. 스냅샷 조회는 기존 인증 서비스에 의존. |
| 기존 Supervisor 테스트 | v30 이전 task fixture 중 search_spec 누락, 공통 추천 budget, 후보 결과 형식 불일치 발견. 신규 v31 테스트와 별도로 갱신/기준 확인 필요. |
| Langfuse | 기존 callback 및 trace 연결 유지. 모델 함수 인자에 내부 decision 봉투가 생기므로 해당 원시 출력에 직접 의존하는 대시보드/로그 파서가 있다면 확인. |

현재 배포 확정 문서가 아니라 적용/검증 계획 및 변경 계약이다. 운영 API 키와 실제 DB를 사용한 검증은 별도 수행한다.
