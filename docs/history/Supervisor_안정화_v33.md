# Supervisor 안정화 v33 — 기존 Profile 계약 호환 및 승인 후보 버전 관리

- 기준: `encore-ai-campus/mle-01-final-team1` main `3b888fd9543e031bd2606891b464e43fde972d0b` (2026-12-02 재확인).
- 정본: 본 문서는 v31·v32의 연동 안정화를 계승하되 Profile 담당자의 코드를 수정하지 않는 구현으로 대체한다. 상충하는 이전 문서의 Profile 수정 지시는 적용하지 않는다.
- 적용: ZIP의 `backend/`와 `docs/`를 기존 프로젝트 루트에 그대로 병합하고 포함된 동일 경로 파일만 덮어쓴다. 설치 스크립트, 별도 환경설정, 폴더 전체 삭제는 필요하지 않다. 최신 main 기준 완성 파일로, v31/v32를 먼저 설치할 필요가 없다.

## 1. 책임 경계

`backend/agent/profile/`, 기존 Profile 테스트, 승인 서비스/라우터/DB 스키마를 수정하지 않는다. Profile Agent는 기존 `ProfileRequest`와 `ProfileResult`를 제공하며 Supervisor 내부 Adapter가 계약 차이를 처리한다. 실제 저장 및 승인 등록은 팀 Profile/API 담당자가 맡는다.

변경하지 않는 계약: MainState 최상위 구조, 전문 Agent 실행 ID 및 입출력, DAG·시나리오·후보 예산, 상위 Validator/Dispatcher/Collector 및 Evidence/Reflection/Final Advice. `product`, `policy`, `fund`를 변경하지 않는다. `agent/contracts/search_spec.py`를 기존 런타임 정본으로 유지한다.

| 구성 | 책임 |
|---|---|
| `llm/adapter.py`, `schema_constraints.py`, `openai_api.py` | 판단/도구/검색 도메인별 구조화 출력, 기존 런타임 정본 검증 |
| `tools/integration.py`, `ports.py` | 인증된 Profile/Memory 포트 연결 및 기존 요청 전달 |
| `tools/profile_read_adapter.py` | 기존 DB 조회 반환 호환, 스냅샷 병합, 승인 후보용 읽기 전용 버전 연결 |
| `tools/profile_prepare_adapter.py` | 기존 Profile Agent 반환 형식의 제한적 호환 처리 |
| `tools/profile_change_version.py` | 명시적 실제 변경 준비 전 기준 스냅샷 확보, 반환 검증 및 버전 고정 |
| `nodes/tools.py`, `nodes/finalize.py` | 내부 관찰 기록 및 승인 후보의 최종 검증/반환 |
| `state.py`, `nodes/reason.py`, `supervisor_main.py` | 내부 기준 출처, 연결 상태, 외부 trace에서 기준 원본 제외 |

## 2. 기존 Profile Agent와의 연결

### Inspect

- 기존 `get_profile_fields(fields)`와 `get_contract_snapshot(fields)`를 호출한다. 일반 조회의 등록된 행은 요청 필드 전체를 반환해야 한다. 요청 필드가 누락된 부분 행을 미등록으로 꾸미지 않는다.
- 기존 DB 서비스가 미등록 행을 생략하는 동작과, 계약 스냅샷의 정확한 레거시 응답 `{"status":"unavailable","profile":{},"baseline_ref":null}`을 수용한다. 후자의 형태는 기준 커밋에서 실제 미등록 행에만 반환된다. 그 밖의 실패/권한 거부는 미등록으로 간주하지 않는다.
- 계약 스냅샷에 `missing_info`가 없는 경우 명시된 `field_status`에 근거하여 구성한다. 계약 및 일반 필드는 영역별로 깊게 병합하며 기존 필드를 삭제하지 않는다. 계약 그룹의 공통 baseline은 동일 계약 스냅샷으로부터 확보한다. 일반 조회 필드까지 동일 스냅샷 시점이라는 보장은 하지 않는다.
- 기존 `get_contract_snapshot`의 기술적 스냅샷 기록 생성은 기존 Profile 서비스 책임이다. 실제 프로필 변경/금융 거래는 하지 않는다.

### Prepare

Supervisor는 기존 Profile Agent의 공개 입력인 `instruction`, `is_temporary`, `current_profile`, 선택 `required_fields`, `change_requested`만 전달한다. 인증 사용자 ID와 버전은 모델이 생성하는 입력이 아니다. 현재 Agent의 소득 파서 및 후보 생성 규칙을 복제하지 않는다.

| 기존 Profile 반환 | Supervisor Adapter의 처리 |
|---|---|
| 일회성 소득 입력에서 `profile={}`이고 명확한 `extracted_info`만 존재 | 기존 메타데이터 검증을 통과한 직접 매핑 소득만 별도 delta에 보존. 실제 State를 수정하지 않음 |
| `change_requested=false`인데 레거시 비상금 목표 변경 후보가 생성됨 | 기존 후보 검증 후 알려진 비임시 기본 목표 후보만 차단. 경고 `profile_unrequested_goal_proposal_ignored`; 자동 저장/가상 목표 변환 금지. 기타 무권한 후보는 반환 실패 처리 |
| 신규 적금 등록 정보 부족이 `missing_info`의 `financial_profile.holdings`로 표현됨 | 요청된 기존 필드의 실제 누락과 구별할 수 있을 때만 `missing_inputs=["holding_contract_details"]`로 변환. 필요한 기존 holdings가 미로딩/미확인인 경우 원래 상태 유지 |
| `ambiguities` 또는 미지원 소득 | 의미와 금액 원본 보존. 세전/세후 환산, 등록 필드 추정 금지 |
| 정상 실제 변경 후보 | 기존 후보 검증 후 서버가 확보한 버전 추가 |

이미 개선된 Profile Agent가 `missing_inputs` 또는 일회성 delta를 직접 반환하더라도 그대로 검증·사용한다. Profile 담당자가 향후 계약을 개선하면 이 Adapter의 좁은 호환 분기를 제거할 수 있다.

## 3. expected_version 확보

기존 Profile 본체를 변경하지 않고 `bind_authenticated_ports(authenticated_user_id=UUID(...))`에서 버전 읽기 포트를 구성한다. 실제 `/api/chat`은 기준 커밋에서 이 바인딩을 사용한다.

1. Profile 담당자가 `get_profile_change_snapshot(fields)`를 이미 제공하는 버전이면 해당 읽기 함수를 우선 사용한다. 실패 시 다른 데이터 소스로 우회하지 않는다.
2. 기준 main에는 위 메서드가 없다. Supervisor의 `build_profile_change_reader()`가 한시적 호환 어댑터로 기존 `profile_db_service.TABLES` 및 `SessionLocal`을 재사용한다. 인증된 UUID로 WHERE 절을 제한하고, 허용된 요청 필드 및 각 행의 `version`을 같은 SELECT에서 읽는다. DB 스키마 추가, 테이블 리플렉션 중복, 프로필/승인 데이터 쓰기, 새로운 HTTP 호출은 없다.
3. 이 직접 읽기는 `is_temporary=false`, `change_requested=true`인 prepare에서만 호출된다. 기본/금융 도메인별 최대 1 SELECT. 현재 후보 생성에 필요한 목표·소득·생활비·부채 상환액 및 명시 `required_fields`를 조회한다. 기존 계약/조회 필드 allowlist를 사용하고 `version`은 모델이 요청할 수 없다.
4. 읽은 기준의 깊은 복사본을 기존 Profile Agent에 주입한다. 후보 생성 이후 새 버전으로 교체하지 않는다. DB 행/필드/유효한 양의 정수 버전이 없거나 기존 관찰과 충돌하면 승인 후보를 내지 않는다.
5. `normalize_prepare_result()`가 기존 결과 계약을 처리한다. Agent가 자체적으로 `expected_version`을 넣는 것은 raw 후보 검사에서 차단된다. `profile_change_version.py`가 기준 버전과 변경 전 값을 내부 `change_baseline`에 보존한다.
6. Finalize에서 기준 출처와 버전, 중복 후보 및 목표 보존을 검증한다. 같은 도메인의 서로 다른 버전 후보를 섞지 않는다. Finalize에서 버전을 재조회하지 않는다. 동일 요청 내 같은 명시적 prepare는 기존 결과와 기준을 재사용한다.
7. 기존 `basic_profile_changes`/`financial_profile_changes` 배열의 각 승인 후보에 `expected_version`을 추가한다. `change_baseline` 자체는 MainState/LLM 컨텍스트/사용자 정의 도구 trace에 전달하지 않는다. 기존 LangGraph/Langfuse의 전체 State 추적은 운영 환경 개인정보 설정을 별도 확인한다.

장기적으로 Profile 담당자가 읽기 전용 `get_profile_change_snapshot(fields)`를 공개하면 기존 테이블/세션 의존성을 제거하는 것을 권장한다. 현재 호환 fallback은 기준 main의 모듈 내부 이름에 의존하므로 담당자가 DB 레이어를 바꾸면 이 연결부만 조정한다.

별도 `profile_integration.py::build_profile_ports()` 또는 `get_authenticated_profile_ports()`는 팀원 파일이므로 변경하지 않는다. 그 경로는 기존 연결을 사용하며 versioned port가 없으면 실제 승인 후보 발행을 차단한다. 승인 후보까지 필요한 호출은 `bind_authenticated_ports()` 또는 명시적인 서버 소유 versioned port 주입을 사용한다. 로컬 테스트에도 양의 버전이 있는 fixture가 필요하다.

## 4. API 승인 반환

```json
{
  "financial_profile_changes": [
    {"change_id":"change_0123456789abcdef","field":"monthly_net_income_krw","value":3500000,"status":"needs_confirmation","expected_version":3}
  ]
}
```

`register_supervisor_change(candidate=candidate, expected_version=candidate["expected_version"])`에 서버 내부의 인증된 상담 결과를 전달한다. Supervisor change ID와 DB 승인 요청 UUID는 별개다. 모델/프런트가 기준 버전을 지정하거나 변경하지 않는다. 현재 등록 서비스는 월 세후 소득 및 연 세전 소득만 지원하며 기본 프로필 후보는 별도 승인 API 연동이 필요하다. 동일 버전 후보를 여러 개 순차 승인할 경우 앞선 승인으로 버전이 증가할 수 있으므로 나머지 후보는 기존 충돌 정책을 따른다. 자동 최신 버전 부여는 하지 않는다.

## 5. Product SearchSpec

v31의 도메인/모드/판단 분리와 기존 `normalize_spec()` 검사 유지. Product 추천에서 `product_types`가 필수이고 `semantic_query`는 금지(null 포함). Policy 추천은 의미 검색, Fund는 검색 명령 없음. Product facts/mixed, Policy facts/mixed 계약은 v31 참고. 모델의 함수 인자는 `{"decision":{...}}`이며 내부/외부 실행 계약은 기존 flat 판단 객체로 유지한다. 예전 flat 응답도 해석한다. 잘못된 도메인 입력은 검증 및 기존 복구 경로로 처리하며 조건을 삭제하지 않는다. `strict=False`와 기존 모델/환경 변수는 유지한다.

```json
{"agent":"product","search_spec":{"mode":"recommendations","product_types":["savings"]}}
```

## 6. 검증 및 남은 작업

이 패키지의 Python 파일 문법 검사 및 ZIP 무결성 검사. 격리된 테스트 환경에서 50개 회귀 항목 통과: 기준 원본 `profile_agent.py`와 새 Supervisor Adapter/ports/Tools/Finalize, 일부 원본 검증기 재현 및 미사용 모듈 fixture, 로컬 SQLite 두 사용자 행 범위 조회 및 SELECT-only 테스트를 포함한다. 전체 원본 저장소를 네트워크 제한으로 내려받지 못하여 전체 LangGraph, 실제 Supabase, 실제 OpenAI API, 프런트 E2E는 실행하지 않았다. 격리용 소스 및 mock 모듈은 ZIP에 넣지 않는다.

팀 환경에서 적용 후 검증 (설치용 명령 아님):

```powershell
cd backend
& .\.venv\Scripts\python.exe -m pytest -q tests/test_supervisor_v31_stability.py tests/test_supervisor_v32_version.py tests/test_profile_agent.py
```

- 적금 추천 → Product 검색 계획 정상, `SEARCH_SPEC_WRONG_DOMAIN` 재현 여부 확인.
- 명시 소득 변경 → expected_version 있는 승인 후보. 생성 이후 DB 변경 → 기존 승인 서비스의 버전 충돌 검출 확인.
- 가상/일회성 소득, 모호한 입력, 기존 계약 조회와 신규 등록 입력 부족을 구분하는지 확인.
- 기존 `agent/supervisor/testing/test_contracts.py`의 구 검색 fixture 및 버전 없는 저장 후보 fixture는 현행 v30/v32 계약을 반영하여 별도 갱신해야 한다. 기존 장문 Developer Guide와 내부 README는 보존하며 이 문서가 변경 계약의 최신 정본이다.
- `/api/chat`의 요청별 새 State 생성에 따른 상담 재개 문제와 실제 승인 등록·사용자 확인 버튼은 이번 패치 범위가 아니다.

이 ZIP은 팀원 Profile 파일을 포함하지 않는다. 이전 v31/v32 ZIP을 이미 적용하여 Profile 파일이 변경된 경우 이 ZIP만으로 기존 Profile 파일이 자동 복구되지 않는다. 해당 파일은 팀원의 최신 원본과 비교한 뒤 담당자와 협의하여 복원한다. 기존 로컬/팀원 수정 사항은 덮어쓰기 전에 확인하며, GitHub 브랜치 생성이나 커밋은 수행하지 않았다.
