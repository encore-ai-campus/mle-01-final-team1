# Y:Fin Profile·Memory | 정보 추출·근거 검증 및 호출 효율 개선

> 핵심 성과: 독립 Live 상담 활용 F1 **55.17% → 72.73%**. 효율 진단 12문항 Live LLM 호출 **19 → 7회**, 토큰 **30,459 → 11,229**.

## 1. 문제와 개선 방향

LLM이 올바른 사용자 정보를 추출해도 기존 규칙 후보가 없으면 검증 단계에서 탈락했고, 이미 답한 정보를 다시 질문하거나 DB·Memory를 중복 조회하는 문제가 있었다. 추출 정확도와 원문 근거 검증을 우선 개선한 후 **상담 활용과 영구 저장 권한을 분리**하고 필요할 때만 모델과 저장소를 호출하도록 했다.

## 2. 평가 결과 — 각 평가군의 동일 조건 전후 비교

| 평가군·지표 | 개선 전 | 개선 후 | 변화 |
|---|---:|---:|---:|
| V2 개발용 평가 Rule F1 (규칙 추출) | 50.00% | 90.14% | +40.14%p |
| V2 개발용 Live Usable F1 | 48.28% | 100% | +51.72%p |
| V2 개발용 Live 근거 검증률 | 34.21% | 84.21% | +50.00%p |
| V3 신규 독립 Live Usable F1 | 55.17% | 72.73% | +17.55%p* |
| V3 신규 독립 Live 근거 검증률 | 44.44% | 63.89% | +19.44%p* |
| V3 실제 Live 불필요 재질문율 | 60.00% | 40.00% | -20%p |
| V4 효율 진단 전체 LLM 호출 | 19 | 7 | -63.16% |
| V4 효율 진단 전체 토큰 | 30,459 | 11,229 | -63.13% |
| V4 효율 진단 평균 지연 | 1.215초 | 0.533초 | -56.17% |
| V4 독립 Live LLM 호출 | 75 | 72 | -4.00% |
| V4 독립 Live 토큰 | 122,772 | 116,493 | -5.11% |
| V4 두 평가군 합산 LLM 호출 | 94 | 79 | -15.96% |
| V4 두 평가군 합산 토큰 | 153,231 | 127,722 | -16.65% |
| V5 대표 Mock 동일 DB 조회 | 2회 | 1회 | -50% |
| V6 대표 Mock 동일 Memory 검색 | 2회 | 1회 | -50% |

* 반올림 전 분수로 재계산한 변화량: Usable F1 16/29 → 24/33, 근거 검증률 16/36 → 23/36. 효율 진단 평균 지연 감소율은 원본의 정밀값 1.215163 → 0.532594초로 계산했다. V3 신규 독립 검증 40문항에서 Raw F1 83.12% → 85.33%, Usable F1 55.17% → 72.73%; V4에서 이 Usable F1과 근거 검증률을 유지했다. V2의 개발용 성과는 독립 성능을 뜻하지 않는다. V4 효율 진단은 12문항이고 V3~V4 독립 Live는 신규 holdout 40문항이다. 63.16% 호출 감소는 12문항에 한정되며 40문항 독립 Live 호출 감소율은 4.00%다.

### 최신 최종 평가군 — 기준 커밋 `b4fc6ef`

| 평가군·지표 | 결과 | 해석 |
|---|---:|---|
| 핵심 41문항 Fixture | 승인 6/6 PASS, `review_required` 35건 | 승인·동결 문항만 공식 KPI로 집계 |
| 핵심 41문항 Live | 승인 6/6 PASS, `review_required` 35건 | Fixture와 별도 실행. 평균 0.497초, p95 1.891초 |
| 개발 40문항 Pipeline Raw F1 | **96.00%** | `v2-draft-1` 개발용 진단 지표 |
| 개발 40문항 Pipeline Usable F1 | **100.00%** | 개발용 진단 지표이며 독립 평가와 직접 비교하지 않음 |
| 개발 40문항 근거 검증률 | **86.84%** | 33/38, 개발용 진단 지표 |
| 개발 40문항 Fake Sink false write | 0/680 | 실제 PostgreSQL 저장 정확도가 아닌 저장 경계 진단 |
| 근거 주입 24문항 | 상태 일치 24/24, Evidence FAR 0/24 | 오프라인 근거 주입 안전성 검증 |

최신 평가의 `review_required` 35건은 실패 문항이 아니라 승인되지 않은 골든셋 상태다. 최신 개발 40문항과 과거 독립 Live 40문항은 데이터셋·평가 경계가 다르므로 성능의 직접 증감으로 해석하지 않는다. Memory 검색 Precision/Recall/F1은 이번 최종 평가에서 측정하지 않았다.

## 3. 평가 → 개선의 핵심 이력

| 단계 | 핵심 개선 |
|---|---|
| V0~V1 | 기존 골든셋·평가기 정비, Fixture와 Live 분리, Fallback Gate로 불필요 호출 차단 |
| V2 | 금액·가구·지역·고용 상태 정규화, 부정·정정·가상·타인 정보 문맥 구분. 개발·독립·오류 주입 평가 분리 |
| V3 | 추출기와 독립된 원문 인용·필드·값·단위·문맥 검증, 검증된 상담 전용 활용 경로. 신규 LLM 호출 없음 |
| V4 | 결정적으로 확인할 수 있는 진술은 Fallback·Classification 호출 생략 |
| V5~V6 | 요청 범위 안에서 Profile 조회·계약 Snapshot·Memory 검색 결과 재사용. 기존 저장 정책 및 사용자 격리 유지 |

## 4. 발표 결론 및 한계

**정보를 많이 추출하는 것보다 검증하여 실제 상담에 쓸 수 있는 정보를 늘렸고, 그 성능을 보존하며 반복 비용을 줄였다.** 독립 Live Usable F1은 목표 80%에 미달했고 기존 근사 나이 활용 오류 1건이 남았다. 최신 개발 세트의 Raw/Usable F1과 근거 검증률은 진단 지표이며 독립 성능으로 승격하지 않는다. DB·Memory 중복 호출 감소는 Mock이며 실제 SQL 지연과 Memory 검색 Precision/Recall/F1은 미측정이다. 실제 Profile 변경·사용자 격리 E2E 결과는 별도 통합 보고서와 E2E 보고서를 참조한다.

## 원본 근거

- [FINAL_REPORT.md](https://github.com/encore-ai-campus/mle-01-final-team1/blob/10707d4fec0e38ea0bd6f1996ba0b6ceace4b32a/docs/evaluation/profile_memory/FINAL_REPORT.md)
- [V3 독립 평가 수치 근거](https://github.com/encore-ai-campus/mle-01-final-team1/blob/10707d4fec0e38ea0bd6f1996ba0b6ceace4b32a/docs/evaluation/profile_memory/evidence/v3/final_summary.json)
- [V4 정밀 지연·효율 진단 범위](https://github.com/encore-ai-campus/mle-01-final-team1/blob/10707d4fec0e38ea0bd6f1996ba0b6ceace4b32a/docs/evaluation/profile_memory/evidence/v4/SUMMARY.md)
- [최신 최종 평가](../../evaluation/profile_memory/FINAL_EVALUATION_20270101.md)
- [최신 비식별 평가 집계](../../evaluation/profile_memory/evidence/v7/README.md)

---
정리·재검증 기준: 2026-12-28 확인한 [저장소 main 커밋 `10707d4`](https://github.com/encore-ai-campus/mle-01-final-team1/commit/10707d4fec0e38ea0bd6f1996ba0b6ceace4b32a)의 기존 개별 평가 보고서. 원본 보고서와 요약 수치·분모·계산식을 대조했으며, 원시 Live 로그 재채점 및 모델 재실행은 하지 않았다. E2E 결과는 제외했다.
