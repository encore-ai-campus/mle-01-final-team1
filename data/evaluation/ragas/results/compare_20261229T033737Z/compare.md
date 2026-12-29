# 검색 방식 비교

각 칸은 수집 회차별 점수(회차마다 채점 반복 평균)의 평균이고, 괄호는 회차 수다. 정답 비교 지표는 multi_valid 샘플을 뺐다.

## 사용한 결과

- `20261229T015639Z` hybrid · 샘플 30 · 채점 3회
- `20261229T022401Z` hybrid · 샘플 30 · 채점 3회
- `20261229T022404Z` hybrid · 샘플 30 · 채점 3회
- `20261229T031441Z` hybrid · 샘플 30 · 채점 3회
- `20261229T031421Z` vector · 샘플 30 · 채점 3회
- `20261229T031426Z` vector · 샘플 30 · 채점 3회
- `20261229T031431Z` graph · 샘플 15 · 채점 3회
- `20261229T031436Z` graph · 샘플 15 · 채점 3회

## policy

| 지표 | hybrid | graph | vector |
|---|---|---|---|
| faithfulness | 0.521 (4) | 0.512 (2) | 0.531 (2) |
| answer_relevancy | 0.407 (4) | 0.316 (2) | 0.328 (2) |
| context_precision | 0.463 (4) | 0.148 (2) | 0.233 (2) |
| context_recall | 0.395 (4) | 0.191 (2) | 0.229 (2) |
| context_entity_recall | 0.326 (4) | 0.199 (2) | 0.228 (2) |
| answer_correctness | 0.272 (4) | 0.209 (2) | 0.240 (2) |
| search_hit_rate | 0.604 (4) | 0.208 (2) | 0.397 (2) |
| task_success_basic | 0.483 (4) | 0.167 (2) | 0.333 (2) |
| task_success_strict | 0.062 (4) | 0.042 (2) | 0.000 (2) |
| latency_p50_seconds | 23.797 (4) | 24.890 (2) | 28.970 (2) |
| latency_p95_seconds | 35.242 (4) | 37.595 (2) | 44.770 (2) |
| tokens_mean | 25,191 (1) | 26,254 (2) | 33,334 (2) |
| cost_usd_mean | 0.004 (1) | 0.004 (2) | 0.005 (2) |

## product

| 지표 | hybrid | vector |
|---|---|---|
| faithfulness | 0.520 (4) | 0.487 (2) |
| answer_relevancy | 0.408 (4) | 0.362 (2) |
| context_precision | 0.469 (4) | 0.232 (2) |
| context_recall | 0.547 (4) | 0.245 (2) |
| context_entity_recall | 0.344 (4) | 0.187 (2) |
| answer_correctness | 0.335 (4) | 0.266 (2) |
| search_hit_rate | 0.750 (4) | 0.500 (2) |
| task_success_basic | 0.600 (4) | 0.400 (2) |
| task_success_strict | 0.167 (4) | 0.167 (2) |
| latency_p50_seconds | 27.090 (4) | 23.320 (2) |
| latency_p95_seconds | 41.487 (4) | 35.470 (2) |
| tokens_mean | 27,956 (1) | 19,432 (2) |
| cost_usd_mean | 0.004 (1) | 0.003 (2) |
