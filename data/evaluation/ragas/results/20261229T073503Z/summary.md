# RAGAS 평가 결과 20261229T073503Z

- commit `a49a411` · 검색 설정 `hybrid/K10` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.488 (n=22) |
| answer_relevancy | 0.425 (n=24), 상한 0.503 |
| context_precision | 0.384 (n=18) |
| context_recall | 0.452 (n=18) |
| context_entity_recall | 0.314 (n=18), 상한 0.541 |
| answer_correctness | 0.293 (n=18) |
| search_hit_rate | 0.667 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.533 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.125 (n=24) |
| 지연 p50 / p95 (초) | 28.07 / 39.01 |
| 상담 1건 평균 토큰 (출력) | 24,575 (3,798) |
| 상담 1건 평균 비용 (USD) | 0.0040 |
| LLM 검토 1회당 후보 수 | 8.0 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.484, 0.482, 0.497 | 0.482~0.497 |
| answer_relevancy | 0.415, 0.408, 0.453 | 0.408~0.453 |
| context_precision | 0.366, 0.394, 0.394 | 0.366~0.394 |
| context_recall | 0.454, 0.451, 0.451 | 0.451~0.454 |
| context_entity_recall | 0.299, 0.315, 0.327 | 0.299~0.327 |
| answer_correctness | 0.302, 0.291, 0.287 | 0.287~0.302 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.889 (n=6) |
| context_recall | 0.605 (n=6) |
| context_entity_recall | 0.382 (n=6), 상한 0.508 |
| answer_correctness | 0.383 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.489 (n=11) | 0.486 (n=11) |
| answer_relevancy | 0.425 (n=12), 상한 0.486 | 0.426 (n=12), 상한 0.520 |
| context_precision | 0.407 (n=9) | 0.361 (n=9) |
| context_recall | 0.419 (n=9) | 0.485 (n=9) |
| context_entity_recall | 0.341 (n=9), 상한 0.531 | 0.286 (n=9), 상한 0.551 |
| answer_correctness | 0.275 (n=9) | 0.312 (n=9) |
| search_hit_rate | 0.667 (n=12) | 0.667 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.650 (n=2) | 0.467 (n=6) | 0.427 (n=3) | 0.305 (n=3) | 0.554 (n=8) |
| answer_relevancy | 0.222 (n=2), 상한 0.670 | 0.491 (n=7), 상한 0.502 | 0.405 (n=3), 상한 0.326 | 0.641 (n=3), 상한 0.711 | 0.354 (n=9), 상한 0.457 |
| context_precision | 0.500 (n=2) | 0.444 (n=6) | 0.000 (n=1) | 0.556 (n=3) | 0.264 (n=6) |
| context_recall | 0.500 (n=2) | 0.462 (n=6) | 0.000 (n=1) | 0.750 (n=3) | 0.352 (n=6) |
| context_entity_recall | 0.306 (n=2), 상한 0.500 | 0.410 (n=6), 상한 0.498 | 0.000 (n=1), 상한 0.785 | 0.396 (n=3), 상한 0.479 | 0.232 (n=6), 상한 0.587 |
| answer_correctness | 0.348 (n=2) | 0.269 (n=6) | 0.163 (n=1) | 0.454 (n=3) | 0.240 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.714 (n=7) | 0.667 (n=3) | 1.000 (n=3) | 0.556 (n=9) |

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
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-012 | product_detail | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-022 | policy_local_hybrid | answer_relevancy 0.000 |
