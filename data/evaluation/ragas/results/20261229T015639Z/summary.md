# RAGAS 평가 결과 20261229T015639Z

- commit `7d1f051` · 검색 방식 `hybrid` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.528 (n=22) |
| answer_relevancy | 0.388 (n=24), 상한 0.512 |
| context_precision | 0.466 (n=18) |
| context_recall | 0.491 (n=18) |
| context_entity_recall | 0.351 (n=18), 상한 0.558 |
| answer_correctness | 0.277 (n=18) |
| search_hit_rate | 0.667 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.533 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.125 (n=24) |
| 지연 p50 / p95 (초) | 28.20 / 41.20 |
| 상담 1건 평균 토큰 (출력) | - (-) |
| 상담 1건 평균 비용 (USD) | - |

토큰 기록 샘플 0건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.529, 0.518, 0.536 | 0.518~0.536 |
| answer_relevancy | 0.382, 0.381, 0.401 | 0.381~0.401 |
| context_precision | 0.449, 0.528, 0.421 | 0.421~0.528 |
| context_recall | 0.500, 0.493, 0.479 | 0.479~0.500 |
| context_entity_recall | 0.389, 0.341, 0.323 | 0.323~0.389 |
| answer_correctness | 0.296, 0.279, 0.257 | 0.257~0.296 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.778 (n=6) |
| context_recall | 0.572 (n=6) |
| context_entity_recall | 0.381 (n=6), 상한 0.514 |
| answer_correctness | 0.364 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.493 (n=10) | 0.557 (n=12) |
| answer_relevancy | 0.406 (n=12), 상한 0.508 | 0.370 (n=12), 상한 0.515 |
| context_precision | 0.333 (n=9) | 0.599 (n=9) |
| context_recall | 0.330 (n=9) | 0.651 (n=9) |
| context_entity_recall | 0.292 (n=9), 상한 0.594 | 0.410 (n=9), 상한 0.522 |
| answer_correctness | 0.243 (n=9) | 0.311 (n=9) |
| search_hit_rate | 0.500 (n=12) | 0.833 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.549 (n=2) | 0.460 (n=6) | 0.537 (n=2) | 0.299 (n=3) | 0.643 (n=9) |
| answer_relevancy | 0.638 (n=2), 상한 0.669 | 0.392 (n=7), 상한 0.533 | 0.284 (n=3), 상한 0.344 | 0.420 (n=3), 상한 0.684 | 0.353 (n=9), 상한 0.459 |
| context_precision | 0.500 (n=2) | 0.333 (n=6) | 0.000 (n=1) | 0.611 (n=3) | 0.593 (n=6) |
| context_recall | 0.500 (n=2) | 0.329 (n=6) | 0.000 (n=1) | 0.750 (n=3) | 0.602 (n=6) |
| context_entity_recall | 0.393 (n=2), 상한 0.486 | 0.288 (n=6), 상한 0.606 | 0.116 (n=1), 상한 0.734 | 0.429 (n=3), 상한 0.465 | 0.401 (n=6), 상한 0.551 |
| answer_correctness | 0.296 (n=2) | 0.240 (n=6) | 0.160 (n=1) | 0.465 (n=3) | 0.234 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.571 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.778 (n=9) |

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
| RAGAS-008 | product_detail | answer_relevancy 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-017 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-022 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-023 | policy_semantic | answer_relevancy 0.000 |
