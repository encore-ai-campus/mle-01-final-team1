# RAGAS 평가 결과 20261229T031441Z

- commit `e926e8d` · 검색 방식 `hybrid` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.514 (n=21) |
| answer_relevancy | 0.406 (n=24), 상한 0.506 |
| context_precision | 0.370 (n=18) |
| context_recall | 0.362 (n=18) |
| context_entity_recall | 0.280 (n=18), 상한 0.563 |
| answer_correctness | 0.273 (n=18) |
| search_hit_rate | 0.583 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.467 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.083 (n=24) |
| 지연 p50 / p95 (초) | 25.72 / 38.97 |
| 상담 1건 평균 토큰 (출력) | 26,573 (3,869) |
| 상담 1건 평균 비용 (USD) | 0.0042 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.514, 0.538, 0.489 | 0.489~0.538 |
| answer_relevancy | 0.403, 0.407, 0.406 | 0.403~0.407 |
| context_precision | 0.324, 0.407, 0.380 | 0.324~0.407 |
| context_recall | 0.360, 0.348, 0.378 | 0.348~0.378 |
| context_entity_recall | 0.271, 0.295, 0.274 | 0.271~0.295 |
| answer_correctness | 0.306, 0.254, 0.259 | 0.254~0.306 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.741 (n=6) |
| context_recall | 0.594 (n=6) |
| context_entity_recall | 0.365 (n=6), 상한 0.581 |
| answer_correctness | 0.456 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.517 (n=10) | 0.510 (n=11) |
| answer_relevancy | 0.400 (n=12), 상한 0.497 | 0.411 (n=12), 상한 0.515 |
| context_precision | 0.444 (n=9) | 0.296 (n=9) |
| context_recall | 0.390 (n=9) | 0.333 (n=9) |
| context_entity_recall | 0.310 (n=9), 상한 0.574 | 0.250 (n=9), 상한 0.551 |
| answer_correctness | 0.260 (n=9) | 0.286 (n=9) |
| search_hit_rate | 0.583 (n=12) | 0.583 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.515 (n=1) | 0.518 (n=7) | 0.517 (n=2) | 0.324 (n=3) | 0.580 (n=8) |
| answer_relevancy | 0.457 (n=2), 상한 0.669 | 0.421 (n=7), 상한 0.515 | 0.312 (n=3), 상한 0.339 | 0.625 (n=3), 상한 0.682 | 0.339 (n=9), 상한 0.459 |
| context_precision | 0.500 (n=2) | 0.500 (n=6) | 0.000 (n=1) | 0.722 (n=3) | 0.083 (n=6) |
| context_recall | 0.500 (n=2) | 0.419 (n=6) | 0.000 (n=1) | 1.000 (n=3) | 0.000 (n=6) |
| context_entity_recall | 0.278 (n=2), 상한 0.611 | 0.349 (n=6), 상한 0.533 | 0.141 (n=1), 상한 0.748 | 0.482 (n=3), 상한 0.535 | 0.134 (n=6), 상한 0.559 |
| answer_correctness | 0.241 (n=2) | 0.271 (n=6) | 0.236 (n=1) | 0.501 (n=3) | 0.179 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.714 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.444 (n=9) |

## 답변 없음 (점수 제외)

- RAGAS-005: waiting_for_user
- RAGAS-006: failed
- RAGAS-011: waiting_for_user
- RAGAS-026: waiting_for_user
- RAGAS-027: waiting_for_user
- RAGAS-028: failed

## 점수가 낮은 샘플 (최저 지표 기준 8건)

| 샘플 | 경로 | 최저 지표 |
|---|---|---|
| RAGAS-002 | product_structured | answer_relevancy 0.000 |
| RAGAS-001 | product_structured | context_precision 0.000 |
| RAGAS-003 | product_structured | context_recall 0.000 |
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
