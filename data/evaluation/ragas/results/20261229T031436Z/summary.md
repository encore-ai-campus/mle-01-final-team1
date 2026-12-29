# RAGAS 평가 결과 20261229T031436Z

- commit `e926e8d` · 검색 방식 `graph` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 15건 · 답변 12건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.540 (n=10) |
| answer_relevancy | 0.312 (n=12), 상한 0.501 |
| context_precision | 0.148 (n=9) |
| context_recall | 0.198 (n=9) |
| context_entity_recall | 0.200 (n=9), 상한 0.545 |
| answer_correctness | 0.193 (n=9) |
| search_hit_rate | 0.250 (n=12) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.200 (n=15) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.000 (n=12) |
| 지연 p50 / p95 (초) | 25.52 / 39.74 |
| 상담 1건 평균 토큰 (출력) | 27,351 (3,913) |
| 상담 1건 평균 비용 (USD) | 0.0043 |

토큰 기록 샘플 15건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.531, 0.513, 0.577 | 0.513~0.577 |
| answer_relevancy | 0.369, 0.326, 0.241 | 0.241~0.369 |
| context_precision | 0.148, 0.148, 0.148 | 0.148~0.148 |
| context_recall | 0.185, 0.185, 0.222 | 0.185~0.222 |
| context_entity_recall | 0.221, 0.184, 0.194 | 0.184~0.221 |
| answer_correctness | 0.182, 0.199, 0.196 | 0.182~0.199 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | 0.333 (n=3) |
| context_recall | 0.227 (n=3) |
| context_entity_recall | 0.106 (n=3), 상한 0.496 |
| answer_correctness | 0.265 (n=3) |

## 도메인별

| 지표 | policy |
|---|---|
| faithfulness | 0.540 (n=10) |
| answer_relevancy | 0.312 (n=12), 상한 0.501 |
| context_precision | 0.148 (n=9) |
| context_recall | 0.198 (n=9) |
| context_entity_recall | 0.200 (n=9), 상한 0.545 |
| answer_correctness | 0.193 (n=9) |
| search_hit_rate | 0.250 (n=12) |

## 검색 경로별

| 지표 | policy_detail_eligibility | policy_local_hybrid | policy_semantic |
|---|---|---|---|
| faithfulness | 0.510 (n=2) | 0.578 (n=6) | 0.457 (n=2) |
| answer_relevancy | 0.334 (n=2), 상한 0.663 | 0.337 (n=7), 상한 0.528 | 0.240 (n=3), 상한 0.329 |
| context_precision | 0.250 (n=2) | 0.056 (n=6) | 0.500 (n=1) |
| context_recall | 0.500 (n=2) | 0.130 (n=6) | 0.000 (n=1) |
| context_entity_recall | 0.333 (n=2), 상한 0.514 | 0.160 (n=6), 상한 0.523 | 0.170 (n=1), 상한 0.741 |
| answer_correctness | 0.279 (n=2) | 0.148 (n=6) | 0.288 (n=1) |
| search_hit_rate | 0.500 (n=2) | 0.143 (n=7) | 0.333 (n=3) |

## 답변 없음 (점수 제외)

- RAGAS-026: waiting_for_user
- RAGAS-027: waiting_for_user
- RAGAS-028: failed

## 점수가 낮은 샘플 (최저 지표 기준 8건)

| 샘플 | 경로 | 최저 지표 |
|---|---|---|
| RAGAS-016 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-017 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-018 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-019 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-020 | policy_semantic | context_recall 0.000 |
| RAGAS-022 | policy_local_hybrid | context_precision 0.000 |
| RAGAS-023 | policy_semantic | answer_relevancy 0.000 |
| RAGAS-025 | policy_local_hybrid | context_precision 0.000 |
