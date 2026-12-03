# 상담 시스템 개편 Phase 3-A / 3-B

- 기준: `main` commit `dd2561c51a0c553b54e50b65c1830eae092f8545` (PR #55, Phase 2 병합).
- 적용: 저장소 루트에 `backend/`, `docs/`를 복사하여 덮어쓴다. Phase 1/2를 다시 적용하지 않는다.
- 의존성: 기존 Python, SQLAlchemy, PostgreSQL, LangGraph 환경 사용. 신규 환경변수, 마이그레이션, 프런트 변경 없음.
- 설계 기준: 2026-12-03 상담 실패 분석 v2의 §5.4.1, §5.5~5.7, W4/W5-6/W6/W2-A6~10/W7. 본 구현은 호환성을 우선한 제한적 Phase 3이며 전체 계획의 운영 검증 완료를 의미하지 않는다.

## 1. Phase 3-A: 검수된 부분 계산과 응답 품질

### 1.1 실행/검수 경계

1. Dispatcher는 기존처럼 직접 필수 의존성만 전달한다. 후보/시나리오별 독립 작업은 유지한다.
2. Collector 직전에 현재 revision/run/scenario의 유일한 terminal Fund envelope를 검사한다. `needs_input` 또는 `failed` 안에서 성공 alias와 미완료 alias가 섞여 있고, 완료 계산의 표시용 데이터 및 근거가 정합한 경우만 성공 subset을 투영한다.
3. 원본 `fund.v3`의 성공 calculations, calculation_evidence, metrics/series/goal_results/asset_snapshots를 유지한다. 신규 계산이나 숫자 보정 없음. 실패 alias와 누락 필드는 `partial_calculation`으로 구분한다. 원본의 실패 상태도 기록한다.
4. 기존 Evidence `fund_issues` 사전검사 후 Collector에 전달한다. 정상 Evidence 및 Reflection replay와 의미 검수도 여전히 통과해야 한다. 검수 실패 결과는 최종 답변에 채택하지 않는다.
5. 호환성을 위해 task status enum은 변경하지 않는다. 성공 subset의 envelope는 `completed`이지만 `partial_calculation.scope=terminal_display_only`로 명시하며 downstream 필수 입력으로 사용하지 않는다. 다른 작업이 의존하는 Fund를 투영하지 않는다. 독립 작업끼리 참조를 섞지 않는다.
6. Final Advice 및 Output Guard는 기존 검증된 참조를 다시 해석한다. Renderer는 성공 계산을 표시하고 누락 항목을 별도로 반환한다. 상담의 실행 완료 여부와 검증 통과 여부는 별개다.

### 1.2 조건별 적격성

검색 hit의 원본 `review_text`와 정확히 일치하는 속성에만 field-specific evidence ref를 연결한다. 조회를 추가하지 않는다. 잘린 원문이나 원본이 불명확한 조건은 확인 완료로 승격하지 않는다.

`condition_assessment`는 다음 상태를 구분한다.

- `no_restriction`: 원문에 명시된 가입대상 제한 없음. 해당 항목만 의미한다.
- `no_preferential_condition`: 명시된 별도 우대조건 없음. 실제 적용금리와 다르다.
- `satisfied`, `not_satisfied`: 기존의 구조화 검증 결과에 근거한 개별 항목 판정.
- `not_disclosed`, `needs_check`, `source_unresolved`, `ambiguous`: 공시 누락, 확인 필요, 출처 미연결, 충돌 또는 모호함.
- `availability_status`: 모집/판매 상태를 별도 표시.
- `actual_rate_status`: 실제 계약금리는 공개 공시로 확인할 수 없다.

기존 후보 필터 및 전체 eligibility status를 임의로 변경하지 않는다. 복합 가족 조건·1인 1계좌·AND/OR 우대요건의 완전한 규칙 엔진은 아직 범위 밖이다.

### 1.3 응답 계약(기존 필드 유지, 추가 필드만)

| 위치 | 추가 필드 | 설명 |
|---|---|---|
| `response` | `objective_coverage` | `coverage.v1`: 구조적 검수/참조 충족 상태, task/scenario/goal별 상태와 사유 |
| `response.dashboard` | `objective_coverage` | 동일 데이터 |
| `response.dashboard` | `verified_comparison_view` | 검증된 계산 그룹과 후보별 동조건 지표 참조 |
| `response.candidate_cards[]` | `condition_assessment`, `dashboard_calculation_ids` | 조건별 원문 판정 및 계산 연결 |
| `response.dashboard.candidate_catalog[]` | 동일 | 기존 카드/시각화 연동 |

`objective_coverage.status`는 `covered`, `partial`, `not_applicable`이다. 개별 작업은 `covered`, `partial`, `unavailable`을 사용한다. 실제 질문의 모든 의미가 충족되었다는 보증은 아니다. 검수된 작업이 있어도 검색 `no_match/partial`, 미완료 alias, 미충족 목표 ref가 있으면 `partial`로 반환하고 본문에 한계를 추가한다. 기존 `validation=passed` 의미를 변경하지 않는다.

부분 비교는 `verified_comparison_view.groups`에 계산 ID 및 metric ID를 그대로 연결한다. `candidate_metric_rows`는 같은 시나리오, 계산 종류, 기준일, 금액, 계약 기간, 납입 시점, 세전/세후 기준 및 세율 조건을 만족하는 만기/이자 지표를 별도 묶는다. 누락된 값은 생성하지 않고 기존 검증된 dashboard metric을 참조한다. `winner=null`이며 우열이나 손익분기를 신규 계산하지 않는다. 기존 `comparisons`의 완전 비교 검증은 완화하지 않는다. 복합 전략 간 이종 도구 비교, 필수 지표별 의미 coverage/모든 누락 cell의 null 표현은 추가 작업이다.

## 2. Phase 3-B: 상담과 프로필 등록 제안 분리

### 2.1 실제 사용자 진술에서만 생성

1. Phase 2의 `reported_contracts_v2`와 현재 실제 사용자 원문/turn/digest를 다시 검증한다. 가상·예정·다른 사람의 계약은 제외한다.
2. 단일 명확한 이름 및 현재 가입·납입·수혜·상환 진술을 확인하고, 인증 Profile 읽기가 성공했으며 동일 기록이 없는 경우만 검토한다. 불확실한 목록(NULL), 모호한 이름, 기존 동일/유사 계약, 충돌은 신규 등록 제안 금지.
3. 실제 사용자 진술에 근거한 최소 필드만 보존한다. 공개 카탈로그 ID는 정확한 명칭과 원본 fact의 식별 참조가 일치할 때만 보조 연결한다. 공시 금리, 가입 시점, 잔액, 실제 정책 수령액을 개인 계약으로 복사하지 않는다. 추정/파생 금액도 자동 저장하지 않는다.
4. 상담 답변 검증 및 session commit 후 인증 read port의 버전 스냅샷을 읽어 `expected_version`을 봉인한다. 시간 예산 부족/조회 실패 시 제안을 생략한다. 제안 자체는 DB 변경 요청 등록이 아니다.
5. 세션의 별도 optional inbox에 최대 8개, TTL 900초로 저장한다. 기존 continuation, pending_input, financial_profile_changes에는 넣지 않는다. 따라서 사용자가 무시하거나 거절해도 새 상담 질문을 처리할 수 있다.

### 2.2 API 예시(설명용, ID/버전은 서버가 생성)

`POST /api/chat`의 검증된 정상 또는 부분 상담 응답:

```json
{
  "status": "completed",
  "profile_registration_suggestions": [
    {
      "suggestion_ref": "suggestion_<32 hex>",
      "change_id": "suggestion_<32 hex>",
      "field": "holdings",
      "record_type": "holdings",
      "operation": "create",
      "status": "suggested",
      "match_status": "new_record",
      "expected_version": 3,
      "proposed_value": {"product_type":"savings","product_name":"푸른 적금","status":"active","monthly_contribution_krw":300000},
      "field_source_refs": {"monthly_contribution_krw":{"source":"user_reported","turn_id":"turn_example","quote":"30만원"}},
      "missing_fields": ["opened_at","maturity_date","annual_rate_pct","balance_krw"],
      "catalog_link_status":"unlinked",
      "requires_user_confirmation":true,
      "blocking":false
    }
  ]
}
```

위 예시의 `field_source_refs`는 한 항목만 표시했다. 실제 반환은 저장 대상 전 필드의 출처를 포함한다. 동일 목록이 `response.profile_registration_suggestions`에도 제공된다. 기존 소득 변경 승인 필드 및 API는 보존한다.

사용자가 해당 제안을 확인한 뒤 기존 `POST /api/chat/approval`로 요청한다.

```json
{"consultation_id":"consultation_<32 hex>","change_id":"suggestion_<32 hex>","action":"approve"}
```

거절은 `action=reject`. 등록 전 거절에는 DB 변경 요청을 쓰지 않는다. 브라우저가 record payload, owner, expected_version, 개인 기록 ID를 다시 보내는 방식이 아니다. 제안 ID로 서버가 저장한 값을 찾는다. 승인 시 인증 사용자 및 세션 소유권을 확인하고, DB 트랜잭션에서 `(user_id,source_change_id)` 기준 기존 요청을 먼저 검사한다. 이후 프로필 row 및 버전을 검사하고 단일 레코드 create/update의 병합 결과를 기존 validator로 검사한다. create ID는 서버가 발급한다. 기존 `ProfileApprovalService.approve_change_request`가 승인 이후에만 실제 프로필을 원자적으로 변경한다.

동일 ID·내용 재시도는 기존 요청 및 같은 세션 receipt를 반환한다. 다른 payload, 버전 충돌, 소유권 위반은 실패한다. 최신 버전으로 자동 갱신하지 않는다. API 오류가 이전 상담 결과를 지우지 않는다. 승인 시점의 새 버전은 기존 서비스에서 제공하는 경우만 반환한다. 등록 전 제안은 프로세스/세션 수명에 종속된다. 등록된 DB 요청과 사용자 프로필은 기존 서비스에 저장된다. 다중 worker의 세션 공유 및 재시작 후 제안 복구는 구현하지 않았다.

### 2.3 범위 제한 및 운영 협의

- 자동 제안은 좁은 이름/현재 상태 패턴을 만족하는 신규 계약 create에 한정한다. 적금/예금, 일부 명시 대출 종류, 명시 정책 수혜 진술의 형식은 지원하지만 모든 자연어 표현을 자동 등록하지 않는다.
- update는 인증된 실제 ID가 있는 서버측 부분 patch 등록 adapter에 지원한다. 모호한 기존 계약 수정 제안 자동 생성 및 채팅 UI 노출은 하지 않는다. 기존 프로필 전용 API/화면에서 직접 수정하는 방식 유지.
- 기존 명시적인 소득/목표/프로필 승인 경로는 보존한다. 명시 저장과 상담이 동시에 요청되는 모든 경로의 비차단 전환은 미완료다.
- DB에는 기존 스키마의 레코드만 저장한다. 제안의 필드별 출처는 세션 응답에서 제공하지만 영구 필드 provenance 테이블을 신설하지 않는다. 실제 보유기록은 여전히 금융기관 검증이 아닌 사용자 보고 정보다.
- 본체 Profile Agent, ProfileApprovalService, 기존 DB schema, 프런트 UI는 변경하지 않는다. 실 DB의 unique index/필드 길이/타입/승인 병합 기능 및 프런트가 optional field를 렌더링하는지는 팀원과 확인해야 한다.

## 3. 변경 파일 및 검증

### 교체 파일 8개: 원본 Git blob 해시 대조 완료

| 파일 | 기준 main blob |
|---|---|
| `backend/agent/workflow.py` | `55e5d42f295d0ebf52d5d8c748e802cebe2f07a0` |
| `backend/agent/workflow_control.py` | `7268a3b3b28228e7b75018d882bbcdeaf197023a` |
| `backend/agent/nodes/renderer.py` | `55b39c510aafb2cc8d4c34c593996587aaa348e2` |
| `backend/agent/node_agents/final_advice_agent/agent.py` | `0ea7f364cf4677b32755cd1217508925fa35a457` |
| `backend/agent/node_agents/search/retrieval_phase2.py` | `5fd6893588098a75d470012b23fb160c1c742dce` |
| `backend/api/chat.py` | `80f71f2b88357aa36b3d9106e24bb2b89c9101b7` |
| `backend/agent/consultation_recovery.py` | `bb08fb19a98f799cf2ea1c59a7c1448097e5f8cf` |
| `backend/agent/tests/dev_evaluation/summary_sheet.py` | `26da3f6ba7ffb4d304262904493cf08063b29c03` |

신규 구현: `partial_fund_phase3.py`, `nodes/consultation_presentation_phase3.py`, `profile/contract_registration_phase3.py`, `api/contract_suggestions_phase3.py`. 신규 테스트 4개. 기존 개발 로그의 원본 시트 및 trace CSV 계약 유지, 요약에 coverage/partial 원인 코드 추가. 승인 제안 처리 결과는 기존 API execution에 status/count만 추가하며 영구 approval 이벤트 전체 trace는 아직 추가하지 않는다.

### 수행된 검증

| 범위 | 결과 | 검증 환경 |
|---|---:|---|
| Phase 3 | 46/46 | 단위/fixture 및 SQLAlchemy SQLite 격리 DB 5건 |
| Phase 1 | 33/33 | 기존 pure/fixture 테스트, 변경 모듈 포함 |
| Phase 2 | 46/46 | 기존 fixture 테스트, Neo4j 기반 클래스 및 budget accessor 모의 환경 |

합계 125개 테스트. 이는 계획서 R01~R51의 전체 시나리오 실행 횟수가 아니다. R03/04, R23/24/28, R46~49의 일부 구조적 불변식 및 R51의 로그 연동을 중심으로 구현했다. PostgreSQL 동시 트랜잭션 및 실제 Profile 승인 함수 실행, 실제 LangGraph/LLM/Neo4j/프런트 연동, 모든 R01~R51 테스트는 미검증이다. SQLite 테스트는 신규 registration adapter의 실제 SQL 수행과 기존 테이블 인터페이스 fixture를 사용하며 실제 Profile validator/merge는 fixture로 대체했다. 실제 사용자의 프로필 DB를 변경하지 않았다.

### 적용 후 실행(PowerShell, 저장소 루트)

```powershell
git status --short
cd backend
python -m unittest discover -s tests -p "test_*phase3.py" -v
python -m unittest discover -s tests -p "test_*phase2.py" -v
python -m unittest discover -s tests -p "test_consultation_*phase1.py" -v
cd ..
git diff --check
git diff --stat
```

### 운영 연결 smoke(합성 개발 사용자, 실제 데이터에 쓰기 금지)

- T08형 복합 요청: 기존 적금 유지+신규 후보+해지 정보 미확정. 서로 다른 후보·분기 참조가 섞이지 않는지, 성공 alias의 Evidence/Reflection과 미완료 사유, response/dashboard를 확인한다.
- 검색 결과 없음/실패·LLM 오류 주입: `partial` 또는 안전한 오류 반환, 원본이 없는 계산 수치 0건, 정상 종료/추가 질문 경로 확인.
- 가입조건 제한 없음/미기재/충돌 및 가족/계좌 조건 사례: 조건별 상태와 전체 eligibility를 별개로 확인한다.
- 명시 현재 가입 진술로 등록 제안 생성, 무시하고 다음 질문 수행, 거절 후 동일 요청 재시도: 실제 DB 변경 0건 확인.
- 별도의 격리 합성 프로필에서 명시 승인, 동일 승인 재전송, 타 사용자 ID, 버전 변경과 동시 등록: 단일 레코드만 변경, 승인 전 미변경, 기존 소득 승인·프로필 조회 회귀 확인.
- 응답의 `profile_registration_suggestions` UI 표시 연동과 `objective_coverage`/`verified_comparison_view` 표시 확인. 기존 XLSX/trace/summary CSV를 함께 확인한다.

원격 브랜치 또는 커밋은 만들지 않았다. ZIP은 해당 기준 main을 대상으로 하므로 팀원 변경이 겹치면 덮어쓰기 전 Git diff를 확인한다.
