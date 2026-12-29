# RAGAS 평가 결과 20261229T052557Z

- commit `1037891` · 검색 설정 `hybrid/K10/no-rerank` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.582 (n=23) |
| answer_relevancy | 0.426 (n=24), 상한 0.507 |
| context_precision | 0.335 (n=18) |
| context_recall | 0.385 (n=18) |
| context_entity_recall | 0.269 (n=18), 상한 0.563 |
| answer_correctness | 0.281 (n=18) |
| search_hit_rate | 0.583 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.467 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.125 (n=24) |
| 지연 p50 / p95 (초) | 21.98 / 30.65 |
| 상담 1건 평균 토큰 (출력) | 20,153 (3,300) |
| 상담 1건 평균 비용 (USD) | 0.0033 |
| LLM 검토 1회당 후보 수 | 8.0 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.570, 0.601, 0.576 | 0.570~0.601 |
| answer_relevancy | 0.404, 0.442, 0.432 | 0.404~0.442 |
| context_precision | 0.310, 0.329, 0.366 | 0.310~0.366 |
| context_recall | 0.393, 0.381, 0.382 | 0.381~0.393 |
| context_entity_recall | 0.267, 0.274, 0.266 | 0.266~0.274 |
| answer_correctness | 0.267, 0.309, 0.267 | 0.267~0.309 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.861 (n=6) |
| context_recall | 0.679 (n=6) |
| context_entity_recall | 0.400 (n=6), 상한 0.583 |
| answer_correctness | 0.407 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.558 (n=12) | 0.609 (n=11) |
| answer_relevancy | 0.465 (n=12), 상한 0.497 | 0.387 (n=12), 상한 0.516 |
| context_precision | 0.296 (n=9) | 0.373 (n=9) |
| context_recall | 0.215 (n=9) | 0.556 (n=9) |
| context_entity_recall | 0.235 (n=9), 상한 0.532 | 0.303 (n=9), 상한 0.594 |
| answer_correctness | 0.232 (n=9) | 0.331 (n=9) |
| search_hit_rate | 0.500 (n=12) | 0.667 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.515 (n=2) | 0.559 (n=7) | 0.584 (n=3) | 0.481 (n=3) | 0.657 (n=8) |
| answer_relevancy | 0.527 (n=2), 상한 0.666 | 0.487 (n=7), 상한 0.522 | 0.373 (n=3), 상한 0.326 | 0.652 (n=3), 상한 0.686 | 0.299 (n=9), 상한 0.460 |
| context_precision | 0.500 (n=2) | 0.278 (n=6) | 0.000 (n=1) | 0.611 (n=3) | 0.255 (n=6) |
| context_recall | 0.500 (n=2) | 0.156 (n=6) | 0.000 (n=1) | 1.000 (n=3) | 0.333 (n=6) |
| context_entity_recall | 0.306 (n=2), 상한 0.556 | 0.251 (n=6), 상한 0.495 | 0.000 (n=1), 상한 0.711 | 0.405 (n=3), 상한 0.593 | 0.252 (n=6), 상한 0.594 |
| answer_correctness | 0.354 (n=2) | 0.205 (n=6) | 0.147 (n=1) | 0.530 (n=3) | 0.231 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.429 (n=7) | 0.667 (n=3) | 1.000 (n=3) | 0.556 (n=9) |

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
| RAGAS-003 | product_structured | answer_relevancy 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-010 | product_structured | answer_relevancy 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-019 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
