# Supervisor 검색 연동 개정안 v30 (검색 v4.1)

> **v33 최신 정본:** [Supervisor 안정화 v33](Supervisor_안정화_v33.md). 아래 문서는 개발 이력이다. v33에서는 `backend/agent/profile/`을 수정하지 않으며, 이전 문서의 Profile 본체·DB 서비스 수정 지시는 적용하지 않는다.

> 기준: GitHub main `ec0d0c8f4d4e3dd0558aa23c0d1b4463898f4ee4`, v29 Supervisor. 이 문서는 검색·프로필 연동의 증분 변경 정본이다. 기존 `Supervisor_Developer_Guide.md`의 이력·일반 운영 설명은 보존하고, 충돌하는 검색·프로필 계약은 이 문서가 우선한다. 코드는 기준 원본에 개정을 미리 적용한 완성 파일이다. 운영 v30 배포 완료를 뜻하지 않는다.

## 1. 유지되는 계약

Supervisor는 Reason/Tools/Plan/Finalize 내부 흐름, 조건부 Profile/Memory, 최대 12 작업·3 시나리오, 상위 Validator/Dispatcher/Collector, 실행 ID, 의존성, 재계획/검수 한도, 승인 경계를 그대로 유지한다. 실행 ID `product`, `policy`, `fund` 변경 없음. 에이전트 내부에서 다른 에이전트를 직접 호출하지 않는다. MainState 최상위 20개 Key 유지.

## 2. 변경 파일

| 위치 | 내용 |
|---|---|
| `agent/contracts/search_spec.py` 신규 | 도메인/모드별 명령 스키마, 범위·연산자·단위·대상·선행참조 검증 |
| `supervisor/contracts.py` | TaskDraft에 search_spec; 정규화 및 계획 서명, 공통 facts 제한 |
| `supervisor/llm/adapter.py`, `prompts.py` | 기존 LLM 호출에 구조화 지시 스키마와 영역 분류/후보 예산 지침 추가 |
| `supervisor/candidate_budget.py` | 목적별 배정, facts 0, fact_limit, Dispatcher/Collector 검증 |
| `supervisor/nodes/reason.py` | 서버 fact_limit을 모델 계획 입력에서 제외 |
| `supervisor/tools/profile_fields.py` | 보유/대출/수혜 공용 필드 확장, 상세 목록 overlay 금지 |
| `supervisor/tools/profile_inspection.py` | 인증 조회 baseline 재사용, 이미 로드된 계약의 제한된 인증 확인 |
| `supervisor/tools/scenarios.py`, `liability_scenarios.py` | 가상 대출 유지/상환/신규 차입 및 실제 참조 검증 |
| `workflow.py` | 가상 대출 행동 및 기준 참조 View 전달. 기존 search_agent_input/Collector 경로 활용 |

`profile_db_service.py`, Profile Agent의 등록/실제 저장과 인증된 API 런타임, Fund/Evidence의 상세 활용 코드는 담당자 협의 범위로 직접 변경하지 않는다.

## 3. 작업 계획

Supervisor는 기존 submit_plan 한 번으로 `objective`와 `search_spec`을 작성한다. `product`/`policy`에만 필수. `fund`에는 금지. 실제 DB 쿼리/개인값을 생성하지 않는다. 상태/실행 ID/후보 상한은 서버 소유.

```json
{"tasks":[
 {"task_id":"loan","agent":"product","objective":"전세대출 공시 평균금리 조사","scenario_id":null,"depends_on":[],"search_spec":{"mode":"recommendations","product_types":["loan"],"sort":[{"field":"average_rate","direction":"asc"}]}},
 {"task_id":"save","agent":"product","objective":"12개월 기본금리 높은 적금 조사","scenario_id":null,"depends_on":[],"search_spec":{"mode":"recommendations","product_types":["savings"],"filters":[{"field":"term_months","op":"eq","value":12}],"sort":[{"field":"base_rate","direction":"desc"}]}},
 {"task_id":"policy","agent":"policy","objective":"청년 저축 지원 정책 조사","scenario_id":null,"depends_on":[],"search_spec":{"mode":"recommendations","semantic_query":"청년 자산형성 정부 매칭 저축 지원","review_focus":["정부 기여금","지급시점","중복수혜"]}},
 {"task_id":"fund","agent":"fund","objective":"필요한 대출 부담과 저축 계획을 공통 기간에 비교","scenario_id":null,"depends_on":["loan","save","policy"]}
]}
```

서버는 위 계획의 product 3+3, policy 3을 배정한다. 명시 조건 필수, 기본 정렬은 Agent에 맡기되 사용자 요청이 없으면 반복 기재하지 않는다. 기존 3% 계약과 비교할 때 `value_ref`의 계약 ID 및 금리 필드를 사용. 선행 결과는 `depends_on`의 현재 facts에서만 해석한다. 이미 등록되지 않은 계약을 실제 ID라고 주장하지 않는다.

정책 출처 청년 적금은 Policy의 대상. 일반 적금과 정부 지원형의 포괄 비교는 Product+Policy; 금리 중심 비교는 Product; 정부 기여금 중심은 Policy. 필요할 때만 Fund를 배정한다. 실제 금리/기여금/수혜 조건이 미확정이면 조건부로 계산.

## 4. 후보 예산

추천 목적 1개=task_id 1개=후보군 1개. 동일 Agent를 여러 task에서 병렬 사용할 수 있다. 대출과 적금은 반드시 서로 다른 목적. 예금 또는 적금 중 하나의 저축 대안을 찾으면 통합 가능. 후보를 시나리오로 보지 않는다.

- 추천/mixed 작업별 1~3, 전체 계획 product 6 및 policy 6. requested_limit은 1~3 선택. 목적마다 1개씩 먼저 할당, task_id 순으로 라운드로빈, 요청 cap/전체 상한에서 종료. 7개 이상 추천 목적은 계획 반려/간소화. 후보는 부족하면 채우지 않는다.
- facts는 `candidate_limit=0`, `fact_limit={max_targets:10,max_records:30}`. mixed는 별도 facts 한도도 받음. Fund에는 검색 상한 없음.
- 분기가 있을 때 공통 검색은 facts에 한해 기존 두 소비 분기 검증을 유지. 공통 추천은 이번 구현에서 금지. 독립 분기마다 후보 슬롯을 고정 2/3으로 배정하는 이전 방식 폐지.
- 원문/후보 풀 10개, Policy 벡터 내부 50→100은 검색기 계약. LLM 검토 최대 작업당 1회, facts는 0.

## 5. 프로필/시나리오 연결

`holdings`, `liabilities`, `policy_benefits`는 금융 프로필의 선택 상세 목록. 실제 DB에 해당 데이터가 등록되어 있는지 확인하고 인증된 조회 포트로 읽어야 한다. 새 상세 스키마를 Supervisor의 공용 validator에 추가하되 대표값 overlay로 목록을 덮어쓰지 못한다. 실제 계약 참조 `holding_ref`, `liability_ref`는 사용자 소유 고유 ID이며 공시 `product_ref`와 구분. 개인 데이터 정본 PostgreSQL 서비스, 공개 카탈로그 Neo4j.

계약 비교에는 `baseline_ref`가 필요하다. 이번 patch는 명시 inspect 시 이미 로드된 계약도 한 번 인증 확인하고 유효한 이전 조회 참조를 재사용한다. 실제 baseline 생성/버전 고정/저장 승인 서비스는 Profile 담당자가 제공해야 한다. 포트가 참조를 반환하지 않으면 가짜 참조를 생성하지 않는다. 기존 가상 `holding_actions` 유지; 대출 `liability_actions`는 keep/repay/borrow 추가. keep/repay는 검증된 active ID, repay는 amount_krw 또는 repay_all=true, borrow는 새 가상 대상. 실제 거래·저장 호출 금지.

## 6. Dispatcher/Collector 및 재계획

`normalize_plan`이 search_spec을 보존하고 서명에 포함한다. 조건·모드·대상 변경 시 새 revision으로 결과 무효화. Dispatcher의 `search_agent_input`이 서버가 검증한 spec과 한도를 authoritative payload로 주입한다. AgentBinding은 기존 View 작성만 담당한다. Collector는 현재 run/revision/scenario에 맞는 결과를 수락하고 모드·후보/사실 상한·식별자·상태를 재검증한다. 미확인/미발견과 실행 실패는 구별한다. 구 체크포인트의 search_spec 없는 계획은 그대로 실행하지 말고 새 계획으로 생성한다. 기존 mock fixture도 새 task 계약으로 수정할 필요가 있다.

## 7. 적용 및 연동

압축파일의 `backend/`와 `docs/`를 기존 저장소 루트에 덧어쓴다. 원본은 main `ec0d0c8` 기준이며, 다른 팀원의 로컬 수정과 충돌할 수 있으므로 기존 작업은 보존한 뒤 반영한다. 별도 설치 도구나 테스트 모음은 제공하지 않는다. 기존 Supervisor 평가 질문/fixture의 검색 작업에 search_spec을 반영해야 한다. 실제 검색기/LLM 구현은 v4.3에 추가했으며 실 DB·Profile DB·LLM·LangGraph 통합 실행은 운영 환경에서 확인한다.

**v4.2 본체 연결:** `financial_product_agent/financial_product_agent_main.py`의 `build_financial_product_binding`, `policy_agent/policy_agent_main.py`의 `build_policy_binding`을 `product`, `policy`에 등록한다. 공통 `build_search_bindings`는 이 두 함수를 조합한다. Supervisor 본체 파일명과 실행/후보 계약은 변경하지 않는다. 개발용 질문 콘솔은 상위 그래프 없이도 동작한다. v4.3은 runtime.py에 두 검색 Agent를 기본 등록한다.

**v4.3 실제 연결:** `runtime.py`가 실제 product/policy Binding을 등록한다. 환경변수는 기존 backend/.env에서 읽으며 검색 Agent의 DB/LLM 호출은 작업 실행 시 시작한다. Supervisor prompt에 최고 공시금리/기본금리 및 대출 범위 지시를 구체화했다. MainState/실행 식별자/검색 예산은 v4.2와 동일하다. 아직 Fund, 인증 Profile DB, Evidence 및 최종 답변 노드의 실제 연동은 별도 개발 범위이다.
