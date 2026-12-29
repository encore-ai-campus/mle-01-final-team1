# RAGAS 평가 결과 20261229T031421Z

- commit `e926e8d` · 검색 방식 `vector` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.548 (n=20) |
| answer_relevancy | 0.363 (n=24), 상한 0.507 |
| context_precision | 0.185 (n=18) |
| context_recall | 0.210 (n=18) |
| context_entity_recall | 0.200 (n=18), 상한 0.531 |
| answer_correctness | 0.245 (n=18) |
| search_hit_rate | 0.417 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.333 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.083 (n=24) |
| 지연 p50 / p95 (초) | 25.62 / 41.98 |
| 상담 1건 평균 토큰 (출력) | 25,338 (3,742) |
| 상담 1건 평균 비용 (USD) | 0.0040 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.533, 0.548, 0.564 | 0.533~0.564 |
| answer_relevancy | 0.352, 0.376, 0.362 | 0.352~0.376 |
| context_precision | 0.194, 0.194, 0.167 | 0.167~0.194 |
| context_recall | 0.218, 0.204, 0.208 | 0.204~0.218 |
| context_entity_recall | 0.215, 0.193, 0.192 | 0.192~0.215 |
| answer_correctness | 0.260, 0.225, 0.250 | 0.225~0.260 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.389 (n=6) |
| context_recall | 0.291 (n=6) |
| context_entity_recall | 0.131 (n=6), 상한 0.590 |
| answer_correctness | 0.338 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.586 (n=10) | 0.510 (n=10) |
| answer_relevancy | 0.311 (n=12), 상한 0.491 | 0.415 (n=12), 상한 0.522 |
| context_precision | 0.167 (n=9) | 0.204 (n=9) |
| context_recall | 0.179 (n=9) | 0.241 (n=9) |
| context_entity_recall | 0.207 (n=9), 상한 0.520 | 0.193 (n=9), 상한 0.542 |
| answer_correctness | 0.216 (n=9) | 0.274 (n=9) |
| search_hit_rate | 0.333 (n=12) | 0.500 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.632 (n=2) | 0.575 (n=6) | 0.574 (n=2) | 0.379 (n=3) | 0.566 (n=7) |
| answer_relevancy | 0.309 (n=2), 상한 0.660 | 0.328 (n=7), 상한 0.503 | 0.276 (n=3), 상한 0.350 | 0.518 (n=3), 상한 0.704 | 0.381 (n=9), 상한 0.462 |
| context_precision | 0.500 (n=2) | 0.083 (n=6) | 0.000 (n=1) | 0.611 (n=3) | 0.000 (n=6) |
| context_recall | 0.500 (n=2) | 0.102 (n=6) | 0.000 (n=1) | 0.722 (n=3) | 0.000 (n=6) |
| context_entity_recall | 0.278 (n=2), 상한 0.500 | 0.199 (n=6), 상한 0.488 | 0.111 (n=1), 상한 0.748 | 0.457 (n=3), 상한 0.545 | 0.061 (n=6), 상한 0.540 |
| answer_correctness | 0.271 (n=2) | 0.207 (n=6) | 0.162 (n=1) | 0.549 (n=3) | 0.136 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.286 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.333 (n=9) |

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
| RAGAS-002 | product_structured | context_precision 0.000 |
| RAGAS-001 | product_structured | context_precision 0.000 |
| RAGAS-003 | product_structured | context_precision 0.000 |
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-009 | product_structured | answer_relevancy 0.000 |
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-013 | product_structured | context_precision 0.000 |
| RAGAS-015 | product_structured | context_precision 0.000 |
