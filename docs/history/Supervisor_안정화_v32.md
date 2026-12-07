# Supervisor 안정화 v32 — 변경 후보 기준 버전 고정

> **v33 최신 정본:** [Supervisor 안정화 v33](Supervisor_안정화_v33.md). 아래 문서는 개발 이력이다. v33에서는 `backend/agent/profile/`을 수정하지 않으며, 이전 문서의 Profile 본체·DB 서비스 수정 지시는 적용하지 않는다.

- 기준: `encore-ai-campus/mle-01-final-team1` main `3b888fd9543e031bd2606891b464e43fde972d0b` (2026-12-02).
- 적용: v31·v32 누적 변경이 반영된 완성 파일을 기존 프로젝트 루트에 그대로 덮어쓴다. 별도의 적용 스크립트는 없다. [v31](Supervisor_안정화_v31.md)의 SearchSpec/LLM 출력/도구 연동 계약은 유지한다. [개발 가이드](../agents/supervisor/Supervisor_Developer_Guide.md)와 [v30](Supervisor_개정안_v30.md)의 상충 내용보다 본 문서가 우선한다.
- 운영 검증: 실제 Supabase, OpenAI API 및 전체 LangGraph 통합은 적용 후 팀 환경에서 수행한다.

## 0. 덮어쓰기 ZIP 적용

- ZIP 최상위의 `backend/`와 `docs/`를 기존 프로젝트 루트에 병합하고, 포함된 동일 경로 파일만 덮어쓴다. 기존 폴더 전체를 삭제하지 않는다.
- 기준 main은 위에 표시된 커밋이다. 그 이후 팀원이 수정한 파일이나 로컬 변경 사항이 있다면 덮어쓰기 전에 차이를 확인한다. 이 ZIP에는 자동 충돌 검사·백업 설치기가 없다.
- v31 적용 여부와 무관하게 동일한 v32 완성 파일을 사용한다. 설치용 스크립트, payload/work 폴더, 캐시 및 격리 검사 더미 파일은 포함하지 않는다.
- 기존 장문 개발 가이드(`Supervisor_Developer_Guide.md`), Supervisor 내부 `README.md` 및 레거시 `agent/supervisor/testing/test_contracts.py`는 이 덮어쓰기 배포본에서 그대로 보존한다. 최신 계약은 이 문서와 v31 문서가 정본이며 v30 문서에는 최신 정본 링크를 추가했다. 기존 테스트 파일의 v30 이전 fixture 및 버전 없는 변경 승인 fixture는 현재 계약과 차이가 있을 수 있다. 신규 회귀 테스트 및 Profile Agent 기존 테스트의 해당 변경은 포함한다.

## 1. 목적과 책임

팀 Profile 승인 서비스의 `register_supervisor_change(candidate, expected_version)`와 Supervisor의 변경 후보 계약을 연결한다. `expected_version`은 현재 값을 읽는 시점의 DB 행 버전이며, 변경 후보 생성 후 최신 버전을 다시 읽어 붙이지 않는다. API 담당자의 DB 승인 요청 등록, UUID 발급, 승인·거절 및 사용자 확인 버튼은 수정하지 않는다.

기존 MainState 최상위 필드, 전문 Agent 실행 ID/입출력, DAG, 후보 예산, 상위 그래프 구조를 유지한다. `basic_profile_changes`와 `financial_profile_changes` 내부 객체에만 `expected_version`을 추가한다. 내부 `ToolObservation.change_baseline`은 서버 전용이며 MainState, LLM 컨텍스트, 외부 도구 trace에는 복제하지 않는다.

## 2. 명령 및 처리 경로

LLM의 기존 prepare 명령은 바뀌지 않는다.

```json
{
  "kind": "call_tool",
  "reason": "명시된 소득 변경 후보 준비",
  "tool_name": "profile_agent",
  "tool_input": {
    "operation": "prepare",
    "instruction": "세후 월급 350만 원으로 저장해 줘",
    "is_temporary": false,
    "change_requested": true
  }
}
```

LLM은 `version`, `expected_version`, `current_profile`, 인증 사용자 ID를 명령에 넣을 수 없다. 변경 후보 준비는 실제 저장이 아니다.

1. 인증된 사용자 UUID로 `bind_authenticated_ports()` 또는 `build_profile_ports()`가 Profile 읽기/준비 포트를 구성한다.
2. `nodes/tools.py`는 기존 명령 검증을 수행한다. 오직 `is_temporary=false`, `change_requested=true`인 prepare에서 `get_profile_change_snapshot(fields)`를 호출한다. 단순 상담, 조회, 가상 시나리오에는 이 조회를 하지 않는다.
3. `ProfileDBService`는 필요한 필드와 `version`을 같은 SELECT에서 읽는다. DB 프로필 행이 없으면 해당 영역을 반환하지 않는다. 기본/금융 프로필의 버전은 독립적이다. 이 조회는 계약 snapshot INSERT를 하지 않으며 실제 프로필을 변경하지 않는다.
4. 조회된 스냅샷의 깊은 복사본을 Profile Agent에 전달한다. 필요한 최소 필드는 `goals`, 월 세후 소득, 연 세전 소득, 월 생활비, 월 부채 상환액과 명령에 명시된 `required_fields`이다. 현재 Profile Agent가 지원하는 후보는 소득 및 목표다. 신규 변경 유형을 추가하면 이 조회 투영 및 후보 검증을 함께 개정한다.
5. 기존 `normalize_profile_result()`가 반환과 명시적 저장 의도를 검증한다. Profile Agent가 반환에 임의 `expected_version`을 넣으면 기존 변경안 허용 필드 검증에서 차단된다.
6. `profile_change_version.py`가 검증된 후보에 준비 직전 읽은 버전을 고정한다. 후보의 실제 이전 값/버전은 내부 `change_baseline`에만 둔다. 변경된 필드가 기준 조회에서 빠졌거나, MainState에 이미 확인된 값/버전과 충돌하면 실패한다. 이 준비 조회의 데이터는 실제 Profile State를 새로 덮어쓰지 않는다.
7. `finalize.py`는 후보와 내부 기준을 다시 비교하고 동일 도메인 내 상이한 버전을 거절한다. 목표 병합의 기준은 후보 생성 시 조회된 goals다. Finalize에서 DB를 다시 읽거나 버전을 재계산하지 않는다.
8. MainState의 기존 변경 후보 배열을 통해 API가 값을 그대로 전달한다. `api/chat.py`는 `as_jsonable()`로 배열을 직렬화하므로 현재 소스의 응답 구조는 그대로 사용할 수 있다.

## 3. 반환 계약

예시: 금융 프로필의 현재 버전이 3이고, 월소득을 350만 원으로 변경할 것을 사용자가 명시한 경우.

```json
{
  "financial_profile_changes": [
    {
      "change_id": "change_0123456789abcdef",
      "field": "monthly_net_income_krw",
      "value": 3500000,
      "status": "needs_confirmation",
      "expected_version": 3
    }
  ]
}
```

`basic_profile_changes`도 해당 기본 프로필의 양의 정수 버전을 같은 이름으로 전달한다. `expected_version`은 실제 DB에 저장된 버전이므로 1 이상의 정수만 허용한다. bool, 문자열, 0, 음수, null, 임의의 기본값은 금지한다. 변경 후보가 없는 일반 상담 응답에서는 새 필드가 발생하지 않는다.

### API 담당자 연결 예시 (참고만, 이 ZIP에서 승인 서비스/라우터는 수정하지 않음)

```python
# 서버 내부의 인증된 상담 결과에서 candidate를 얻는다.
for candidate in result.get("financial_profile_changes") or []:
    approval = approval_service.register_supervisor_change(
        candidate=candidate,
        expected_version=candidate["expected_version"],
    )
    # approval의 change_id는 DB 승인 요청 UUID다.
    # Supervisor의 change_id와 별도로 관리한다.
```

프런트에서 임의 버전 또는 candidate를 제출해 서버 결과를 덮어쓰게 하지 않는다. 기존 `register_supervisor_change()`는 월 세후 소득과 연 세전 소득만 지원한다. 기본 프로필 목표 변경 등은 담당자가 기존 별도 승인 API와 연결해야 한다. 동일 버전의 여러 필드를 각각 승인하면 첫 승인 후 버전이 상승할 수 있으므로, 두 번째 승인에는 기존 충돌 정책을 적용한다. 자동으로 버전을 재지정하거나 재등록하지 않는다.

## 4. 오류 및 효율

| 코드 | 동작 |
|---|---|
| `profile_change_snapshot_unavailable` | 인증 versioned port 미연결. 변경 후보 발행 금지. |
| `profile_change_snapshot_failed` | DB/서비스 읽기 예외. 원문 오류/인증정보 미노출. |
| `profile_change_snapshot_invalid` | 반환 형태/버전/투영 값이 올바르지 않음. |
| `profile_change_version_unavailable` | 등록된 해당 프로필 또는 후보의 기준 필드/버전이 없음. 임의 버전 사용 금지. |
| `profile_change_snapshot_conflict` | 이미 확인한 실제 값과 기준 값이 충돌. |
| `profile_change_version_conflict` | 이미 확인한 버전 또는 동일 도메인 후보 간 버전 충돌. 새 요청에서 프로필 재확인. |
| `profile_result_invalid` | Profile Agent가 기준 버전/저장 권한 등의 반환 계약을 위반. |

동일한 명시적 변경 명령을 같은 턴에 반복 호출하면 첫 결과와 기준을 재사용한다. 두 영역의 필요한 값을 최대 영역별 1 SELECT로 조회하고, 후보마다 버전을 추가 조회하지 않는다. 서로 다른 명령의 후보 기준이 바뀌면 기존 Finalize의 제한적 복구 규칙으로 거절한다. 이미 발행된 후보 생성 후 DB에서 버전이 바뀌는 경우 기존 등록/승인 서비스가 충돌을 검출한다. 추가 LLM 호출을 강제하지 않는다.

## 5. 변경 파일 및 다른 모듈 영향

| 파일 | v32 변경 |
|---|---|
| `agent/profile/profile_db_service.py` | 읽기 전용 versioned projection 추가; 일반 get_profile_fields 반환 유지 |
| `agent/profile/profile_integration.py`, `supervisor/tools/integration.py` | 인증된 versioned port 주입 |
| `supervisor/tools/ports.py` | 선택적 서버 전용 port 추가; raw ProfileResult 계약 유지 |
| `supervisor/tools/profile_change_version.py` | 기준 조회, 검증, 고정, 중복 재사용 |
| `supervisor/nodes/tools.py`, `finalize.py` | 기준 보존 및 최종 후보 버전 검사 |
| `supervisor/state.py`, `nodes/reason.py`, `supervisor_main.py` | 내부 관찰 메타데이터 및 연결 상태 안내; 기존 값 trace/LLM 유입 제한 |
| `supervisor/llm/prompts.py` | 모델이 버전을 생성하지 않도록 지시 |
| 테스트 | v31/v32 신규 회귀, 기존 Profile Agent 계약 테스트 수정. 기존 Supervisor 레거시 테스트는 보존. |

Product/Policy/Fund/Evidence/Reflection/Final Advice, 공용 MainState 및 AgentInput/AgentOutput, DB 승인 서비스에 필수 변경 없음(현재 코드상 계약 검사 기준). v31의 Product SearchSpec 분리와 `SEARCH_SPEC_WRONG_DOMAIN` 검증은 그대로 포함된다. 기존 Chat API의 요청별 State 초기화와 상담 재개 문제는 API 담당자 범위이며 미수정이다. 기존 평가기의 로컬 Profile 준비 포트는 DB 승인용 versioned port가 없으므로 실제 저장 후보를 발행하지 않는다. 모의 승인 테스트에는 명시적으로 버전 있는 fixture를 주입해야 한다.

## 6. 검증

```powershell
Push-Location backend
& .\.venv\Scripts\python.exe -m pytest -q tests/test_supervisor_v32_version.py tests/test_supervisor_v31_stability.py tests/test_profile_agent.py
Pop-Location
```

레거시 `test_contracts.py`의 `test_real_profile_explicit_change_only_produces_approval` 테스트는 `get_profile_change_snapshot`에 실제 저장 후보 생성 시점의 버전을 포함하는 fixture를 연결하고 `expected_version`을 검증하도록 별도 갱신해야 한다. 신규 `test_supervisor_v32_version.py`에는 이 동작을 검증하는 회귀 테스트가 포함되어 있다.

실제 Chat API E2E 확인: 적금 추천 → Product 검색 정상; 명시적 소득 변경 → expected_version 있는 후보 반환; 팀 DB 승인 요청 등록 시 동일 버전 수락 및 변경된 버전 거절; 실제 승인 후 버전 증가 및 재조회. 신규 버전 테스트는 전체 저장소에 적용한 후 실행한다. 실 DB/API 미실행 상태에서 운영 통과를 선언하지 않는다.
