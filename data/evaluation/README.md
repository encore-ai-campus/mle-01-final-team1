# 평가 데이터

이 폴더에는 평가 시나리오, 골든셋 후보, 검수표와 과거 평가 기록만 둔다. 평가 근거로 사용하는 생성 청크는 [`../chunks/`](../chunks/), Neo4j 연결 시험 데이터는 [`../samples/`](../samples/)에 있다. 청크 ID 점검 보고서도 `../chunks/`에 있다.

**신규 Q1~Q9 API E2E 평가는 [`e2e_golden_cases_v2.csv`](e2e_golden_cases_v2.csv)만 사용한다.**

사용 종료된 v1 CSV, 과거 실행 결과, 과거 평가기 Q1~Q9 질문·정답은 [`archive/e2e_v1/`](archive/e2e_v1/)에 모았다. 새 baseline이나 v2 개선 전후 비교에 사용하지 않는다. 독립 실행기의 기본값은 v2다. v1을 명시하면 실행기가 중단하며, 과거 결과 재현에만 `--allow-retired-v1`을 함께 지정할 수 있다.

기존 `backend/agent_test/e2e/legacy_api_golden_set/`에서 v1의 `E2E-Q1`~`E2E-Q9`를 보관 폴더로 분리했다. 이 경로의 일괄 평가는 사용하지 않는다. `backend/agent_test/e2e/golden_set/`의 Graph E2E 16건은 별도의 구조 검증이며 Q1~Q9 API 시나리오의 v2 점수가 아니다.

RAGAS 평가 데이터셋(상품·정책 30건)은 [`ragas/`](ragas/)에 있다. 출처, 한계, 지표 집계 방식은 그 폴더의 README를 따른다.

v2의 변경 내역, 실행 명령, 사람 검수 방식은 [`docs/evaluation/e2e_golden_v2.md`](../../docs/evaluation/e2e_golden_v2.md)를 따른다.
