# RAGAS 평가 결과 20261229T022401Z

- commit `7d1f051` · 검색 방식 `hybrid` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.506 (n=22) |
| answer_relevancy | 0.409 (n=24), 상한 0.511 |
| context_precision | 0.546 (n=18) |
| context_recall | 0.503 (n=18) |
| context_entity_recall | 0.344 (n=18), 상한 0.575 |
| answer_correctness | 0.342 (n=18) |
| search_hit_rate | 0.708 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.567 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.125 (n=24) |
| 지연 p50 / p95 (초) | 25.10 / 42.71 |
| 상담 1건 평균 토큰 (출력) | - (-) |
| 상담 1건 평균 비용 (USD) | - |

토큰 기록 샘플 0건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.485, 0.533, 0.500 | 0.485~0.533 |
| answer_relevancy | 0.383, 0.430, 0.414 | 0.383~0.430 |
| context_precision | 0.583, 0.528, 0.528 | 0.528~0.583 |
| context_recall | 0.490, 0.519, 0.498 | 0.490~0.519 |
| context_entity_recall | 0.349, 0.344, 0.338 | 0.338~0.349 |
| answer_correctness | 0.339, 0.349, 0.339 | 0.339~0.349 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.796 (n=6) |
| context_recall | 0.602 (n=6) |
| context_entity_recall | 0.383 (n=6), 상한 0.553 |
| answer_correctness | 0.524 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.496 (n=10) | 0.514 (n=12) |
| answer_relevancy | 0.384 (n=12), 상한 0.502 | 0.434 (n=12), 상한 0.520 |
| context_precision | 0.667 (n=9) | 0.426 (n=9) |
| context_recall | 0.434 (n=9) | 0.572 (n=9) |
| context_entity_recall | 0.344 (n=9), 상한 0.584 | 0.344 (n=9), 상한 0.566 |
| answer_correctness | 0.316 (n=9) | 0.369 (n=9) |
| search_hit_rate | 0.667 (n=12) | 0.750 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.609 (n=1) | 0.479 (n=7) | 0.498 (n=2) | 0.323 (n=3) | 0.578 (n=9) |
| answer_relevancy | 0.324 (n=2), 상한 0.676 | 0.460 (n=7), 상한 0.527 | 0.246 (n=3), 상한 0.328 | 0.506 (n=3), 상한 0.701 | 0.410 (n=9), 상한 0.460 |
| context_precision | 0.500 (n=2) | 0.833 (n=6) | 0.000 (n=1) | 0.444 (n=3) | 0.417 (n=6) |
| context_recall | 0.500 (n=2) | 0.484 (n=6) | 0.000 (n=1) | 0.759 (n=3) | 0.478 (n=6) |
| context_entity_recall | 0.306 (n=2), 상한 0.542 | 0.414 (n=6), 상한 0.563 | 0.000 (n=1), 상한 0.793 | 0.382 (n=3), 상한 0.497 | 0.324 (n=6), 상한 0.601 |
| answer_correctness | 0.252 (n=2) | 0.364 (n=6) | 0.158 (n=1) | 0.465 (n=3) | 0.321 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.857 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.667 (n=9) |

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
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-012 | product_detail | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-023 | policy_semantic | answer_relevancy 0.000 |
| RAGAS-030 | policy_detail_eligibility | answer_relevancy 0.000 |
