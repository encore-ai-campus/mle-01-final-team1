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
