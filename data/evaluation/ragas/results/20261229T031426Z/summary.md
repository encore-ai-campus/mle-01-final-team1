# RAGAS 평가 결과 20261229T031426Z

- commit `e926e8d` · 검색 방식 `vector` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 30건 · 답변 25건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.470 (n=22) |
| answer_relevancy | 0.327 (n=25), 상한 0.511 |
| context_precision | 0.281 (n=19) |
| context_recall | 0.265 (n=19) |
| context_entity_recall | 0.217 (n=19), 상한 0.551 |
| answer_correctness | 0.261 (n=19) |
| search_hit_rate | 0.480 (n=25) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.400 (n=30) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.083 (n=24) |
| 지연 p50 / p95 (초) | 27.09 / 40.66 |
| 상담 1건 평균 토큰 (출력) | 27,428 (3,815) |
| 상담 1건 평균 비용 (USD) | 0.0043 |

토큰 기록 샘플 30건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.479, 0.468, 0.463 | 0.463~0.479 |
| answer_relevancy | 0.296, 0.338, 0.346 | 0.296~0.346 |
| context_precision | 0.307, 0.254, 0.281 | 0.254~0.307 |
| context_recall | 0.252, 0.241, 0.303 | 0.241~0.303 |
| context_entity_recall | 0.225, 0.196, 0.230 | 0.196~0.230 |
| answer_correctness | 0.301, 0.250, 0.232 | 0.232~0.301 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.667 (n=6) |
| context_recall | 0.315 (n=6) |
| context_entity_recall | 0.156 (n=6), 상한 0.537 |
| answer_correctness | 0.353 (n=6) |

## 도메인별

| 지표 | policy | product |
|---|---|---|
| faithfulness | 0.475 (n=12) | 0.465 (n=10) |
| answer_relevancy | 0.344 (n=13), 상한 0.507 | 0.308 (n=12), 상한 0.514 |
| context_precision | 0.300 (n=10) | 0.259 (n=9) |
| context_recall | 0.279 (n=10) | 0.250 (n=9) |
| context_entity_recall | 0.249 (n=10), 상한 0.574 | 0.181 (n=9), 상한 0.525 |
| answer_correctness | 0.263 (n=10) | 0.258 (n=9) |
| search_hit_rate | 0.462 (n=13) | 0.500 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic | product_detail | product_structured |
|---|---|---|---|---|---|
| faithfulness | 0.457 (n=2) | 0.434 (n=7) | 0.583 (n=3) | 0.331 (n=3) | 0.522 (n=7) |
| answer_relevancy | 0.190 (n=2), 상한 0.658 | 0.397 (n=8), 상한 0.531 | 0.308 (n=3), 상한 0.343 | 0.378 (n=3), 상한 0.684 | 0.285 (n=9), 상한 0.458 |
| context_precision | 0.500 (n=2) | 0.286 (n=7) | 0.000 (n=1) | 0.778 (n=3) | 0.000 (n=6) |
| context_recall | 0.500 (n=2) | 0.256 (n=7) | 0.000 (n=1) | 0.750 (n=3) | 0.000 (n=6) |
| context_entity_recall | 0.306 (n=2), 상한 0.554 | 0.268 (n=7), 상한 0.566 | 0.000 (n=1), 상한 0.672 | 0.435 (n=3), 상한 0.451 | 0.055 (n=6), 상한 0.563 |
| answer_correctness | 0.289 (n=2) | 0.266 (n=7) | 0.194 (n=1) | 0.502 (n=3) | 0.136 (n=6) |
| search_hit_rate | 0.500 (n=2) | 0.500 (n=8) | 0.333 (n=3) | 1.000 (n=3) | 0.333 (n=9) |

## 답변 없음 (점수 제외)

- RAGAS-006: failed
- RAGAS-005: waiting_for_user
- RAGAS-011: waiting_for_user
- RAGAS-027: waiting_for_user
- RAGAS-028: failed

## 점수가 낮은 샘플 (최저 지표 기준 8건)

| 샘플 | 경로 | 최저 지표 |
|---|---|---|
| RAGAS-002 | product_structured | answer_relevancy 0.000 |
| RAGAS-001 | product_structured | context_precision 0.000 |
| RAGAS-004 | product_structured | context_precision 0.000 |
| RAGAS-003 | product_structured | context_precision 0.000 |
| RAGAS-008 | product_detail | answer_relevancy 0.000 |
| RAGAS-009 | product_structured | answer_relevancy 0.000 |
| RAGAS-010 | product_structured | answer_relevancy 0.000 |
| RAGAS-013 | product_structured | context_precision 0.000 |
