# RAGAS 평가 결과 20261229T022404Z

- commit `7d1f051` · 검색 방식 `hybrid` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.538 (n=24) |
| answer_relevancy | 0.428 (n=24), 상한 0.501 |
| context_precision | 0.481 (n=18) |
| context_recall | 0.530 (n=18) |
| context_entity_recall | 0.366 (n=18), 상한 0.555 |
| answer_correctness | 0.321 (n=18) |
| search_hit_rate | 0.750 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.600 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.125 (n=24) |
| 지연 p50 / p95 (초) | 26.55 / 37.23 |
| 상담 1건 평균 토큰 (출력) | - (-) |
| 상담 1건 평균 비용 (USD) | - |

토큰 기록 샘플 0건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.552, 0.551, 0.510 | 0.510~0.552 |
| answer_relevancy | 0.432, 0.443, 0.407 | 0.407~0.443 |
| context_precision | 0.463, 0.440, 0.542 | 0.440~0.542 |
| context_recall | 0.560, 0.523, 0.506 | 0.506~0.560 |
| context_entity_recall | 0.402, 0.323, 0.372 | 0.323~0.402 |
| answer_correctness | 0.327, 0.318, 0.319 | 0.318~0.327 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.926 (n=6) |
| context_recall | 0.517 (n=6) |
| context_entity_recall | 0.362 (n=6), 상한 0.550 |
| answer_correctness | 0.515 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.576 (n=12) | 0.499 (n=12) |
| answer_relevancy | 0.438 (n=12), 상한 0.493 | 0.417 (n=12), 상한 0.509 |
| context_precision | 0.407 (n=9) | 0.556 (n=9) |
| context_recall | 0.427 (n=9) | 0.633 (n=9) |
| context_entity_recall | 0.358 (n=9), 상한 0.581 | 0.373 (n=9), 상한 0.529 |
| answer_correctness | 0.269 (n=9) | 0.374 (n=9) |
| search_hit_rate | 0.667 (n=12) | 0.833 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.729 (n=2) | 0.512 (n=7) | 0.625 (n=3) | 0.360 (n=3) | 0.545 (n=9) |
| answer_relevancy | 0.505 (n=2), 상한 0.667 | 0.423 (n=7), 상한 0.517 | 0.428 (n=3), 상한 0.324 | 0.588 (n=3), 상한 0.677 | 0.361 (n=9), 상한 0.454 |
| context_precision | 0.500 (n=2) | 0.444 (n=6) | 0.000 (n=1) | 0.500 (n=3) | 0.583 (n=6) |
| context_recall | 0.500 (n=2) | 0.473 (n=6) | 0.000 (n=1) | 0.694 (n=3) | 0.602 (n=6) |
| context_entity_recall | 0.514 (n=2), 상한 0.522 | 0.346 (n=6), 상한 0.584 | 0.116 (n=1), 상한 0.685 | 0.411 (n=3), 상한 0.447 | 0.355 (n=6), 상한 0.570 |
| answer_correctness | 0.281 (n=2) | 0.285 (n=6) | 0.147 (n=1) | 0.521 (n=3) | 0.300 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.714 (n=7) | 0.667 (n=3) | 1.000 (n=3) | 0.778 (n=9) |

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
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-022 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-030 | policy_detail_eligibility | context_precision 0.000 |
| RAGAS-008 | product_detail | context_recall 0.083 |
| RAGAS-016 | policy_local_hybrid | context_entity_recall 0.111 |
