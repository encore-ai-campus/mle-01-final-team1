# RAGAS 평가 결과 20261229T052545Z

- commit `1037891` · 검색 설정 `hybrid/K3` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.543 (n=23) |
| answer_relevancy | 0.428 (n=24), 상한 0.510 |
| context_precision | 0.429 (n=18) |
| context_recall | 0.560 (n=18) |
| context_entity_recall | 0.343 (n=18), 상한 0.558 |
| answer_correctness | 0.328 (n=18) |
| search_hit_rate | 0.667 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.533 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.083 (n=24) |
| 지연 p50 / p95 (초) | 26.43 / 39.98 |
| 상담 1건 평균 토큰 (출력) | 21,685 (3,914) |
| 상담 1건 평균 비용 (USD) | 0.0037 |
| LLM 검토 1회당 후보 수 | 2.7 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.512, 0.557, 0.562 | 0.512~0.562 |
| answer_relevancy | 0.428, 0.439, 0.416 | 0.416~0.439 |
| context_precision | 0.412, 0.435, 0.440 | 0.412~0.440 |
| context_recall | 0.560, 0.569, 0.551 | 0.551~0.569 |
| context_entity_recall | 0.325, 0.357, 0.348 | 0.325~0.357 |
| answer_correctness | 0.330, 0.348, 0.306 | 0.306~0.348 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.778 (n=6) |
| context_recall | 0.494 (n=6) |
| context_entity_recall | 0.300 (n=6), 상한 0.588 |
| answer_correctness | 0.424 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.548 (n=11) | 0.539 (n=12) |
| answer_relevancy | 0.389 (n=12), 상한 0.502 | 0.467 (n=12), 상한 0.519 |
| context_precision | 0.389 (n=9) | 0.469 (n=9) |
| context_recall | 0.441 (n=9) | 0.679 (n=9) |
| context_entity_recall | 0.339 (n=9), 상한 0.538 | 0.347 (n=9), 상한 0.578 |
| answer_correctness | 0.283 (n=9) | 0.373 (n=9) |
| search_hit_rate | 0.583 (n=12) | 0.750 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.690 (n=2) | 0.505 (n=7) | 0.555 (n=2) | 0.445 (n=3) | 0.571 (n=9) |
| answer_relevancy | 0.199 (n=2), 상한 0.669 | 0.493 (n=7), 상한 0.534 | 0.271 (n=3), 상한 0.315 | 0.614 (n=3), 상한 0.705 | 0.417 (n=9), 상한 0.457 |
| context_precision | 0.500 (n=2) | 0.417 (n=6) | 0.000 (n=1) | 0.556 (n=3) | 0.426 (n=6) |
| context_recall | 0.500 (n=2) | 0.495 (n=6) | 0.000 (n=1) | 1.000 (n=3) | 0.518 (n=6) |
| context_entity_recall | 0.306 (n=2), 상한 0.500 | 0.382 (n=6), 상한 0.528 | 0.148 (n=1), 상한 0.674 | 0.457 (n=3), 상한 0.529 | 0.292 (n=6), 상한 0.603 |
| answer_correctness | 0.299 (n=2) | 0.283 (n=6) | 0.257 (n=1) | 0.531 (n=3) | 0.294 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.714 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.667 (n=9) |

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
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-016 | policy_local_hybrid | context_entity_recall 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-023 | policy_semantic | answer_relevancy 0.000 |
| RAGAS-022 | policy_local_hybrid | context_precision 0.000 |
