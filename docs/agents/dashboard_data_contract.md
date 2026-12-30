# 상담 대시보드 데이터 계약 (백엔드 전용)

기준 main: `216d4fbb3f322a3a6b4af06c24b330b65d2e0850` (2026-12-03).

## 적용 범위

- `backend/agent/nodes/dashboard_builder.py`만 기존 실행 코드에서 교체한다. 기존 renderer, LangGraph, Supervisor, Fund, 검색/검수 에이전트, 채팅 API 및 프로필 승인 API는 수정하지 않는다.
- 기존 `workflow_report.response.dashboard` → `POST /api/chat`의 `response.dashboard` 경로를 그대로 쓴다. `schema_version: dashboard.v1` 유지, `presentation_version: 2` 추가.
- 검수 통과한 현재 실행/시나리오/계산의 원본 자료를 사용한다. LLM 호출, 금융 도구 재실행, DB 쓰기, 신규 API, 프런트 변경 및 환경 변수 추가는 없다. 계산이 완료되지 않았거나 유효한 공개 참조가 없는 계산은 수치 대신 제한 안내를 제공한다.
- 이전 `FinPath_Dashboard_Integration.zip`의 프런트 및 승인/DB 기능을 포함하지 않는 대체 패키지다. 이전 패키지를 이미 적용했다면 그 패키지에서 추가한 renderer의 `attach_proposals` 호출 등 변경사항을 먼저 되돌려야 한다. 이 패키지는 기존 변경을 자동으로 삭제하거나 롤백하지 않는다.

## API 반환 경로

| JSON 경로 (`response` 기준) | 의미 |
| --- | --- |
| `candidate_cards` | 기존 최종 답변에 선택된 금융상품/정책 후보 카드. 검색이 요청된 금리 기준으로 정렬한 상품 후보에만 `rank`(1부터)와 `rank_basis`(`{field, direction}`)를 싣는다 |
| `comparisons` | 기존 검증된 상품/시나리오 비교표, 비교 가능성 및 차이 |
| `dashboard.schema_version`, `presentation_version`, `scope` | dashboard.v1, 2, consultation |
| `dashboard.scenarios` | `id`, `label`, `horizon_months` |
| `dashboard.baseline_ref` | 기존 시나리오 비교 기준 참조, 없으면 null |
| `dashboard.metrics` | 모든 검증된 Fund 수치, 단위 및 출처, `selected_for_answer` 표시 |
| `dashboard.series` | `ref`와 원본 `points` 배열: 자산, 대출, 지원금, 목표 배분 및 중도상환 전후 |
| `dashboard.goals` | `ref`, `values`: 목표 금액, 예상액, 부족액, 필요 납입액, 달성 여부 및 달성률 (있는 값만) |
| `dashboard.asset_snapshots` | `ref`, `values`: 평가 종료 시점의 자산 분류/총자산/부채/순자산 |
| `dashboard.roadmap` | `ref`, `values`: 목표별 배정, 기한, 부족액 등 원본 계산값 |
| `dashboard.calculations` | 계산별 ID, 도구, 입력/출력, 가정, 주의사항, 기준값, 상대 일정, 금액 기준, 가능 여부. 후보 계산은 쓴 금리 기준 `rate_basis`(`base_rate`/`max_rate`, 알 수 없으면 null) |
| `dashboard.candidate_catalog` | 검수된 후보 참조 및 공개 표시 정보. 최종 답변 추천 여부를 의미하지 않음 |
| `dashboard.warnings` | 대시보드 참조 구성 오류. 기존 workflow의 partial 판정 유지 |
| `dashboard.limitations`, `limitation_details` | 미완료/제외/유효한 공개 참조 부재 안내 |

## 프런트 구현 시 참조 규칙

1. `calculations[].calculation_id`와 `metrics[].dashboard_calculation_id` 또는 `series/goals/asset_snapshots/roadmap[].ref.dashboard_calculation_id`를 연결한다. 기존 `calculation_id`, `metric_id`, `series_id`는 유지한다. 원래 `metric_id`가 없는 로드맵 파생 지표에만 안정 ID를 부여한다. 계산별·시나리오별 독립적인 결과를 합산하지 않는다.
2. `scenario_id=null`은 공통/단일 계산이지 모든 시나리오의 합계를 의미하지 않는다. `comparisons`가 동일 기준 비교 가능 여부를 판단한다. 서로 다른 상품 금리, 기간, 세전/세후 기준을 임의로 비교하지 않는다.
3. `calculations[].inputs`는 공개 허용 필드만 포함하는 해당 도구의 실제 계산 입력이다. `outputs`는 원본 계산의 공개 스칼라 값과 상태/플래그, 세금 등 null, 중도상환 before/after 요약을 보존한다. `outputs` 내부에는 시계열/로드맵 배열을 중복 넣지 않는다. `assumptions`, `warnings`, `first_cash_deficit`, `amount_basis`, `feasible`, `value_kind`, `as_of`를 함께 표시한다. 가정/추정/계획은 실제 잔액이 아니다.
4. 시계열의 `ref.kind`는 `asset_projection`, `loan_repayment`, `policy_payments`, `goal_allocation`, `loan_repayment_before`, `loan_repayment_after` 등이다. `ref.columns`에는 키와 단위, `ref.time_key`에는 월 키, `ref.point_count`에는 원본 개수가 있다. 보조 시계열의 source.field는 `schedule`, `before.schedule`, `after.schedule`이다. Fund 자체의 `resolve_series()`가 아니라 대시보드 반환된 `points`를 직접 사용한다. 시계열을 생성하지 않는 도구(예·적금 만기 등)는 `metrics` 및 `outputs`에 있는 결과만 사용한다.
5. `calculations[].baseline`은 자산 예측의 0개월 시작값이며 원본 schedule에는 삽입하지 않는다. 총자산-가용자산으로 원본 projection의 기타 자산 시작값을 표현하고, 신규 상품 원금은 해당 모델의 초기값 0이다. 실제 보유상품의 상세 구성이나 실제 계좌 잔액으로 취급하지 않는다. 음수 현금은 계획의 미조달 부족액이다. 음수 금액을 도넛 차트 양수 비중으로 바꾸지 않는다.
6. `events`는 계산 입력에서 도출되는 상대 월 일정이며, 가입·상환·만기·지원·목표 시점 등이다. `within_horizon=false`는 평가 기간 밖의 계획 이벤트이다. 실제 달력 날짜나 정책 신청 마감일을 추정하지 않는다. 입력에 없던 목표 이름/날짜, 지원금/가입 여부, 향후 금리는 만들지 않는다.
7. 후보 참조는 `source_task_id/source_run_id/candidate_id` 형태의 `candidate_catalog[].key`와 계산의 `candidate_refs`를 연결한다. 후보 카탈로그는 계산과 연결되지 않은 검수 후보도 포함할 수 있다. `candidate_cards`를 최종 답변 후보 목록으로 유지하고, 카탈로그 전체를 추천/가입된 상품으로 표시하지 않는다.
8. 숫자/문자열(정확한 Decimal)/boolean/null을 구별한다. null은 미확인/산출 불가이지 0이 아니다. `goals.values`의 생략 필드도 0으로 치환하지 않는다. 금액은 원, 비율은 백분율, 기간은 월 단위이며 기존 metric/series 단위 메타데이터를 우선 사용한다. 기준일과 `value_kind`에 따라 가정값임을 구분한다.
9. 추가 질문/검증 실패 시 기존 API는 `dashboard: null`을 유지한다. 일반 설명에는 빈 배열이 가능하다. `warnings`나 `limitations`가 있으면 표시하고, 빈 시계열로 임의 차트를 만들지 않는다.

## 적용 및 검증

ZIP 내부 `backend`, `docs` 폴더를 프로젝트 루트에 병합한다. 현재 main의 dashboard_builder만 기존 파일 교체 대상이다. 로컬에서 해당 파일에 별도 작업이 있으면 diff를 먼저 확인한다. Git 브랜치, commit, push, DB 변경은 수행하지 않는다.

```powershell
cd backend
uv run pytest tests/test_dashboard_data_contract.py tests/test_consultation_nodes.py
```

제작 환경에서 새 builder의 문법 검사 및 원본 `review_common.obj/rows`와 동일한 함수만 사용한 합성 Resolved 객체 격리 회귀 테스트 8개를 통과했다. 전체 저장소/실제 API/DB/LLM 실행은 검증하지 못했으므로 프로젝트 환경에서 위 기존 통합 테스트 및 실제 채팅 API 응답을 확인한다.

승인, 메인 화면 저장 및 UI는 본 패키지 범위에 없다. 미래 계획을 지속 보관할 경우 별도의 인증된 서버 저장/승인 설계를 적용해야 한다.

## 2026-12-08 확장: 확정 검색 후보의 상세 공시 반환

기준 main: `4e3f6fd7cf62148ad0ae3bf8cafdf0cc3a6213dc`. 위 기존 설계는 유지하고 아래 선택적 필드를 추가한다.

- 검색기의 기존 상세 조회 및 동일 최신 공시의 옵션을 재사용한다. 신규 DB 쿼리, LLM 호출, 검색 조건, 후보 예산, 계산 도구, 프로필 요구사항은 추가하지 않는다. 기존 정책 상세 쿼리에서 공개 필드만 추가 투영한다.
- 검색 판단 이전 내부 `_display_snapshot`은 후보 검증 이후 별도로 분리한다. 최종 선정 후보만 `AgentOutput.data.candidate_display_details[candidate_id]`에 저장한다. 후보의 `key_attributes.rate_options`, `evidence_refs`, 자격 판정, 사실 조회 계약은 바뀌지 않는다. `facts` 단독 조회는 기존 별도 표시 계약을 유지한다.
- `response.dashboard.candidate_catalog[].display_details`: 검수 통과한 현재 task/run/scenario/candidate에 대응하는 `candidate_display.v1`, `basis: catalog_snapshot`, `usage: display_only`. 프런트는 기존 `candidate_cards[].ref`와 정확히 조인한다. 상세 정보는 후보 카탈로그에만 실어 중복 반환을 피한다.
- `fields`, `disclosure_fields`, `all_rate_options[].fields`, `benefits[].fields`는 `field`, `label`, `value`, `status`, 선택적 `unit`, `source_ref`를 가진다. 원본 값이 없으면 `not_listed`, 불명확하거나 유효하지 않으면 `unknown`, 정상 원천값은 `reported`, 길이 제한 시 `truncated`로 표시한다. 기존 `condition_assessment`가 자격·조건 없음 판단의 유일한 권위다. `source_ref`는 정확한 Neo4j 노드 속성 경로이며 독립적인 외부 검증이나 적용금리 확정 의미가 아니다. 기존 계산 근거 목록에 합치지 않는다.
- `all_rate_options`는 같은 선택 공시의 참고 옵션이다. `selected_for_calculation`은 검색 선정 옵션 표시이며, 실제 계산 수행 여부 및 기준은 기존 dashboard.calculations를 확인한다. 대체 옵션으로 계산하지 않는다. 옵션 80개, 지원 항목 20개, 텍스트 4,000자, 문자열 배열 40개/합계 4,000자, 후보당 직렬화 크기 192 KB 상한이 적용되며 생략 수/잘림 상태를 표시한다.
- 원본 전체 노드, 임베딩, 프로필, 비공개 속성, 위험한 URL은 반환하지 않는다. 상세 자료의 누락·불일치·오류는 해당 표시 정보만 제외하고 기존 검색 성공 여부를 바꾸지 않는다. 후속 전문 Agent 입력에서는 표시용 sidecar를 제외하며 Supervisor/Reflection/Final Advice 기존 요약·참조 계약을 유지한다.

검증: `cd backend; uv run pytest tests/test_candidate_display_details.py tests/test_search_agent_stability.py tests/test_dashboard_data_contract.py tests/test_catalog_conditions.py tests/test_candidate_fanout_v37.py tests/test_consultation_nodes.py`. 프런트 `npm run build`로 타입/빌드 검사.
