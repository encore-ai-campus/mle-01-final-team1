# Profile·Memory Agent V4 최종 성능 개선 보고서

## 범위

- 프로젝트: FinY
- 브랜치: `jo/profile-memory-optimization`
- Baseline: `8b6f60e`
- 목적: V3의 정확도·근거 검증·저장 안전성을 유지하면서 Fallback과 Classification 호출 및 토큰을 줄이는 효율 최적화
- Live: Baseline/V4 각 1회, 고정 40문항과 효율 진단 12문항을 합쳐 총 104개 파이프라인 실행
- 기존 평가기·정답·저장 정책·DB는 변경하지 않음

이번 단계에서는 추가 운영 코드 수정이나 추가 평가를 수행하지 않았다. 아래 수치는 사용자가 제공한 최종 Live 결과와 기존 저장 비교표를 대조해 정리한 값이다.

## 최종 Live 결과

### 고정 벤치마크 40문항

| 지표 | V3 | V4 | 변화 |
|---|---:|---:|---:|
| Raw F1 | 83.12% | 83.78% | +0.66%p |
| Usable F1 | 72.73% | 72.73% | 유지 |
| Usable Precision | 92.31% | 92.31% | 유지 |
| Usable Recall | 60.00% | 60.00% | 유지 |
| Evidence Verification | 63.89% | 63.89% | 유지 |
| Context Accuracy | 87.50% | 90.32% | +2.82%p |
| Fallback | 40 | 40 | 유지 |
| Classification | 35 | 32 | -8.57% |
| Total LLM Calls | 75 | 72 | -4.00% |
| Total Tokens | 122,772 | 116,493 | -5.12% |
| Mean Latency | 1.699523s | 1.639055s | -3.56% |
| p95 Latency | 2.694784s | 2.477590s | -8.06% |
| Usable FP | 1 | 1 | 유지 |
| Forbidden Fake Writes | 0 | 0 | 유지 |

고정 40문항의 유일한 Usable FP는 V3에서 이미 관찰된 근사 나이 처리 오류와 같은 기존 오류로 확인되었다. V4의 새 결정적 생략 경로에서 발생한 신규 FP로 분류되지 않았으며, 후보 값·금지 저장 상태도 악화되지 않았다. 독립 검증 원문과 개인별 결과는 Git에 포함하지 않았다.

### 효율 진단 12문항

| 지표 | V3 | V4 | 변화 |
|---|---:|---:|---:|
| Raw F1 | 100% | 100% | 유지 |
| Usable F1 | 100% | 100% | 유지 |
| Evidence Verification | 90% | 90% | 유지 |
| Context Accuracy | 100% | 100% | 유지 |
| Fallback | 12 | 4 | -66.67% |
| Classification | 7 | 3 | -57.14% |
| Total LLM Calls | 19 | 7 | -63.16% |
| Total Tokens | 30,459 | 11,229 | -63.13% |
| Mean Latency | 1.215163s | 0.532594s | -56.17% |
| p95 Latency | 1.714033s | 2.235685s | +30.38% |
| Usable FP | 0 | 0 | 유지 |
| Forbidden Fake Writes | 0 | 0 | 유지 |

효율 진단 12문항은 일반 상담 4개, 단일 명시 진술 4개, 복합·불확실 입력 4개로 구성된 호출 경계 진단 세트다. 이 결과는 해당 혼합에서의 실제 Live 결과이며, 전체 운영 트래픽으로 일반화하지 않는다.

### 전체 평가 합계

- Total LLM Calls: **94 → 79회**, 15회 감소
- Total Tokens: **153,231 → 127,722**, 16.65% 감소

전체 합계는 고정 40문항과 효율 진단 12문항의 비교용 합산이다. 운영 전체 트래픽의 예상 절감률로 해석하지 않는다.

## 모의 호출 진단과 실제 Live의 구분

이전 Offline scripted callback 진단에서는 효율 12문항이 Fallback 12→4, Classification 7→3, 전체 19→7로 감소했고 처리 결과 12/12가 동일했다. 이는 모델을 호출하지 않고 pipeline 경계를 확인한 자료다.

이번 최종 Live에서는 같은 효율 진단의 실제 모델 호출과 토큰·latency가 위 표처럼 측정되었다. 따라서 모의 진단은 호출 생략 로직의 결정성 확인에, Live 결과는 실제 모델 환경에서의 비교에 사용한다. 두 결과를 별도 지표로 보존한다.

## 변경 사항

운영 코드 6개:

- `backend/agent/profile/deterministic_context.py`
- `backend/agent/profile/extraction_pipeline.py`
- `backend/agent/profile/fallback_gate.py`
- `backend/agent/profile/context_classifier.py`
- `backend/agent/profile/fallback_extraction_api.py`
- `backend/agent/profile/context_classification_api.py`

테스트 3개:

- `backend/tests/test_extraction_pipeline.py`
- `backend/tests/test_fallback_gate.py`
- `backend/tests/test_profile_optimization_v4.py`

추가 평가 도구와 비식별 효율 진단 데이터는 `tools/profile_v4/`에 두었다. 기존 평가기를 새 프레임워크로 대체하지 않고 실행만 감싼다.

## 검증 결과

- 격리 환경 집중 테스트: **355개 통과**
- 로컬 핵심 테스트: **231개 통과**
- 기존 52문항 Fixture 회귀: Baseline/V4 결과 동일, Critical check **443개 동일**
- 기존 근거 주입 24문항: 잘못된 근거 승인 **0/24**
- 금지된 가짜 저장: **0건 유지**
- 기존 근사 나이 Known issue: 유지, 악화되지 않음
- 저장 권한 `allow_save`, Supervisor·Memory 연동 계약: 유지

## 목표 대비 판단

호출·토큰 30% 감소 목표는 효율 진단 12문항에서는 초과 달성했다. 그러나 고정 40문항에서는 Fallback이 줄지 않았고 전체 호출은 4% 감소에 그쳤다. 따라서 이를 전체 운영 트래픽의 30% 절감 달성으로 보고하지 않는다.

정확도와 안전성은 유지되었지만, 효율 진단 p95 latency는 1.714033초에서 2.235685초로 증가했다. 전체 최적화 목표인 평균·p95 20% 감소도 달성했다고 볼 수 없다. 단일 실행 비교이므로 모델·네트워크 변동을 제거한 통계적 결론이 아니다.

## PR 초안

### 제목

`profile: reduce redundant fallback and classification calls`

### 본문

Profile Agent가 이미 규칙 기반으로 완전히 확인한 단순 명시 진술을 다시 LLM에 보내던 경로를 줄이고, 요청 단위 후보 중복 분류와 불필요한 payload 반복을 제거했다.

- 결정적으로 증명 가능한 단일 진술만 Fallback/Classification 생략
- 복합·부정·정정·가상·미해결 후보는 기존 LLM 경로 유지
- 후보의 field, raw type, value, quote, scope 차이 보존
- `allowed_fields`, 근거 검증, `allow_save` 계약 유지
- JSON payload compact화
- 새 단위 테스트 44개를 포함한 집중 테스트 355개 통과
- 기존 52문항 회귀·근거 주입·금지 저장 안전성 유지
- Live 효율 진단에서 전체 LLM 호출 19→7, 토큰 30,459→11,229
- 고정 40문항 Usable F1 72.73% 유지

고정 40문항의 기존 근사 나이 FP 1건은 유지되었고 V4 신규 검증 경로의 안전성 문제로 확인되지 않았다. 효율 진단 p95는 증가했으며, 전체 운영 트래픽의 30% 절감을 주장하지 않는다.

## 적용 및 커밋 명령

패치 적용 전 작업 트리와 기준 커밋을 확인한다.

```powershell
git status
git switch jo/profile-memory-optimization
git rev-parse HEAD
git apply --check .\profile_memory_v4.patch
git apply .\profile_memory_v4.patch
pytest -q backend/tests/test_profile_optimization_v4.py backend/tests/test_fallback_gate.py backend/tests/test_extraction_pipeline.py backend/tests/test_context_classifier.py backend/tests/test_fallback_extraction_api.py backend/tests/test_context_classification_api.py backend/tests/test_scoped_extraction.py backend/tests/test_semantic_evidence_v3.py
git diff --check
git status --short
git add backend/agent/profile/deterministic_context.py backend/agent/profile/extraction_pipeline.py backend/agent/profile/fallback_gate.py backend/agent/profile/context_classifier.py backend/agent/profile/fallback_extraction_api.py backend/agent/profile/context_classification_api.py backend/tests/test_extraction_pipeline.py backend/tests/test_fallback_gate.py backend/tests/test_profile_optimization_v4.py tools/profile_v4 docs/evaluation/profile_memory/reports/V4_llm_optimization.md
git commit -m "profile: optimize fallback and classification calls"
```

커밋과 Push는 사용자가 diff와 PR 본문을 확인한 뒤 직접 수행한다. `.env`, private Live 결과, 독립 검증 원문·정답, 기타 로컬 점검 파일은 add 대상에 포함하지 않는다.

