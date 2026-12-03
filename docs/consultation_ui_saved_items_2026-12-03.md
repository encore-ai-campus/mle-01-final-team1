# FinPath 상담 결과 UI · 관심 상품 · 재무계획 패치

## 적용 기준

- 저장소: `encore-ai-campus/mle-01-final-team1`
- 기준 브랜치: `main`
- 기준 커밋: `22441a837673faa60d67706b9df3f3cf68408bdd`
- 기준 트리: `eeaedbffebcb27a884c005aa6909b96d35adb746`
- 기준 main에 이미 적용된 Phase 1/2/3, `dashboard.v1` presentation v2, PR #57(랭그래프 수정 안정화 패치, 2026-12-03 17:20 KST)을 유지한다.
- 이전 오버레이 기준 커밋 `e99407bf45820b07b60b14733cce1797b981d4e3`에서 main이 2커밋 앞서므로 기존 ZIP을 새 버전으로 대체한다. 이번 ZIP은 새 main에 바로 덮어쓰는 완전한 오버레이이며, 이전 ZIP을 먼저 적용할 필요가 없다.
- main의 `frontend/src/api/chat.ts`, `backend/api/consultation_followup_final.py`, `backend/agent/tests/dev_evaluation/api_boundary_final.py`, 검색·스코프·계약 등록 안정화 파일은 ZIP에 포함하지 않는다. 현재 main에 있는 상태를 사용한다.

### PR #57 병합 시 보존한 기능

| 최신 main 기능 | 오버레이 대응 |
| --- | --- |
| 부분 완료 후 선택적인 추가 질문 | `prepare_turn`, `commit_turn`, `partial_followup` 및 `pending_input` 전달 유지. 채팅창은 부분 완료 카드와 추가 정보 입력 창을 동시에 표시한다. 일반 새 질문은 이전의 선택적 질문에 강제 연결하지 않는다. |
| API 경계의 개발 평가 | `evaluation_sink`, `finish_turn` 및 `approval_event` 보존. 기존 로그·CSV 저장 흐름 유지. 저장 액션 생성 실패 시에도 검증된 답변과 개발 평가 호출을 유지한다. |
| 실제 계약 등록 안정화 | 최신 계약 진술 검증 및 등록 제안을 그대로 사용. 승인·취소는 Chat의 공통 승인 함수에 연결하고, 현재 세션의 선택 제안만 표시한다. |
| 요구한 사실의 검증 범위 | `objective_coverage`의 `REQUESTED_FACT_INCOMPLETE`, `SEARCH_MODE_MISMATCH` 등은 상세 화면에 한국어로 표시한다. |
| 독립 검증 계산 및 동일 기준 비교 | `verified_comparison_view`의 계산/지표/후보/시나리오 참조를 확인하여 표시한다. 카드의 `dashboard_calculation_ids`가 제공된 경우 그 링크를 표시·계획 저장에도 적용한다. 임의 순위 또는 합계는 생성하지 않는다. |
| 동일 세션 확인 | 기존 상담 중단·초기화 시 이전 세션의 변경 요청을 새 세션으로 잘못 보내지 않는다. |

신규 관심/계획 저장·삭제 이벤트의 별도 개발 평가 CSV 기록은 추가하지 않았다. 기존 main의 상담 및 계약/프로필 승인 이벤트 체계는 변경하지 않는다.
- 이 ZIP은 프로젝트 루트에서 `backend`, `frontend`, `docs` 폴더를 그대로 병합하는 오버레이이다. Git 브랜치 생성/커밋/푸시, 패치 적용 스크립트 실행은 필요하지 않다.
- 기존 로컬 수정이 없는 기준 버전에서 덮어쓰기한다. 이후 main 변경 시 아래의 연결 지점만 병합한다.

## 변경 파일

### 기존 파일 교체 (4개)

| 파일 | 기준 Git blob SHA | 변경 |
| --- | --- | --- |
| `backend/api/chat.py` | `26c019208398b65a48eaa9d97adf7050b4baa33a` | 검증 응답 commit_turn 이후 저장 액션 발행, 하위 router 추가. 최신 부분 완료 후속 질문, 개발 평가 및 승인 감사 이벤트 그대로 유지 |
| `backend/agent/node_agents/final_advice_agent/llm/prompts.py` | `ba55c99d0b5b60e262c964f216f3094b85cf8d55` | 핵심 결론 및 중복 설명 억제 규칙 추가. 기존 스키마/토큰 검증 규칙 유지 |
| `frontend/src/pages/Chat.tsx` | `7bccb1bf6b45536166f909b4574de6172ce09ab7` | 기존 후보/계산/비교 렌더러를 독립 컴포넌트로 교체. 최신 선택적 추가 질문, 동일 세션 검사, 중단, 오류, 통합 프로필·계약 승인, 개발자 정보 유지. 실제 가입 등록 상담 초안, 저장 목록 연결 |
| `frontend/src/pages/Home.tsx` | `810c2c90ab31ffc94fdfaad4cc8d6923303b131a` | 기존 메인 화면에 저장 목록 컴포넌트만 추가 |

### 신규 파일

- `backend/api/consultation_saved.py`: 검증 응답 참조 및 owner-scoped 저장, 조회, 삭제 API
- `backend/tests/test_consultation_saved.py`: 독립 검증 및 API 단위 테스트
- `frontend/src/api/savedConsultations.ts`: 인증된 기억 관리 API
- `frontend/src/components/consultationView.ts`: 정확한 수치 포맷, 독립 계산 그룹, 핵심 지표 선택
- `frontend/src/components/ConsultationResult.tsx`: 응답 요약, 후보 비교 카드, 시계열, 실제 계약 승인 UI
- `frontend/src/components/SavedConsultations.tsx`: 메인 화면 및 채팅 프로필 영역의 저장 목록
- `frontend/src/components/consultation-result.css`: 현재 FinPath 디자인 토큰을 사용하는 범위 한정 스타일
- `frontend/tests/consultation-view.test.cjs`: 순수 표현 함수 회귀 테스트
- 이 문서

## 1. 화면과 답변

- `response.summary`를 우선 표시하고, `sections`는 간략한 경우 열어 두고 긴 경우 접어서 표시한다. 일반 질문 및 구버전 응답에는 원래 `response.answer`를 그대로 사용한다.
- 후보는 같은 시나리오/에이전트 안에서 1~3열로 나열한다. 넓은 채팅 영역에서는 3개가 좌·중·우, 4개는 2×2, 좁은 화면에서는 2열/1열이다.
- 예·적금은 세후 만기금/세후 이자 우선, 대출은 첫 달 상환액/총 상환액, 자산 예측은 예상 총자산/순자산, 정책은 조건부 지원금/현금 지원금을 우선 표시한다. 검증 값이 없으면 미확인 또는 다른 실제 반환 지표만 표시한다.
- 동일 후보라도 계산 ID, 시나리오 및 금리 옵션이 달라지면 계산 그룹을 유지한다. 서로 다른 기준의 숫자를 합산하거나 승자를 새로 산정하지 않는다.
- 화면에는 공시 기본금리/최고금리, 가정·추정·예정 상태, 가입 조건, 기준일, 부분 완료 및 위험 안내를 표시한다. 원본 `condition_assessment`와 `objective_coverage` 사용. 상세 설명, 입력, 수치, 주의사항, 시나리오 비교표는 접어서 볼 수 있다.
- 차트는 `dashboard.series`의 같은 계산에 속하는 실제 원본 시계열에서 유효한 월별 수치를 사용한다. 없는 값/데이터를 생성하지 않는다.
- `dashboard.asset_snapshots` 및 `dashboard.goals`의 유일한 검증 결과를 사용하여 누락된 핵심 수치만 보강한다. 여러 목표나 시나리오의 값은 합산하지 않는다.
- `Final Advice` 기존 LLM 출력 스키마와 Output Guard, 검증 토큰은 변경하지 않는다. 간결성을 위해 참조를 빼거나 새로운 수치를 쓰지 않도록 추가한다. 공개금리 템플릿 등 LLM 비호출 경로도 기존 그대로 유지한다.

## 2. 관심/계획/실제 계약의 분리

| 상태 | 저장 위치 | 의미 |
| --- | --- | --- |
| `interested` | 기존 `memories` (`user_preference`) | 관심 상품/정책. 보유 상품 아님 |
| `planned` | 기존 `memories` (`user_decision`) | 특정 후보의 독립 검증 계산, 이전 상담 가정. 실제 잔액/확정 가입 아님 |
| 실제 가입/수혜 | 기존 최신 Phase 3 Profile Approval Service | 명시적인 현재 계약 진술과 기존 사용자 확인·승인 후 실제 프로필 변경 |

- 상품 상세 클릭은 조회만 한다. 관심 등록 버튼은 사용자의 명시적인 저장 동작이다.
- 계획 저장은 저장 가능한 개별 계산을 선택하고, 조건과 금액을 확인한 후 버튼을 누른 경우에만 한다. 단일 후보의 검증된 예금·적금·대출·정책 지원 계산만 대상이다. 검증되지 않았거나 여러 후보에 걸친 계산/실행 불가 계획은 직접 저장할 수 없다.
- 실제 계약 등록 버튼은 자연어 초안을 입력창에 넣을 뿐이며 전송하거나 가입 사실을 단정하지 않는다. 사용자가 실제 계약 상태와 조건을 직접 작성하여 전송한다. Phase 3의 기존 등록 제안이 돌아오면 승인/취소 UI에서 확인한다. 기존 Phase 3의 보수적 추출 및 중복·버전 검증 범위를 넘는 계약은 프로필 화면을 이용한다.
- 관심/계획은 실제 `financial_profile.holdings`, `liabilities`, `policy_benefits`, `total_assets_krw`, `available_assets_krw`를 수정하지 않는다. 복수 계획을 합쳐 실제 자산으로 표시하지 않는다.
- 메인 화면 및 채팅 하단의 프로필 영역에서 저장 목록과 계획 핵심 지표, 계산 조건, 삭제/다시 상담을 제공한다. 다시 상담은 상품명과 이전 계획 가정을 전달하고 현재 프로필 및 최신 조건으로 재검토한다. 자동 실행계획/실제 자산 총합은 변경하지 않는다.
- 기존 Memory 검색에서 저장한 관심/계획을 사용자 선호/결정으로 조회할 수 있도록 명확히 상태가 표시된 content를 사용한다. 검색 결과 자체는 현재 계약이나 신규 계산의 근거가 아니다.

## 3. API 및 수명

기존 `/api/chat` 정상 검증 응답에 다음 선택 필드만 추가된다.

```json
{
  "saved_item_actions": [
    {
      "save_ref": "save_<server_generated_hash>",
      "candidate_key": "source_task_id/source_run_id/candidate_id",
      "plan_options": [{"calculation_id": "...", "label": "예금 계획"}]
    }
  ]
}
```

`POST /api/chat/saved-items`:

```json
{
  "consultation_id": "consultation_<id>",
  "save_ref": "save_<server_generated_hash>",
  "kind": "planned",
  "calculation_id": "..."
}
```

`interested` 요청은 `calculation_id`를 보내지 않는다. 프론트가 상품 정보, 금리, 금액, 사용자 ID를 직접 제출하는 것은 허용하지 않는다. 서버의 검증된 결과에서만 스냅샷을 구성한다.

- GET `/api/chat/saved-items`: 인증 사용자 목록 (최대 100건)
- POST `/api/chat/saved-items/remove`: `{ "id": "<UUID>" }`
- 기존 POST `/api/chat/approval`: Phase 3 제안의 `change_id` 및 `expected_version` 흐름 유지
- 세션의 소유자 검증 및 checkout lock을 사용한다. 선택 가능한 저장 액션은 세션당 최대 48개, 30분 제한이다. 세션/서버 재시작 후 아직 저장하지 않은 카드 참조는 사용할 수 없으나 이미 DB에 저장한 항목은 지속한다. 오래된 카드의 저장은 새 상담으로 재검토한다.
- 기존 `memories` 행의 `metadata.origin=finpath_consultation_saved_v1` 표식으로 일반 Memory 항목과 구분한다. 사용자별 scope, 서버 참조 검증, 같은 항목의 stable source_ref, PostgreSQL transaction advisory lock으로 중복 저장을 제어한다. 삭제는 해당 사용자 및 표식이 있는 기억으로 제한한다.
- 기존 DB에 `memories(memory_id, user_id, memory_type, content, source_ref, target_ref, metadata, created_at)`가 존재하며 기존 `PostgresMemoryService`가 정상 연결된다는 전제이다. 신규 DB 테이블, DDL, 환경변수, 패키지는 추가하지 않는다. 해당 테이블이 없거나 권한이 없으면 저장 기능만 오류를 표시하고 상담 답변은 유지한다.
- 상담 결과 구성/관심 등록/계획 저장/삭제에는 추가 LLM 호출이 없다. 실제 가입 등록을 자연어로 새로 상담하는 경우에는 기존 Supervisor 처리 비용이 발생한다.

## 4. 적용 후 테스트 (Windows PowerShell)

프로젝트 루트에 ZIP 내용을 병합하고 기존 프론트/백엔드 프로세스를 재시작한다.

```powershell
# backend
cd backend
uv run pytest tests/test_consultation_saved.py tests/test_final_stabilization.py tests/test_presentation_phase3.py tests/test_contract_registration_phase3.py tests/test_dashboard_data_contract.py
# frontend (별도 터미널, 프로젝트 루트 기준)
cd frontend
node --test tests/consultation-view.test.cjs
npm run build
```

실제 웹 확인 시 아래 항목을 검증한다.

1. 예금 3개 추천: 같은 시나리오의 3개 후보를 나란히 표시하는지, 만기금/이자가 API 검증 값과 정확히 일치하는지.
2. 서로 다른 옵션·조건의 후보: 하나의 카드 안에서 독립 계산이 구분되고 임의 순위/합계가 없는지.
3. 자산 목표 또는 대출 상담: 원본 검증 데이터로 큰 핵심 수치와 가능한 시계열을 표시하는지.
4. 단순 질문과 추가 질문: 기존 처리, 자연어 추가 답변, 실패/재시도와 개발자 실행 정보 유지 여부.
5. 관심 등록/계획 저장: 인증 DB 저장 성공, 메인 화면·새 로그인 후 유지, 중복 클릭 방지, 삭제 및 다시 상담 동작.
6. 실제 가입 등록: 초안만 생성, 명시적 사용자 진술 이후 Phase 3 승인 후보 표시, 승인/거절 및 버전 충돌 정상 처리. 단순 계획 저장으로 실제 자산이 바뀌지 않아야 함.
7. 다른 사용자/만료 세션/변조된 계산 ID: 저장 거절. DB 장애시 기존 상담 결과 유지.

## 5. 제작 시 검증 및 한계

- `main`의 기준 파일과 관련 API/Phase 3/대시보드 코드를 GitHub에서 읽고 기준 커밋을 고정했다.
- 백엔드 격리 테스트 11개 PASS (기존 7개 + 카드 계산 링크 검증 1개 + 최신 API 응답/부분 완료/선택 액션 실패/승인 감사 연동 3개; 외부 그래프/DB는 대역 사용, 실 DB 미접속).
- 프론트 순수 표현 함수 테스트 8개 PASS (기존 5개 + 계산 링크/동일 기준 비교/검증 범위 표시 3개). TypeScript 순수 모듈 strict 검사 통과; 변경 TS/TSX 문법 및 임시 외부 모듈 타입 대역 기반 검사 통과.
- 최신 `chat.py`에서 오버레이 전용 삽입부만 제거한 결과 GitHub main의 실제 blob SHA `26c019208398b65a48eaa9d97adf7050b4baa33a`와 일치했다. `Home.tsx`와 `prompts.py`는 이전 기준 이후 변경되지 않았다. `Chat.tsx`는 최신 main의 변경 패치를 확인한 뒤 독립 결과 컴포넌트와 통합했다.
- 전체 저장소 clone과 npm 패키지 설치, 실제 PostgreSQL/Neo4j/OpenAI 호출, 실제 브라우저 시각 검증은 환경의 네트워크/의존성 제한 때문에 수행하지 않았다. 실환경의 전체 `npm run build`, 기존 회귀 테스트(`test_final_stabilization.py` 포함) 및 DB 통합 테스트가 필요하다. 전체 저장소를 직접 clone할 수 없어 해당 기존 통합 테스트는 여기서 실행하지 않았다.
- 이번 범위는 특정 후보의 관심/개별 예정 계획/실제 계약의 기존 승인 연결이다. 여러 후보·여러 시나리오의 통합 재무계획 확정/스냅샷을 자동 합산하거나 기존 금융 프로필의 실제 자산 이동·계좌 잔액 갱신 로직을 추가하는 것은 포함하지 않는다.
- Profile.tsx 자체를 변경하지 않아 팀의 Profile Agent/화면 작업을 덮어쓰지 않는다. 관심/계획은 사용자별 기억 저장소로 관리하며 메인 및 채팅 프로필 영역에서 관리한다.

## 6. 이후 main 업데이트 시 최소 수정 지점

신규 파일의 핵심 로직을 유지하고 아래 네 파일만 새 main과 비교·병합한다.

1. `backend/api/chat.py`: `saved_router, publish_actions` import, 검증 응답 `commit_turn` 이후, `finish_turn` 이전 선택 액션 발행 try/except, 마지막 `router.include_router(saved_router)`.
2. `prompts.py`: `[사용자 화면에 맞춘 답변 규칙]` 블록만 유지. 기존 새 검증 규칙을 되돌리지 않는다.
3. `frontend/src/pages/Chat.tsx`: `ConsultationResult`, `SavedConsultations`, `consultationView` import 및 호출. 새 main의 추가 질문/승인/실행 정보 변경 사항 및 현재 세션 식별 유지. 기존 카드 중복 렌더링을 피한다.
4. `frontend/src/pages/Home.tsx`: `SavedConsultations` import와 렌더 1개.

새 main에 이미 수정된 동일 파일을 무조건 통째로 덮어쓰지 않는다. `git diff`로 충돌 지점을 확인하고 신규 연결부만 보존하는 것이 목적이다. 기존 검색기, Fund, Evidence, Reflection, Supervisor 검증, Phase 3 Profile/Memory 계약 로직은 이번 패치가 교체하지 않는다.
