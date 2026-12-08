# Supervisor 중심 상담 입력 확인·프로필 저장 동의 설계

## 의도

금융상담 챗봇의 새 상담에서 사용자가 입력한 조건을 먼저 확인하고, 실제 프로필에 반영 가능한 값과 이번 상담에만 사용할 값을 분리한다. 사용자의 명시적 확인·저장 동의 뒤에도 실제 DB 변경은 기존 `ProfileApprovalService`와 `/api/chat/approval`의 버전 검증을 통과한 경우에만 수행한다. 확인 후 Supervisor가 기존 Product/Policy/Fund 상담 흐름을 재개하도록 한다.

## 목표

- 기존 API 우회 추출을 API 라우터 밖의 intake coordinator로 이동한다.
- coordinator가 기존 Supervisor의 `profile_agent` Tool과 `ask_user` 계약을 실제로 호출한다.
- 나이로 `birth_date`를 추정하지 않는다.
- 월 저축 예정액·현재 저축액·기간·근속 등 상담용 값은 보유 자산이나 프로필 값으로 저장하지 않는다.
- DB 필드 존재 여부와 현재 채팅 승인 API의 저장 지원 여부를 응답에 표시한다.
- 확인 이후 기존 상담 workflow가 재개되고, 기존 프로필 승인·추가 질문·검색 회귀를 보존한다.

## 비목표와 금지사항

- Agent/Supervisor 핵심 계약을 재설계하거나 기존 Profile Agent 구현을 수정하지 않는다.
- `ProfileApprovalService`를 우회한 직접 DB 쓰기를 추가하지 않는다.
- 사용자가 제공한 값을 클라이언트에서 다시 받아 저장하지 않는다. 확인 시 서버 세션에 보관한 원문과 분류 결과만 사용한다.
- intake 확인 저장이 지원하는 기본 프로필 필드는 명시적 allowlist로 제한한다.

## 현재 구조와 제약

- Supervisor는 `profile_agent`, `retrieve_memory`, `prepare_scenarios` Tool과 `ask_user`를 이미 제공한다.
- Profile 변경 후보는 `finalize.py`가 만들고, 실제 변경은 `backend/api/chat.py`의 `/approval`이 `ProfileApprovalService`에 위임한다.
- intake 확인 저장이 지원하는 현재 프로필 필드는 `monthly_net_income_krw`, `annual_gross_income_krw`, `employment_status`, `region_sido`, `region_sigungu`, `household_size`이다.
- `goals`와 목표·저축 계획 값은 이 단계의 저장 대상이 아니다.
- `age`, `tenure_months`, `monthly_contribution_krw`, `term_months`, `initial_savings_krw`, `savings_purpose`, 목표 금액·기간은 상담용 분류로 남긴다.

## 선택한 접근

API 소유 영역에 얇은 `consultation_intake` coordinator를 추가한다. 첫 상담에서 coordinator는 서버가 보관한 사용자 원문을 사용해 Supervisor를 생성하고, 결정 엔진은 다음의 제한된 intake 흐름만 반환한다.

1. `call_tool(profile_agent)`를 `is_temporary=true`, `change_requested=false`로 호출한다. 이 호출은 Profile Agent의 기존 추출·검증 계약을 사용하며 저장하지 않는다.
2. 서버의 기존 명시적 입력 추출 결과와 Profile Agent의 검증된 결과를 결합해 `profile_candidates`와 `consultation_only`를 만든다.
3. Supervisor가 기존 `ask_user` 계약으로 확인·저장 동의 대기 상태를 반환한다.
4. API는 분류 결과를 세션에 보관하고 확인 카드를 반환한다.
5. 확인 버튼은 `confirmation_action=confirm`으로만 처리한다. 서버는 세션 원문과 세션에 보관한 분류 결과만 사용한다.
6. 확인 저장은 `ProfileApprovalService`의 인증·필드·버전 검증을 거쳐 일괄 반영하고, 성공 확인 뒤에만 기존 workflow를 재개한다.

이 방식은 Supervisor가 Tool 호출과 사용자 대기를 소유하면서도, Agent/Supervisor 핵심 wire contract와 검색 DAG를 최소 변경으로 보호한다.

## 응답 계약

기존 `response.input_confirmation.fields`와 `labels`는 유지한다. 다음 선택적 필드를 추가한다.

- `profile_candidates`: `{field, value, label, db_field, approval_supported, reason}` 목록
- `consultation_only`: `{field, value, label, db_field, reason}` 목록
- `save_consent_required`: 프로필 후보가 있을 때 true

`approval_supported`가 true인 후보만 확인 저장에 포함한다. `age`에는 `birth_date` 매핑을 만들지 않는다.

## 변경 단위

- `backend/api/consultation_intake.py`: Supervisor intake coordinator와 서버 소유 분류/동의 경계.
- `backend/api/input_confirmation.py`: 기존 추출기를 재사용하되 프로필 저장 지원 범위를 명시적으로 분류.
- `backend/api/chat.py`: 직접 추출 분기를 coordinator 호출로 교체하고 확인 시 서버 세션 원문으로 workflow 재개.
- `backend/api/consultation_sessions.py`: 확인 스냅샷을 세션에 보관하고 사용자 제공 확인 payload를 신뢰하지 않음.
- `frontend/src/api/chat.ts`, `frontend/src/pages/Chat.tsx`: 분류 결과 표시와 확인·저장 동의 문구를 기존 승인 카드와 연결.
- `backend/tests/test_consultation_intake.py` 및 관련 API 회귀 테스트: Supervisor Tool 호출, 분류 불변식, 세션 재개, 기존 승인 경로 보존.

## 검증 기준

- intake 테스트는 Profile Agent Tool 호출 뒤 `ask_user` 상태가 반환되는지 확인한다.
- 나이만 입력해도 `birth_date` 후보가 생성되지 않는다.
- 월 저축 예정액과 현재 저축액은 `approval_supported=false`이며 프로필 변경 후보에 들어가지 않는다.
- 명시적 확인 전에는 workflow·검색·프로필 승인 후보 생성이 실행되지 않는다.
- 확인 후에는 ProfileApprovalService의 일괄 저장 성공을 확인한 뒤 기존 workflow가 실행된다. 저장 실패 시 성공 응답이나 상담 재개를 표시하지 않는다.
- 기존 Supervisor 계약, Profile approval, clarification, workflow, frontend build 테스트를 모두 실행한다.
