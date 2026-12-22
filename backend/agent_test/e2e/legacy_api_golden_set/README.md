# Legacy API E2E 자료

사용 종료된 v1의 `E2E-Q1`~`E2E-Q9` 질문·정답은 `data/evaluation/archive/e2e_v1/agent_test/`로 옮겼다. 기존 일괄 실행 경로는 v1로 실행하지 않고 명시적인 오류를 반환한다.

현재 Q1~Q9는 저장소 루트 `data/evaluation/e2e_golden_cases_v2.csv`를 `backend/scripts/run_e2e_golden.py`로 실행하고, 별도 사람 검수표를 `backend/scripts/grade_e2e_golden.py`로 집계한다. 이 폴더에는 별도의 scripted API 사례 6건만 남아 있다.
