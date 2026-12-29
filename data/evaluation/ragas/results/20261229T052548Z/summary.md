# RAGAS 평가 결과 20261229T052548Z

- commit `1037891` · 검색 설정 `hybrid/K3` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 23건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.498 (n=21) |
| answer_relevancy | 0.406 (n=23), 상한 0.494 |
| context_precision | 0.397 (n=17) |
| context_recall | 0.457 (n=17) |
| context_entity_recall | 0.314 (n=17), 상한 0.547 |
| answer_correctness | 0.294 (n=17) |
| search_hit_rate | 0.609 (n=23) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.467 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.083 (n=24) |
| 지연 p50 / p95 (초) | 27.82 / 34.28 |
| 상담 1건 평균 토큰 (출력) | 20,996 (3,544) |
| 상담 1건 평균 비용 (USD) | 0.0035 |
| LLM 검토 1회당 후보 수 | 2.7 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.482, 0.524, 0.490 | 0.482~0.524 |
| answer_relevancy | 0.417, 0.406, 0.396 | 0.396~0.417 |
| context_precision | 0.417, 0.387, 0.387 | 0.387~0.417 |
| context_recall | 0.462, 0.433, 0.474 | 0.433~0.474 |
| context_entity_recall | 0.305, 0.325, 0.313 | 0.305~0.325 |
| answer_correctness | 0.292, 0.320, 0.272 | 0.272~0.320 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.667 (n=6) |
| context_recall | 0.478 (n=6) |
| context_entity_recall | 0.356 (n=6), 상한 0.532 |
| answer_correctness | 0.336 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.456 (n=9) | 0.530 (n=12) |
| answer_relevancy | 0.340 (n=11), 상한 0.467 | 0.466 (n=12), 상한 0.520 |
| context_precision | 0.438 (n=8) | 0.361 (n=9) |
| context_recall | 0.345 (n=8) | 0.556 (n=9) |
| context_entity_recall | 0.285 (n=8), 상한 0.549 | 0.341 (n=9), 상한 0.544 |
| answer_correctness | 0.236 (n=8) | 0.346 (n=9) |
| search_hit_rate | 0.545 (n=11) | 0.667 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | - | 0.459 (n=7) | 0.445 (n=2) | 0.325 (n=3) | 0.599 (n=9) |
| answer_relevancy | 0.067 (n=1), 상한 0.608 | 0.414 (n=7), 상한 0.508 | 0.260 (n=3), 상한 0.325 | 0.608 (n=3), 상한 0.710 | 0.419 (n=9), 상한 0.456 |
| context_precision | 0.000 (n=1) | 0.583 (n=6) | 0.000 (n=1) | 0.556 (n=3) | 0.264 (n=6) |
| context_recall | 0.000 (n=1) | 0.460 (n=6) | 0.000 (n=1) | 1.000 (n=3) | 0.333 (n=6) |
| context_entity_recall | 0.000 (n=1), 상한 0.333 | 0.380 (n=6), 상한 0.556 | 0.000 (n=1), 상한 0.727 | 0.511 (n=3), 상한 0.467 | 0.255 (n=6), 상한 0.583 |
| answer_correctness | 0.087 (n=1) | 0.273 (n=6) | 0.163 (n=1) | 0.528 (n=3) | 0.255 (n=6) |
| search_hit_rate | 0.000 (n=1) | 0.714 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.556 (n=9) |

## 답변 없음 (점수 제외)

- RAGAS-005: waiting_for_user
- RAGAS-006: failed
- RAGAS-011: waiting_for_user
- RAGAS-026: waiting_for_user
- RAGAS-027: waiting_for_user
- RAGAS-028: failed
- RAGAS-029: failed

## 점수가 낮은 샘플 (최저 지표 기준 8건)

| 샘플 | 경로 | 최저 지표 |
|---|---|---|
| RAGAS-002 | product_structured | context_precision 0.000 |
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-009 | product_structured | context_precision 0.000 |
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-022 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-023 | policy_semantic | context_precision 0.000 |
