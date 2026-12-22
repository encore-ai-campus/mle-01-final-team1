# 과거 E2E v1 자료 — 신규 평가 사용 금지

이 폴더는 사용 종료된 Q1~Q9 `e2e_golden_cases.csv`, 당시 실행 결과 `results/baseline_v0/`·`results/baseline_v1/`, 과거 평가기 질문·정답 `agent_test/`를 보존한다. v1은 상품·계산 정답이 v2와 달라 새 평가의 기준이나 v2와의 성능 비교에 사용하지 않는다. `agent_test/`의 질문·정답은 원본 상태를 보존한 과거 자료다.

신규 Q1~Q9 API E2E는 [`../../e2e_golden_cases_v2.csv`](../../e2e_golden_cases_v2.csv)를 사용한다. 과거 입력을 재현할 때만 독립 실행기에 `--golden ../data/evaluation/archive/e2e_v1/e2e_golden_cases.csv --allow-retired-v1`을 명시한다. 과거 실행 결과 파일은 원본 그대로 보존한다.
