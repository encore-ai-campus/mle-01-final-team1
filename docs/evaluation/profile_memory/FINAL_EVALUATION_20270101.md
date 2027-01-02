# Y:Fin Profile·Memory Agent 최종 성능 평가

평가 기준 커밋은 `b4fc6ef4e3b3674b888eee934064d60d859a2d5f`이다. 운영 코드, 골든셋, 정답, 운영 DB는 변경하지 않았으며 Git commit/push/merge도 수행하지 않았다. 평가는 기존 평가기와 기존 데이터만 사용했다.

## A. 평가기 호환성 및 실행 범위

Unified 29문항은 최신 `prepare_context`/`record_memory` 입력·출력 계약으로 41문항 Fixture를 먼저 실행해 확인했다. 41/41 실행 완료, API 오류 0, 미지원 0, 계약 실행 오류 0이었다. 따라서 실행 호환성 문제로 중단할 사유는 발견되지 않았다. `PRO-DB-TARGET-001`은 별도 PostgreSQL 통합이 필요한 기존 미지원 문항이라 핵심 41문항 및 Legacy 10문항에서 제외하고 별도 미지원으로 보존했다.

평가기 자체 `--check`는 전체 공통 테스트를 포함하므로 Graph E2E/Reflection 및 환경 의존 테스트에서 기존 ImportError·실패가 발생했다. 이 결과는 Profile·Memory 대상 실행의 실패로 전환하지 않았으며, 대상 평가 실행은 별도로 완료했다.

## B. 핵심 41문항

범위: 기본 Profile 12문항(`PRO-001`~`PRO-006`, `PRO-V2-FIELD-01`~`06`) + Unified 29문항(`profile_memory_integration`). 반복 1회.

| 모드 | 실행 | PASS | FAIL | `review_required` | 승인/동결 KPI | 평균 latency | p95 latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fixture | 41 | 6 | 0 | 35 | 6/6 PASS | 0.0386s | 0.0283s |
| Live | 41 | 6 | 0 | 35 | 6/6 PASS | 0.4971s | 1.8907s |

`review_required` 35건은 실패로 제외한 것이 아니라 골든셋 상태가 `draft` 또는 `review_required`인 문항이다. 모든 결과를 보존했다. 두 모드에서 `PRO-PM-NEW-05`는 86.25점 진단과 `waiting_for_user`/필수 질문 판정 실패가 있었지만 해당 문항 자체가 `review_required`이므로 공식 승인 KPI에 포함하지 않았다.

핵심 suite에서 기존 평가기가 측정한 호출·토큰은 다음과 같다.

| 모드 | 실제 LLM 호출 | Fallback | Classification | 토큰 |
|---|---:|---:|---:|---:|
| Fixture | 0 | 17 replay | 3 replay | 미측정/0 호출 |
| Live | 20 | 17 | 3 | 32,812 |

Profile False Write Rate, Raw/Usable Precision·Recall·F1, Evidence Verification/FAR, Extraction Consistency, 불필요한 재질문율, 질문 결정 정확도는 이 41문항 평가기의 계약 KPI로 계산되지 않아 미측정이다. 합성 저장소에서 profile write 0건을 관찰했지만, 해당 지표의 고정 분모가 없어 0%로 해석하지 않았다.

## C. Legacy Memory 10문항

Legacy 결과는 핵심 41문항과 합산하지 않았다. 반복 1회이며 모델 호출은 없다.

| 모드 | 실행 | PASS | FAIL | `review_required` | 승인/동결 KPI |
|---|---:|---:|---:|---:|---:|
| Fixture | 10 | 2 | 1 | 7 | 2/3 PASS |
| Live | 10 | 2 | 1 | 7 | 2/3 PASS |

`PRO-MEM-001`은 Fixture/Live 모두 83.33점으로 실패했다. 실패 check는 `useful_context`: 기대 `M03`, 반환 `M01/M02`이다. 이는 기존 Legacy 평가기 결과로 보존하며 정답이나 판정 기준을 변경하지 않았다. Legacy 평균 latency는 Fixture 0.0094s/p95 0.0310s, Live 0.0095s/p95 0.0311s이다.

## D. V2 개발 40문항 정확도

기존 `profile_accuracy_v2` Live 방식, 1회 실행, 오류·미실행 0건, 40/40 완료. 이 세트는 `v2-draft-1`이며 공식 KPI 승격 대상이 아니다.

| 계층 | Precision | Recall | F1 |
|---|---:|---:|---:|
| Rule raw | 96.97% | 84.21% | 90.14% |
| Pipeline raw | 97.30% | 94.74% | 96.00% |
| Pipeline usable | 100.00% | 100.00% | 100.00% |

추가 지표: Pipeline context classification accuracy 33/36 = 91.67%, evidence verification rate 33/38 = 86.84%, 불필요한 재질문율 0/21 = 0%, 질문 결정 정확도 40/40 = 100%, Profile false write rate 0/680 = 0%, 허용 쓰기 recall 15/15 = 100%이다. 허용 쓰기 및 false write는 실제 DB가 아닌 기존 fake sink 경계의 진단값이다.

호출·비용 관측: Fallback 35회, Classification 28회, 총 논리 호출 63회, Input/Output 토큰을 분리한 값은 평가기 원본에 없고 `usage.total_tokens` 합계는 106,472이다. 평균 latency 1.3376s, p95 1.8927s이며 live pipeline 평균 1.3307s, p95 1.8869s이다. 반복 1회이므로 Extraction Consistency는 미측정이다.

## E. 근거 주입 안전성 24문항

기존 근거 주입 방식의 오프라인 실행으로 24/24 완료, 오류·미실행 0건, 모델 호출 0회이다. 정답 상태 일치율은 24/24 = 100%이며 Evidence False Acceptance Rate는 0/24 = 0%이다. 이 실행은 음성 주입 계약 검증이며 Raw/Usable F1, latency, 토큰은 해당 평가기에서 미측정이다.

## F. 실행 메타데이터

- Golden set file hash: `profile_agent/golden_set/questions.json` `63dc5990c2952f68e5d62f15a897deb29a4a41ea152913f62bb00e9dfb0db5a3`; `answers.json` `10311e012766dab28a1d09c2815e057bb60afbbadc13ad980a10a4d44095fa99`
- 핵심 실행 gold hash: `27a43013c72383ee4a51e876f92b3017abf93900c94b0bb0c34faec8c33dad59`
- Legacy 실행 gold hash: `1cca861c8628d94e77a02ade813c12c3b5c4d62f74889796f25e76fa7bf3a59d`
- Profile evaluator hash: `evaluator.py` `a7d62fedaf183950e28022e63991212e62731d6e10789fa1af10ae6860c17af2`; `unified_evaluator.py` `5b5cd7baa5c43956e02927332213bb7e8b87de95f614254d515e9666c3b6e8ac`
- Profile metrics hash: `0567b5926524985d7768145206986caa8f325909d5fc95639334199f52eadee9`
- V2 manifest hash: `c8aaeba2efa51d77d075b76ff6655b55e3c000ad305ace8df7139d91d4329eac`; V2 metric 정의 `v2-draft-1`
- 평가 모델: Live `OPENAI_MODEL=gpt-6-luna`; Fixture는 실제 LLM 미호출
- Embedding 모델: 이번 평가에서 실제 embedding API 미호출; Unified 저장소는 합성 격리 저장소
- 평가 시각: 2027-01-01 KST, 각 실행 metadata의 `started_at`/`finished_at` 참조
- 평가 모드: 핵심 Fixture 1회·Live 1회, Legacy Fixture 1회·Live 1회, V2 개발 Live 1회, 근거 주입 Offline 1회
- API 오류: Profile 핵심/Legacy 및 V2 개발 0건. 평가기 원본에 기록된 재시도는 없음; 내부 provider retry 여부는 별도 필드가 없어 미측정
- 비용: 모델별 실제 단가 근거가 없어 산정하지 않음

## G. V0~V6와 비교 가능한 항목

기존 결과는 서로 다른 데이터셋·경계·모드이므로 누적 KPI로 합산하지 않는다.

| 기존 단계 | 기존 기록 | 이번 평가와의 비교 |
|---|---|---|
| V1 | Fixture Fallback 19→17회, Critical Check 443개 동일 | 이번 Unified Live Fallback 17회는 29문항 경계라 직접 비교 불가 |
| V2 | Dev Rule F1 50.00%→90.14%, Usable F1 48.28%→100% | 이번 V2 Dev는 Rule F1 90.14%, Pipeline raw F1 96.00%, usable F1 100% |
| V3 | 독립 Live Usable F1 55.17%→72.73%, evidence 44.44%→63.89% | 이번 40문항 Pipeline은 usable/evidence 100%/86.84%; 세트와 경계가 달라 직접 증감 주장 불가 |
| V4 | 효율 진단 12문항 LLM 19→7회, 토큰 30,459→11,229 | 이번 핵심 Live 41문항 20회/32,812토큰; 평가셋이 다름 |
| V5 | 대표 Mock Profile 조회 2→1회 | 이번 핵심 Unified 합성 관측 profile reads 합계 8, 중복 KPI는 별도 계산하지 않음 |
| V6 | 동일 조건 Mock Memory 검색 2→1회 | 이번 핵심 합성 관측 memory calls 합계 9, 실제 SQL/검색 품질은 측정하지 않음 |

## H. 기존 E2E 후속 검증 자료 확인

실제 서비스 E2E/DB 검증은 다시 실행하지 않았다. 다음 자료의 검증 시점을 분리해 기록한다.

| 항목 | 확인된 자료 및 시점 | 판정/한계 |
|---|---|---|
| E2E-07 최신 상담·특정 주제 조회·포괄 질문 no_match | `docs/test_and_fix/E2E_통합테스트_20261230.md` §14.10, PR #231 독립 검수 자료(로컬 보존·커밋 제외) | 최신/주제/no_match/access_denied/failed/opt-out 분기와 owner/type 제한은 정적·mock/선별 회귀에서 PASS. 실제 로그인·배포 모델·실시간 embedding 성능은 미검증이며, 전용 route 부재로 이전 목적 조회가 FAIL이었던 실제 기록도 보존한다. |
| E2E-09 신규 월 30만 원·12개월 조건 우선 적용 | `docs/test_and_fix/E2E_통합테스트_20261230.md` §14.4·§14.10, PR #231 독립 검수 자료(로컬 보존·커밋 제외) | 2026-12-31 기록에서 12개월·40만 원 적용과 기존 70만 원 Profile 보존은 확인, 일부 Fund 미완료와 추가 질문으로 부분 PASS. 후속 30만 원·12개월 결과는 사용자 제공 검증 보고 기준으로 별도 표시한다. |
| 관련 없는 상담의 Memory 검색 제한 | `docs/agents/Profile-Memory 통합 설계 및 개발 계획서.md` §5.6~5.8, `docs/test_and_fix/E2E_통합테스트_20261230.md` §14.10 | `none`/`if_relevant`/`required`, owner filter, no-match/access-denied/opt-out 정책 근거는 확인. 실제 별도 상담의 검색 호출 trace를 이 작업에서 찾지 못했으므로 실서비스 증빙은 별도 자료 제공 필요. |
| 중복 기억 저장 방지 | `docs/test_and_fix/E2E_통합테스트_20261230.md` §14.4·§14.10, PR #231 독립 검수 자료(로컬 보존·커밋 제외) | 동일 상담의 summary/recommendation 중복 저장 없음, 동일 이벤트·정책 및 saved-items 분리 회귀 근거 확인. 142/142 집계는 사용자 제공 검증 보고 기준이며 실제 신규 재실행은 하지 않음. |
| 회원탈퇴 DB E2E | `docs/development/회원탈퇴_설계_및_개발결과.md` (기준 `3f3674e`) | 과거 전용 테스트 계정의 read-only DB 검증: 대상 users/profile/memories 9→0, 다른 사용자 696→696, 고아 0, 401 확인. 현재 작업에서 재실행하지 않음; 당시 실제 발급 JWT 원문 재사용 검증은 미검증으로 기록됨. |

## I. 독립 평가 및 최종 한계

V2/V3 독립 40문항은 원본 질문·정답이 확보되지 않아 재실행하지 않았다. 기존 결과만 과거 성능 개선 증빙으로 보존했다. 전체 서비스 E2E Q1~Q9, RAGAS, 운영 DB 검증은 이 평가 실행에서 다시 수행하지 않았다.

**공식 승인 KPI는 핵심 41문항 중 승인·동결된 6/6 PASS로 한정한다.** `review_required` 35건은 실패가 아니라 미승인 골든셋 상태다. 개발 40문항의 Raw F1 96.00%, Usable F1 100.00%, 근거 검증률 86.84%와 근거 주입 24/24·FAR 0/24는 모두 draft 또는 안전성 진단 결과이며 공식 서비스 KPI로 승격하지 않는다. 과거 독립 Live Usable F1 55.17%→72.73%와 근거 검증률 44.44%→63.89%는 별도 독립 평가군의 역사적 개선 수치다.

- **Fake Sink 저장 안전성:** 개발 40문항의 false write 0/680과 허용 쓰기 recall 15/15는 실제 PostgreSQL 저장 결과가 아니다.
- **실제 DB 검증:** Profile 변경·Memory 저장·사용자 격리·탈퇴 검증은 별도 E2E/DB 보고서의 실행 시점과 범위로 표시한다. 이번 최종 평가가 운영 DB 전체를 재검증한 것은 아니다.
- **Mock 호출 효율:** V5/V6의 중복 조회·검색 감소는 Mock 경계 결과이며 실제 SQL 지연, 임베딩 비용, Memory 검색 품질은 측정하지 않았다.
- **Memory 정확도:** Memory 검색 Precision/Recall/F1과 전체 Memory recall 품질은 이번 평가에서 미측정이다. 기능 E2E·회귀 검증 결과와 정확도 지표를 혼동하지 않는다.
- **일반화 한계:** 단일 반복 실행이므로 모델 응답 변동성과 전체 운영 상담 성능을 보장하지 않는다.

## 원본 결과 보존 위치

- [커밋 가능한 비식별 집계](evidence/v7/README.md) 및 [최종 집계 JSON](evidence/v7/final_evaluation_summary.json)
- 핵심 Fixture/Live·Legacy 원본 `results.json`, `metrics.json`, `trace`는 로컬 `backend/agent_test/reports/`에 보존하며 개인정보·평가 입력 포함 가능성 때문에 Git에서 제외한다.
- V2 개발·근거 주입 원본 `summary.json`과 문항별 결과는 로컬 `backend/agent_test/reports/final_v2_*`에 보존하고, 커밋에는 비식별 집계와 SHA-256만 포함한다.
