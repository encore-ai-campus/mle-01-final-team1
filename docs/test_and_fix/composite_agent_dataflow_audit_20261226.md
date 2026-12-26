# 복합 상담 Agent 데이터 흐름 감사

기준 main: `f55d1306268ff8fda675c2950bc561cb420be4dc`. 작업 브랜치: `fix/composite-agent-dataflow-audit-20261226`.

## 정정 및 설계 기준

- 이전 커밋의 Fund 도구명 변경은 잘못된 전제에 의한 것으로 원복한다. `tools/consultation.py`의 `allocate_goal_schedule`은 실제 등록 도구이고, `tools/goals.py`의 `allocate_goal_budget`은 다른 고정 배분 의미를 가진다. 기존 초기자금/만기 후 추가 저축 의미 및 결과 스키마를 보존한다.
- 이전 CI는 6334 passed, 1 failed, 85 skipped (run 51818026673). 마지막 실패는 독립 roadmap 작업 ID 경로 제거로 발생했다.
- 기존 Supervisor → Profile → Graph → Search/Fund → Final Advice의 공개 계약, 근거 검증, 실행 예산 및 Agent 독립성은 유지한다.
- 단독 목표 및 복합 템플릿의 값 소유권, 작업 ID, candidate scope, 결과 참조를 각 경계에서 확인한다. 확인되지 않은 입력은 임의 확정하지 않는다.

## 점검 순서

1. Supervisor selection 및 Profile seed/clarification
2. Native recipe의 목표별 DAG 및 task-bound input projection
3. Search → candidate fanout → Fund 입력과 계산
4. Final Advice 근거 및 목표별 출력
5. 회귀 및 Graph 통합 테스트 (live DB/API 별도)


## 2026-12-26 — 후속 연결 점검

| 구간 | 확인한 계약 | 변경 |
|---|---|---|
| Supervisor → Profile | goal/예산/초기자금, 필드별 provenance와 소유 scope | 부분 확보된 목표를 보존하고 원래 turn의 검증값만 seed |
| Supervisor → Dispatcher | native recipe의 task ID, 검색/계산 dependency | 기존 allocate_goals를 재사용; 목표별 서버 소유 레코드 발행 |
| Dispatcher → Product/Policy | 요청 범위, 검색 필터, 금액, source quotes | 목표별 적금 기간 및 월납입액 투영; 독립 정책은 기존 template_inputs 사용 |
| Product → Fund | candidate_scope / source task, run, option ID, plan revision | 동일 목표에 배정된 최신 후보만 사용 |
| Fund | initial, fixed monthly, separate top-up, goal_ref | 기존 계산기에서 목표별 부족액/예상액을 산출; 별도 추가 저축은 원금만 포함 |
| Collector | 원본 실패 및 정상 결과 보존, 작업 수 상한 | 검색/계산 실패 목표의 원금 전용 fallback; 기존 작업 삭제하지 않음 |
| Final Advice | 원본 calculation_evidence 및 후보 참조, goal_ref | 목표가 다른 참조는 배제; 기존 roadmap 도구의 목표 기간 필드도 구분 |

### 검증 이력

- `898c149`: 기존 독립 roadmap 도구 복원, CI 성공.
- `2263f7a`: 부분 목표 seed 테스트 및 전체 Backend 6335 passed, 85 skipped, 644 subtests.
- `796565d`: 목표별 계획 발행 및 Graph 연결, CI 성공.
- `344a478`: strict production runtime을 사용한 실제 Graph/상품/Fund/Final Advice 오프라인 회귀 통과(Backend regression step).
- 최신 변경에서는 검색 무결과 분리 및 독립 정책 입력 분리 테스트를 추가한다. 최신 CI 결과를 별도로 확인할 것.

### 적용 범위와 한계

- 목표별 적금 상품 추천 및 독립 정책 조회를 우선 지원한다. 다른 계약·대출·목표별 개별 복합 조건을 임의로 동일 의미로 확장하지 않는다.
- 목표별 배분은 기존 알고리즘을 사용하며, 상품의 약정 이자와 별도 추가 저축 원금을 혼합하지 않는다.
- 실제 상품/정책 DB, 모델 API 및 계정 환경은 오프라인 테스트 대체물로 검증했다. 실서비스 E2E와 DB 연동 검증은 별개다.
- CI/CD 구성 파일이나 main 브랜치를 변경하지 않았다.
