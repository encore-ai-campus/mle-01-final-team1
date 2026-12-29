# RAGAS 평가 결과 20261229T052600Z

- commit `1037891` · 검색 설정 `hybrid/K10/no-rerank` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 25건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.575 (n=24) |
| answer_relevancy | 0.431 (n=25), 상한 0.508 |
| context_precision | 0.408 (n=19) |
| context_recall | 0.482 (n=19) |
| context_entity_recall | 0.319 (n=19), 상한 0.572 |
| answer_correctness | 0.301 (n=19) |
| search_hit_rate | 0.600 (n=25) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.500 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.167 (n=24) |
| 지연 p50 / p95 (초) | 19.31 / 27.81 |
| 상담 1건 평균 토큰 (출력) | 19,693 (3,060) |
| 상담 1건 평균 비용 (USD) | 0.0032 |
| LLM 검토 1회당 후보 수 | 8.7 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.603, 0.545, 0.577 | 0.545~0.603 |
| answer_relevancy | 0.432, 0.444, 0.416 | 0.416~0.444 |
| context_precision | 0.404, 0.452, 0.368 | 0.368~0.452 |
| context_recall | 0.487, 0.479, 0.479 | 0.479~0.487 |
| context_entity_recall | 0.319, 0.305, 0.333 | 0.305~0.333 |
| answer_correctness | 0.283, 0.324, 0.296 | 0.283~0.324 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.778 (n=6) |
| context_recall | 0.577 (n=6) |
| context_entity_recall | 0.357 (n=6), 상한 0.552 |
| answer_correctness | 0.341 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.633 (n=13) | 0.507 (n=11) |
| answer_relevancy | 0.495 (n=13), 상한 0.507 | 0.361 (n=12), 상한 0.510 |
| context_precision | 0.425 (n=10) | 0.389 (n=9) |
| context_recall | 0.415 (n=10) | 0.556 (n=9) |
| context_entity_recall | 0.330 (n=10), 상한 0.582 | 0.307 (n=9), 상한 0.561 |
| answer_correctness | 0.263 (n=10) | 0.344 (n=9) |
| search_hit_rate | 0.538 (n=13) | 0.667 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.638 (n=2) | 0.605 (n=8) | 0.705 (n=3) | 0.369 (n=3) | 0.558 (n=8) |
| answer_relevancy | 0.454 (n=2), 상한 0.666 | 0.515 (n=8), 상한 0.531 | 0.469 (n=3), 상한 0.337 | 0.564 (n=3), 상한 0.671 | 0.293 (n=9), 상한 0.456 |
| context_precision | 0.500 (n=2) | 0.464 (n=7) | 0.000 (n=1) | 0.667 (n=3) | 0.250 (n=6) |
| context_recall | 0.500 (n=2) | 0.450 (n=7) | 0.000 (n=1) | 1.000 (n=3) | 0.333 (n=6) |
| context_entity_recall | 0.306 (n=2), 상한 0.583 | 0.369 (n=7), 상한 0.558 | 0.111 (n=1), 상한 0.748 | 0.459 (n=3), 상한 0.566 | 0.231 (n=6), 상한 0.558 |
| answer_correctness | 0.276 (n=2) | 0.273 (n=7) | 0.163 (n=1) | 0.595 (n=3) | 0.218 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.625 (n=8) | 0.333 (n=3) | 1.000 (n=3) | 0.556 (n=9) |

## 답변 없음 (점수 제외)

- RAGAS-005: waiting_for_user
- RAGAS-006: failed
- RAGAS-011: waiting_for_user
- RAGAS-028: failed
- RAGAS-027: waiting_for_user

## 점수가 낮은 샘플 (최저 지표 기준 8건)

| 샘플 | 경로 | 최저 지표 |
|---|---|---|
| RAGAS-002 | product_structured | answer_relevancy 0.000 |
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-021 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-022 | policy_local_hybrid | context_precision 0.000 |
