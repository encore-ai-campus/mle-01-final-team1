# RAGAS 평가 결과 20261229T073505Z

- commit `a49a411` · 검색 설정 `hybrid/K10` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 24건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.574 (n=22) |
| answer_relevancy | 0.393 (n=24), 상한 0.503 |
| context_precision | 0.400 (n=18) |
| context_recall | 0.456 (n=18) |
| context_entity_recall | 0.314 (n=18), 상한 0.572 |
| answer_correctness | 0.302 (n=18) |
| search_hit_rate | 0.625 (n=24) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.500 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.125 (n=24) |
| 지연 p50 / p95 (초) | 29.46 / 40.68 |
| 상담 1건 평균 토큰 (출력) | 25,481 (4,030) |
| 상담 1건 평균 비용 (USD) | 0.0042 |
| LLM 검토 1회당 후보 수 | 7.8 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.551, 0.578, 0.593 | 0.551~0.593 |
| answer_relevancy | 0.378, 0.392, 0.409 | 0.378~0.409 |
| context_precision | 0.444, 0.333, 0.421 | 0.333~0.444 |
| context_recall | 0.447, 0.472, 0.447 | 0.447~0.472 |
| context_entity_recall | 0.286, 0.350, 0.307 | 0.286~0.350 |
| answer_correctness | 0.298, 0.318, 0.289 | 0.289~0.318 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.750 (n=6) |
| context_recall | 0.548 (n=6) |
| context_entity_recall | 0.372 (n=6), 상한 0.531 |
| answer_correctness | 0.433 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.535 (n=11) | 0.612 (n=11) |
| answer_relevancy | 0.430 (n=12), 상한 0.496 | 0.356 (n=12), 상한 0.510 |
| context_precision | 0.333 (n=9) | 0.466 (n=9) |
| context_recall | 0.337 (n=9) | 0.574 (n=9) |
| context_entity_recall | 0.324 (n=9), 상한 0.558 | 0.304 (n=9), 상한 0.586 |
| answer_correctness | 0.258 (n=9) | 0.345 (n=9) |
| search_hit_rate | 0.500 (n=12) | 0.750 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.730 (n=2) | 0.500 (n=7) | 0.467 (n=2) | 0.357 (n=3) | 0.708 (n=8) |
| answer_relevancy | 0.585 (n=2), 상한 0.668 | 0.445 (n=7), 상한 0.512 | 0.292 (n=3), 상한 0.344 | 0.417 (n=3), 상한 0.672 | 0.336 (n=9), 상한 0.456 |
| context_precision | 0.500 (n=2) | 0.333 (n=6) | 0.000 (n=1) | 0.556 (n=3) | 0.421 (n=6) |
| context_recall | 0.500 (n=2) | 0.339 (n=6) | 0.000 (n=1) | 0.722 (n=3) | 0.500 (n=6) |
| context_entity_recall | 0.431 (n=2), 상한 0.500 | 0.319 (n=6), 상한 0.536 | 0.141 (n=1), 상한 0.804 | 0.359 (n=3), 상한 0.592 | 0.277 (n=6), 상한 0.583 |
| answer_correctness | 0.366 (n=2) | 0.238 (n=6) | 0.164 (n=1) | 0.501 (n=3) | 0.267 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.571 (n=7) | 0.333 (n=3) | 1.000 (n=3) | 0.667 (n=9) |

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
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-009 | product_structured | answer_relevancy 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_precision 0.000 |
| RAGAS-021 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-023 | policy_semantic | context_precision 0.000 |
