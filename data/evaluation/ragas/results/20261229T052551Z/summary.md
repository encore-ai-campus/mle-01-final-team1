# RAGAS 평가 결과 20261229T052551Z

- commit `1037891` · 검색 설정 `hybrid/K5` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.528 (n=23) |
| answer_relevancy | 0.394 (n=24), 상한 0.508 |
| context_precision | 0.392 (n=18) |
| context_recall | 0.454 (n=18) |
| context_entity_recall | 0.312 (n=18), 상한 0.589 |
| answer_correctness | 0.314 (n=18) |
| search_hit_rate | 0.625 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.500 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.125 (n=24) |
| 지연 p50 / p95 (초) | 29.35 / 37.95 |
| 상담 1건 평균 토큰 (출력) | 23,042 (4,050) |
| 상담 1건 평균 비용 (USD) | 0.0039 |
| LLM 검토 1회당 후보 수 | 4.5 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.533, 0.542, 0.509 | 0.509~0.542 |
| answer_relevancy | 0.399, 0.362, 0.421 | 0.362~0.421 |
| context_precision | 0.394, 0.389, 0.394 | 0.389~0.394 |
| context_recall | 0.445, 0.448, 0.469 | 0.445~0.469 |
| context_entity_recall | 0.299, 0.318, 0.319 | 0.299~0.319 |
| answer_correctness | 0.304, 0.324, 0.314 | 0.304~0.324 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.889 (n=6) |
| context_recall | 0.655 (n=6) |
| context_entity_recall | 0.397 (n=6), 상한 0.546 |
| answer_correctness | 0.402 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.524 (n=12) | 0.532 (n=11) |
| answer_relevancy | 0.422 (n=12), 상한 0.501 | 0.366 (n=12), 상한 0.515 |
| context_precision | 0.426 (n=9) | 0.358 (n=9) |
| context_recall | 0.436 (n=9) | 0.472 (n=9) |
| context_entity_recall | 0.339 (n=9), 상한 0.610 | 0.286 (n=9), 상한 0.567 |
| answer_correctness | 0.286 (n=9) | 0.342 (n=9) |
| search_hit_rate | 0.583 (n=12) | 0.667 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.579 (n=2) | 0.451 (n=7) | 0.658 (n=3) | 0.335 (n=3) | 0.606 (n=8) |
| answer_relevancy | 0.232 (n=2), 상한 0.671 | 0.484 (n=7), 상한 0.520 | 0.405 (n=3), 상한 0.342 | 0.390 (n=3), 상한 0.697 | 0.358 (n=9), 상한 0.454 |
| context_precision | 0.500 (n=2) | 0.472 (n=6) | 0.000 (n=1) | 0.556 (n=3) | 0.259 (n=6) |
| context_recall | 0.500 (n=2) | 0.488 (n=6) | 0.000 (n=1) | 0.750 (n=3) | 0.333 (n=6) |
| context_entity_recall | 0.403 (n=2), 상한 0.569 | 0.350 (n=6), 상한 0.594 | 0.141 (n=1), 상한 0.793 | 0.375 (n=3), 상한 0.594 | 0.241 (n=6), 상한 0.553 |
| answer_correctness | 0.281 (n=2) | 0.285 (n=6) | 0.304 (n=1) | 0.477 (n=3) | 0.274 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.714 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.556 (n=9) |

## 답변 없음 (점수 제외)

- RAGAS-005: waiting_for_user
- RAGAS-006: failed
- RAGAS-011: waiting_for_user
- RAGAS-027: waiting_for_user
- RAGAS-026: waiting_for_user
- RAGAS-028: failed

## 점수가 낮은 샘플 (최저 지표 기준 8건)

| 샘플 | 경로 | 최저 지표 |
|---|---|---|
| RAGAS-002 | product_structured | context_precision 0.000 |
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-008 | product_detail | answer_relevancy 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-010 | product_structured | answer_relevancy 0.000 |
| RAGAS-012 | product_detail | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
