# 상담 시스템 최종 안정화 Final-A~C

## 적용 기준
- 저장소: encore-ai-campus/mle-01-final-team1
- 기준 main: e99407bf45820b07b60b14733cce1797b981d4e3 (Phase 3 병합 PR #56)
- Phase 1~3 누적 소스 위에 적용하는 직접 덮어쓰기 패치입니다. 별도의 적용 스크립트는 없습니다.
- ZIP의 backend, frontend, docs를 프로젝트 루트에 복사합니다. 팀원이 동일 파일을 추가 수정했으면 먼저 diff를 확인합니다. 원격 브랜치·DB 스키마·환경변수 변경은 없습니다.

## Final-A: 입력 의미 및 재개
- `reported_contract_state.py`를 계약 식별과 등록 제안에서 공통 사용합니다. 숫자 내부 쉼표/소수점을 구분하고 부정, 과거 종료, 가정, 제3자 진술, 불명확한 상태의 자동 등록 제안을 막습니다. 애매한 자연어는 일반 Supervisor 경로에서 확인합니다.
- 현재 계약의 조건과 신규 계약/추가 저축 조건을 분리합니다. 기존 적금의 기간이 누락되어도 신규 후보에 기존 납입액·기간·금리·원금을 전달하지 않습니다. 명확한 신규 납입액만 바인딩하며 기존 인용문을 신규 Fund에 전달하지 않습니다. 후보 금리는 기존 선택 옵션 검증을 유지합니다.
- 자연어/폼 추가 답변에서 최초 목표 레지스트리와 출처를 보존합니다. 변경은 명시적으로 검증된 목표 범위의 답변으로 제한합니다. 불명확한 충돌은 자동 계산에 사용하지 않습니다. 새 상담에는 과거 레지스트리를 자동 재사용하지 않습니다.
- 계약 상태 판정은 보수적인 규칙입니다. 모든 한국어 표현이나 다수 계약에 대한 범용 의미 판정기는 아닙니다.

## Final-B: 부분 결과 및 목적 충족
- Phase 3 terminal_display_only 투영의 완료 상태, 실제 계산 근거 및 Evidence/Reflection 경계를 유지합니다. 누락된 사용자 입력은 partial_calculation 메타데이터로부터 별도로 확인합니다. 공개 후보의 금리/기간, 내부 검증 실패를 사용자에게 무조건 묻지 않습니다.
- 검증된 결과가 있으면 최종 답변·대시보드를 먼저 구성하고 렌더링 이후 task/scenario 범위의 추가 질문 ID를 발행합니다. 검수 가능한 결과가 없으면 기존 대기 경로를 사용합니다. 출력 검증 전 pending_input을 삽입하지 않습니다.
- API는 partial 응답에도 pending_input과 questions를 반환합니다. 추가 정보 입력창(자연어 또는 폼)으로 응답하면 기존 서버 세션을 재개합니다. 일반 채팅창의 새 질문은 선택적 부분 후속 질문을 강제하지 않습니다. 답변이 바뀌면 기존 계획의 재검증/재실행을 사용합니다. 이전 Fund 결과를 새 run으로 복사하지 않습니다. 다중 필수 질문은 기존 확인 절차를 유지합니다.
- 검색 검증과 최종 완료 판정에서 동일 `fact_matches_target`을 사용합니다. 도메인과 ID를 유지하고 이름·기관은 동일 정규화 기준으로 대조합니다. 혼합 검색에서 후보 지표가 누락된 사실 조회를 대신하지 않습니다. 요청 필드가 유일한 동일 엔티티에서 확인되고, 검수 통과한 F 참조로 살아 있어야 합니다.
- objective_coverage는 작업/분기/목표/요청 사실 참조의 구조적 충족을 강화한 것입니다. 모든 상담 의도의 의미적 완전성을 판정하는 범용 평가 모델은 아닙니다. 요청과 계산 수치가 일치하는지 실제 상담 평가가 여전히 필요합니다.

## Final-C: 채팅 UI 및 API 로그
- 기존 프런트 스타일과 Chat.tsx 카드/추가 질문/승인 API를 유지합니다. condition_assessment, objective_coverage, verified_comparison_view, dashboard_calculation_ids를 연결합니다. 계산별 금액/기간을 함께 표시하고 다른 조건의 계산을 합치거나 자동 순위를 매기지 않습니다.
- profile_registration_suggestions를 채팅 메시지의 선택적 등록 카드로 표시합니다. 해당 제안의 서버 ID와 approve/reject만 기존 /api/chat/approval에 전달합니다. 선택하지 않아도 일반 상담을 진행합니다. 기존 소득 변경 승인 규칙은 변경하지 않습니다. 승인 후 기존 profileMeApi로 프로필 영역을 갱신합니다.
- 신규 API 경계에서는 그래프 추적을 요청 종료까지 보관한 뒤 등록 제안 결과와 API 상태를 기존 XLSX/trace/summary 출력에 포함합니다. 중복 그래프 로그를 내보내지 않습니다. 나중에 도착한 승인 이벤트는 해당 제안의 기존 summary CSV에 원자적으로 추가합니다. 파일이 없거나 잠겼으면 다음 상담 로그에 제한된 이벤트 큐를 연결합니다. 승인 상태 로그에는 별도 개인 계약값, 사용자 ID, 토큰을 기록하지 않습니다. 기존 로그의 합성 데이터 사용/비식별화 한계는 그대로입니다.
- 기존 XLSX는 후속 승인 시 다시 쓰지 않습니다(수동 평가값 및 Excel 잠금 보호). 새 승인 이벤트는 CSV 또는 다음 로그에 기록됩니다. APP_ENV=development에서만 동작합니다. in-process 세션이 만료되거나 서버가 재시작되면 연결 정보는 보존되지 않습니다.

## 확인 결과 및 한계
- 기준 main 원본 blob 해시 대조: 기존 수정 파일 15/15 일치.
- 신규 최종 안정화 단위/경계 테스트: 24/24 통과. 실제 계약 판정/숫자/목표/후속 질문 추출/세션 어댑터/검색 및 커버리지/로그 검증입니다. 세션과 일부 검수 콜백은 fixture를 사용했습니다.
- 기존 Phase 1 33/33, Phase 2 46/46, Phase 3 46/46 통과. 합계 149/149. Phase 2는 Neo4jSearcher/예산 접근자 모의 경계, Phase 3는 SQLite 및 일부 Profile 검증 fixture 사용. 전체 그래프 실행 테스트를 의미하지 않습니다.
- 패치 Python 18개 문법 검사 및 TS/TSX 2개 TypeScript transpile 문법 검사 통과. 전체 frontend npm build/브라우저 E2E는 미실행(전체 저장소 및 node_modules 미확보).
- 실제 LangGraph 실행/LLM/Neo4j/PostgreSQL 동시 승인, Main Dashboard의 시각화, R01~R51 전체 회귀 명세 및 실제 응답시간은 Final-D 검증 범위입니다. 이 패치는 A~C의 확인된 문제에 대한 보수적 구현입니다. 운영 DB 데이터에 대한 테스트나 실제 DB 수정은 수행하지 않았습니다. Profile Agent 및 ProfileApprovalService 본체는 수정하지 않았습니다.

## 적용 후 명령 (PowerShell)
```powershell
# 프로젝트 루트에서 압축 해제한 backend, frontend, docs를 덮어쓴 다음
cd backend
python -m unittest discover -s tests -p "test_final_stabilization.py" -v
python -m unittest discover -s tests -p "test_consultation_*phase1.py" -v
python -m unittest discover -s tests -p "test_*phase2.py" -v
python -m unittest discover -s tests -p "test_*phase3.py" -v
cd ..
cd frontend
npm run build
cd ..
git diff --check
git status --short
git diff --stat
```
기존 `verify_final_integration_e99407b.py`의 P06은 top-level needed_fields만 검사하므로 부분 완료 표시용 계약에서는 그대로 FINDING을 출력할 수 있습니다. 새 test_final_stabilization.py의 partial_followup 테스트는 새 분리 경로를 확인합니다. 기존 투영의 completed/빈 needed_fields가 유지되는 것이 의도입니다.

## Final-D 운영 환경에서 우선 확인할 사례
합성 개발 사용자 사용. 실제 계정 또는 운영 DB에 대한 자동 쓰기 테스트를 하지 않습니다.
1. `푸른 적금에 가입했지만 현재 가입 중이 아닙니다.` → 활성 등록 제안 없음.
2. `푸른 적금에 가입해서 월 300,000원씩 납입하고 있습니다, 약정 금리 5.5%입니다.` → 기존 계약의 값과 원문 보존, 조회된 공시와 약정 금리 분리.
3. `기존 푸른 적금에 가입해서 월 30만원씩 납입하고 있습니다. 신규 적금은 월 20만원씩 넣고 싶어요.` → 신규 계산에 20만원, 기존 기간 미사용.
4. 복수 목표 질문 후 자연어/폼 추가 답변 → 목표 ID/금액/기간/출처 유지, 해당 목표만 수정.
5. 기존 적금 유지 + 신규 후보 또는 갈아타기 → 성공한 계산 표시, 누락된 계약값만 추가 입력, 동일 기준이 없는 전체 전략 순위 금지.
6. 정확명 공백 차이 및 동명 기관 중복 → 정상 일치와 모호함 구분, 혼합 조회에서 facts 누락 시 부분 결과.
7. 실제 계약 등록 제안 → 미승인/거절 후 일반 질문 가능, 승인 후 프로필 갱신, 재전송/만료/버전 충돌/타 사용자 접근 거절.
8. APP_ENV=development → 기존 Excel/CSV/trace 파일 수 증가 없이 API 결과, 등록 제안, 이후 승인 이벤트를 확인. 요청별 모델 호출수와 실행시간을 대조.
9. 원 계획의 T01~T08 및 R01~R51을 실제 Neo4j, 제한된 LLM, mock 실패 주입, API 및 UI로 전체 수행.

## 변경 파일
- `backend/agent/consultation_scope.py`
- `backend/agent/node_agents/search/engine.py`
- `backend/agent/node_agents/search/validation.py`
- `backend/agent/nodes/consultation_presentation_phase3.py`
- `backend/agent/partial_followup_final.py`
- `backend/agent/profile/contract_registration_phase3.py`
- `backend/agent/reported_contract_state.py`
- `backend/agent/retrieval_contract.py`
- `backend/agent/runtime.py`
- `backend/agent/supervisor/tools/contract_intake_phase2.py`
- `backend/agent/tests/dev_evaluation/api_boundary_final.py`
- `backend/agent/tests/dev_evaluation/collector.py`
- `backend/agent/tests/dev_evaluation/runtime.py`
- `backend/agent/tests/dev_evaluation/summary_sheet.py`
- `backend/agent/workflow.py`
- `backend/api/chat.py`
- `backend/api/consultation_followup_final.py`
- `backend/tests/test_final_stabilization.py`
- `frontend/src/api/chat.ts`
- `frontend/src/pages/Chat.tsx`
