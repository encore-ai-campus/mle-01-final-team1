# RAGAS 평가 결과 20261229T052554Z

- commit `1037891` · 검색 설정 `hybrid/K5` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 25건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.514 (n=23) |
| answer_relevancy | 0.403 (n=25), 상한 0.517 |
| context_precision | 0.433 (n=19) |
| context_recall | 0.452 (n=19) |
| context_entity_recall | 0.316 (n=19), 상한 0.554 |
| answer_correctness | 0.310 (n=19) |
| search_hit_rate | 0.600 (n=25) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.500 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.083 (n=24) |
| 지연 p50 / p95 (초) | 28.71 / 42.30 |
| 상담 1건 평균 토큰 (출력) | 26,253 (4,437) |
| 상담 1건 평균 비용 (USD) | 0.0044 |
| LLM 검토 1회당 후보 수 | 4.6 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.523, 0.530, 0.490 | 0.490~0.530 |
| answer_relevancy | 0.406, 0.401, 0.403 | 0.401~0.406 |
| context_precision | 0.425, 0.447, 0.425 | 0.425~0.447 |
| context_recall | 0.456, 0.449, 0.449 | 0.449~0.456 |
| context_entity_recall | 0.354, 0.313, 0.282 | 0.282~0.354 |
| answer_correctness | 0.329, 0.292, 0.310 | 0.292~0.329 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.972 (n=6) |
| context_recall | 0.685 (n=6) |
| context_entity_recall | 0.460 (n=6), 상한 0.577 |
| answer_correctness | 0.457 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.507 (n=12) | 0.522 (n=11) |
| answer_relevancy | 0.404 (n=13), 상한 0.516 | 0.402 (n=12), 상한 0.519 |
| context_precision | 0.450 (n=10) | 0.414 (n=9) |
| context_recall | 0.358 (n=10) | 0.556 (n=9) |
| context_entity_recall | 0.318 (n=10), 상한 0.544 | 0.314 (n=9), 상한 0.565 |
| answer_correctness | 0.266 (n=10) | 0.360 (n=9) |
| search_hit_rate | 0.538 (n=13) | 0.667 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.642 (n=2) | 0.445 (n=7) | 0.563 (n=3) | 0.346 (n=3) | 0.588 (n=8) |
| answer_relevancy | 0.330 (n=2), 상한 0.672 | 0.430 (n=8), 상한 0.543 | 0.383 (n=3), 상한 0.338 | 0.599 (n=3), 상한 0.707 | 0.337 (n=9), 상한 0.456 |
| context_precision | 0.500 (n=2) | 0.500 (n=7) | 0.000 (n=1) | 0.722 (n=3) | 0.259 (n=6) |
| context_recall | 0.500 (n=2) | 0.368 (n=7) | 0.000 (n=1) | 1.000 (n=3) | 0.333 (n=6) |
| context_entity_recall | 0.403 (n=2), 상한 0.514 | 0.319 (n=7), 상한 0.519 | 0.141 (n=1), 상한 0.778 | 0.495 (n=3), 상한 0.581 | 0.224 (n=6), 상한 0.556 |
| answer_correctness | 0.348 (n=2) | 0.243 (n=7) | 0.261 (n=1) | 0.502 (n=3) | 0.288 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.625 (n=8) | 0.333 (n=3) | 1.000 (n=3) | 0.556 (n=9) |

## 답변 없음 (점수 제외)

- RAGAS-005: waiting_for_user
- RAGAS-006: failed
- RAGAS-011: waiting_for_user
- RAGAS-027: waiting_for_user
- RAGAS-028: failed

## 점수가 낮은 샘플 (최저 지표 기준 8건)

| 샘플 | 경로 | 최저 지표 |
|---|---|---|
| RAGAS-002 | product_structured | answer_relevancy 0.000 |
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-017 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-022 | policy_local_hybrid | context_precision 0.000 |
