# RAGAS 평가 결과 20261229T010220Z

- commit `29671bf` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.547 (n=24) |
| answer_relevancy | 0.458 (n=24), 상한 0.504 |
| context_precision | 0.494 (n=18) |
| context_recall | 0.574 (n=18) |
| context_entity_recall | 0.337 (n=18), 상한 0.559 |
| answer_correctness | 0.334 (n=18) |
| search_hit_rate | 0.708 (n=24) |

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.531, 0.547, 0.562 | 0.531~0.562 |
| answer_relevancy | 0.460, 0.456, 0.457 | 0.456~0.460 |
| context_precision | 0.468, 0.495, 0.518 | 0.468~0.518 |
| context_recall | 0.568, 0.561, 0.592 | 0.561~0.592 |
| context_entity_recall | 0.332, 0.334, 0.344 | 0.332~0.344 |
| answer_correctness | 0.346, 0.327, 0.329 | 0.327~0.346 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.889 (n=6) |
| context_recall | 0.617 (n=6) |
| context_entity_recall | 0.336 (n=6), 상한 0.548 |
| answer_correctness | 0.387 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.532 (n=12) | 0.562 (n=12) |
| answer_relevancy | 0.450 (n=12), 상한 0.499 | 0.465 (n=12), 상한 0.509 |
| context_precision | 0.426 (n=9) | 0.562 (n=9) |
| context_recall | 0.420 (n=9) | 0.727 (n=9) |
| context_entity_recall | 0.297 (n=9), 상한 0.609 | 0.377 (n=9), 상한 0.508 |
| answer_correctness | 0.281 (n=9) | 0.387 (n=9) |
| search_hit_rate | 0.583 (n=12) | 0.833 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.488 (n=2) | 0.509 (n=7) | 0.616 (n=3) | 0.412 (n=3) | 0.612 (n=9) |
| answer_relevancy | 0.632 (n=2), 상한 0.668 | 0.429 (n=7), 상한 0.524 | 0.378 (n=3), 상한 0.327 | 0.669 (n=3), 상한 0.676 | 0.397 (n=9), 상한 0.453 |
| context_precision | 0.500 (n=2) | 0.472 (n=6) | 0.000 (n=1) | 0.500 (n=3) | 0.593 (n=6) |
| context_recall | 0.500 (n=2) | 0.463 (n=6) | 0.000 (n=1) | 0.978 (n=3) | 0.602 (n=6) |
| context_entity_recall | 0.250 (n=2), 상한 0.625 | 0.362 (n=6), 상한 0.576 | 0.000 (n=1), 상한 0.778 | 0.388 (n=3), 상한 0.454 | 0.371 (n=6), 상한 0.534 |
| answer_correctness | 0.307 (n=2) | 0.281 (n=6) | 0.226 (n=1) | 0.630 (n=3) | 0.265 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.714 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.778 (n=9) |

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
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-012 | product_detail | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-022 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-030 | policy_detail_eligibility | context_precision 0.000 |
| RAGAS-016 | policy_local_hybrid | context_entity_recall 0.079 |
