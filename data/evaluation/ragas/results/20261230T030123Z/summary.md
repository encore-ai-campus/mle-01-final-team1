# RAGAS 평가 결과 20261230T030123Z

- commit `e927b83` · 검색 설정 `hybrid/K10` · 채점 모델 `gpt-6-luna` · 임베딩 `text-embedding-3-small` · ragas 0.4.4
- 검색 기준일 2026-11-30 · 샘플 5건 · 답변 5건 · 채점 3회 평균

## 전체

| 지표 | 점수 |
|---|---|
| faithfulness | 0.535 (n=4) |
| answer_relevancy | 0.434 (n=5), 상한 0.485 |
| context_precision | 0.600 (n=5) |
| context_recall | 0.556 (n=5) |
| context_entity_recall | 0.264 (n=5), 상한 0.524 |
| answer_correctness | 0.364 (n=5) |
| search_hit_rate | 0.600 (n=5) |

## 과제 성공률·지연·비용

| 항목 | 값 |
|---|---|
| task_success (기본: 답변 + 정답 후보 검색) | 0.600 (n=5) |
| task_success (엄격: 기본 + answer_correctness ≥ 0.5) | 0.400 (n=5) |
| 지연 p50 / p95 (초) | 31.93 / 35.57 |
| 상담 1건 평균 토큰 (출력) | 27,094 (4,988) |
| 상담 1건 평균 비용 (USD) | - |
| LLM 검토 1회당 후보 수 | 8.0 |
| 검토 입력이 크기 제한으로 잘린 샘플 | 0 |

토큰 기록 샘플 5건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. 임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).

## 회차별 전체 평균 (채점 편차)

| 지표 | 회차별 | 최소~최대 |
|---|---|---|
| faithfulness | 0.497, 0.570, 0.538 | 0.497~0.570 |
| answer_relevancy | 0.438, 0.428, 0.435 | 0.428~0.438 |
| context_precision | 0.600, 0.600, 0.600 | 0.600~0.600 |
| context_recall | 0.533, 0.600, 0.533 | 0.533~0.600 |
| context_entity_recall | 0.281, 0.271, 0.240 | 0.240~0.281 |
| answer_correctness | 0.350, 0.359, 0.382 | 0.350~0.382 |

정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 multi_valid 6건을 빼고 집계했다.
상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.

## multi_valid 6건 (정답 비교 지표)

| 지표 | 점수 |
|---|---|
| context_precision | - |
| context_recall | - |
| context_entity_recall | - |
| answer_correctness | - |

## 도메인별

| 지표 | product |
|---|---|
| faithfulness | 0.535 (n=4) |
| answer_relevancy | 0.434 (n=5), 상한 0.485 |
| context_precision | 0.600 (n=5) |
| context_recall | 0.556 (n=5) |
| context_entity_recall | 0.264 (n=5), 상한 0.524 |
| answer_correctness | 0.364 (n=5) |
| search_hit_rate | 0.600 (n=5) |

## 검색 경로별

| 지표 | product_structured |
|---|---|
| faithfulness | 0.535 (n=4) |
| answer_relevancy | 0.434 (n=5), 상한 0.485 |
| context_precision | 0.600 (n=5) |
| context_recall | 0.556 (n=5) |
| context_entity_recall | 0.264 (n=5), 상한 0.524 |
| answer_correctness | 0.364 (n=5) |
| search_hit_rate | 0.600 (n=5) |

## 점수가 낮은 샘플 (최저 지표 기준 8건)

| 샘플 | 경로 | 최저 지표 |
|---|---|---|
| RAGAS-002 | product_structured | context_precision 0.000 |
| RAGAS-010 | product_structured | context_precision 0.000 |
| RAGAS-003 | product_structured | context_entity_recall 0.273 |
| RAGAS-009 | product_structured | answer_correctness 0.313 |
| RAGAS-001 | product_structured | answer_relevancy 0.522 |
