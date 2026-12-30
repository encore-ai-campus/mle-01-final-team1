# Financial Product Agent — 금융상품 에이전트 v4.1

> 2026-11-30 · 구현 패치 기준. 기존 실행 식별자 `product`, 폴더 `backend/agent/node_agents/financial_product_agent/`. 공용 계약은 [Search_Agents_설계안.md](Search_Agents_설계안.md), [State_설계안_v4.1.md](../architecture/State_설계안_v4.1.md). v4.3에서 실제 읽기 전용 Neo4j 검색기 및 기본 운영 등록을 구현한다.

## 1. 책임과 데이터

- 금융기관 공시의 예금·적금·대출을 조건 기반 검색하고, 필요하면 기존 상품 계약과 해지·상환 사실을 조사한다.
- `FinancialProduct → ProductDisclosure → RateOption`, `Institution`, `ProductType`, `Evidence`를 사용한다. 프로파일 보고서 기준 상품 830개, 공시 830개, 옵션 4,453개. `deposit`, `savings`, `loan`(전세자금대출)만 확인된다. 신용대출/주담대는 도메인 확장 범위이나 현재 카탈로그 지원으로 간주하지 않는다.
- 정책 원본의 청년 적금은 Policy 담당이다. 실제 금융기관 계약도 존재하고 확인될 때만 연계 ID 사용. 정부 기여금을 공시 연이율로 취급하지 않는다.
- Fund의 수익/상환 계산, Profile의 실제 저장, 실제 금융 거래는 수행하지 않는다.

## 2. 구현 파일

| 파일 | 역할 |
|---|---|
| `financial_product_agent/financial_product_agent_main.py` | 실제 Agent 팩토리, LangGraph 연결 팩토리, 단독 실행 진입점 |
| `financial_product_agent/agent.py` | 이전 import 호환 전용 |
| `financial_product_agent/search_conditions.py` | State 기반 금액·목표/검색 지시 변환 |
| `search/bindings.py` | Dispatcher가 선택한 `profile_view` 구성 |
| `agent/contracts/search_spec.py` | Supervisor와 공유하는 명령 스키마/조건 검증 |
| `search/engine.py` | 1회 검색, 검토, 반환 조립 |
| `search/validation.py` | 동일 RateOption 필터·금리 basis 검증, 명시 정렬, 사실/근거 검사 |
| `search/selector.py` | 구조화 LLM 검토. 프로필·명령 재해석과 계산 금지 |

## 3. 입력 및 검색 모드

`AgentInput` 외피 + 서버가 검증한 `search_spec`, `candidate_limit`, facts/mixed에 `fact_limit`. `search_spec` 미등록 과거 작업은 새 Supervisor 계획으로 재생성한다.

```json
{
  "mode": "recommendations",
  "product_types": ["savings"],
  "filters": [
    {"field":"term_months","op":"eq","value":12},
    {"field":"base_rate","op":"gt","value_ref":{"kind":"holding_id","id":"h1","field":"annual_rate_pct"}}
  ],
  "sort": [{"field":"base_rate","direction":"desc"}],
  "review_focus": ["가입 조건", "월 납입 한도", "우대금리"]
}
```

가상 ID 예시. 보유금리 3%가 확인된 프로필이라면 `gt 3.0`을 적용한다. 신규 공시 기본금리와 기존 적용금리를 비교하라는 명시 지시가 있을 때 사용하고, 3%와 같은 금리는 제외한다. 계약 기록이 없으면 partial 및 미확인 경고로 반환한다. 실제 해지 손실과 수익은 Fund가 계산한다.

- `recommendations`: 후보 검색 및 검토; `facts`: 정확한 대상/필드 조회, 후보 0, LLM 생략; `mixed`: 같은 작업 목적의 두 결과. 서로 독립인 추천 목적은 별도 작업.
- 대출과 적금은 한 그룹에 합치지 않는다. 예금/적금이 하나의 대체 저축 목적이면 혼합 타입 허용하되 다른 기간/금리 산정방식의 실제 수익은 Fund에서 비교한다.
- 명시 제약 > 현재 분기 가정 > 실제/일회성 프로필/선행 결과 > 기본값. 지시가 충돌하면 조용히 완화하지 않는다. 현재 구현은 search_spec에 하드 조건을 명확히 넣도록 Supervisor에 요구하며, 가상 행동의 납입액/계약기간은 추가 검토 문맥이다. `horizon_months`를 `term_months`로 자동 변환하지 않는다.

## 4. 프로필 기반 알고리즘

| 목적 | 필요한 값 |
|---|---|
| 예금 | 가용자산, 목표, 필요한 가입조건 |
| 적금 | 가용자산, 세후 월소득·생활비·월 부채상환액, 목표 |
| 대출 | 세전 연소득, 부채/상환액, 직업·무주택, 필요시 월 현금흐름 |
| 기존 계약 비교/조회 | `holding_id` 또는 `liability_id`의 지정 레코드, 계약금리·잔액·기간·참조 |

Profile/Dispatcher가 실제 프로필 → 일회성 supplied → 해당 분기 overrides를 적용. Agent는 Python으로 `profile_view`를 투영하고 원본 State를 변경하지 않는다. 월 잉여 추정치는 세후소득-생활비-부채상환액이며 세 값이 없으면 null. 기존 납입액/비상금 등을 차감하지 않은 추정치를 실제 신규 납입한도로 확정하지 않는다. 출생일은 기준일 만 나이로 변환, 원문은 검토 입력에서 제거한다.

## 5. 실행 순서

1. 구조화 명령/서버 상한 검사, 정확 참조 해석. 사용자의 원래 질문 전체로 검색 조건을 재추출하지 않는다.
2. 기존 searcher에 `SearchRequest`를 1회 전달. `search_criteria`의 명시 filters와 sort, type, profile hints를 조회 전에 적용해야 한다. 검색기 내부에서 고유 product_id 10개를 선정하고 옵션/텍스트/근거 일괄 반환한다.
3. Python 재검증: 도메인/상품 유형/현재 상태/자격, 동일 옵션에서 모든 정량 필터 충족 여부, 근거와 금리 단위·basis. 필수 조건 미확인 또는 위반은 추천에서 제외. 서로 다른 공시/옵션을 섞지 않는다.
4. LLM은 통과 후보 최대 10개를 일괄 검토하여 적합한 ID와 이유, 미확인 조건 및 텍스트 조건의 인용을 반환한다. 모델은 금리·금액·ID·링크를 수정하지 못한다. 구조화 사실 조회는 LLM을 생략한다.
5. Python은 명시 정렬 및 단일 상품 유형의 기본 정렬에 따라 검토 통과 후보를 재정렬하고 서버 상한(0~3)만 선택. 선택 옵션 하나의 `selected_rate_option_id`와 가능한 `disclosure_id`를 보존한다. LLM의 의미적 배제 품질은 별도 평가 대상이다.
6. `data.candidates`, `data.facts`, `data.search_meta` 및 근거/경고 반환. Collector가 유효 실행만 수락한다.

### 금리 기준

| 타입 | 기본 정렬 | basis |
|---|---|---|
| 예금/적금 | 기본금리 desc → 최고금리 desc | `advertised_base_rate`, `advertised_max_rate` |
| 대출 | 신규 대출 평균금리 asc(확인 시) → 공시 범위 상한 asc | `average_new_loans`, `advertised_range` |

명시적으로 최고금리/평균금리 정렬을 요구하면 기본 정렬보다 우선한다.

**금리가 높은 상품 질문(2026-12 결정).** 예금/적금에서 '금리·이자'와 '높은·센·많은'을 함께 묻는 질문(예: "금리 제일 높은 적금", "이자 제일 많은 곳")은 우대조건을 모두 채웠을 때의 최고금리 desc로 순위를 매기고, 최고금리가 같으면 기본금리 desc로 정한다(검색기 `sort_for`가 기본금리 순을 자동으로 덧붙인다). 우대조건을 채우기 어려운지는 순위에 반영하지 않는다. 기본금리를 명시한 질문과 일반 추천은 위 기본 정렬을 따른다. 이렇게 고른 후보는 기본금리 기준과 우대조건 충족 기준으로 만기액을 각각 계산하고(두 금리가 같으면 한 번), 화면 표에는 두 금리와 두 예상 금액을 함께 보이며, 최종 답변은 1위 후보와 정렬 기준을 밝힌다. 대출의 평균/범위는 실제 개인 적용금리가 아니다. 정량 금리 필터/정렬은 `%/year` 단위와 실제 basis가 필요하다. 금리 옵션의 기준/기간을 확인하지 못하면 정밀 비교에서 제외/partial. 고정·변동/상환/적립 유형은 정규화된 실제 값과 비교해야 하며 검색기와 표기 규칙을 합의한다.

## 6. 반환 및 후속 계산

후보에는 기존 `candidate_id`, `product_id`, `product_type`, `rank`, `summary_reason`, `eligibility`, `key_attributes`, `evidence_refs`, availability, 선택 rate option 및 공시 ID, 확인된 URL만 유지한다. `rate_options`는 선정 옵션 하나로 제한한다. `facts`는 대상 `{kind,id}`, field, status, value, unit, source_kind, evidence_ref, 기준일/스냅샷(해당 시). 개인 계약 기록값을 현재 공시로 덮어쓰지 않는다. 이미 State에서 확인된 개인 값은 보수적으로 `user_reported`로 반환하며 계약 상세 서비스의 검증 결과와 충돌하면 `conflicting/null`.

`facts`의 정확한 대상 및 요청 필드 범위, 10개 대상/30개 레코드 상한을 검증한다. 이름만 일치하고 복수 후보가 있으면 확정하지 않는다. 확인되지 않은 해지/상환 규칙은 누락 경고/partial. 추천/사실/범위 없음/오류를 search_meta.outcome으로 구분한다. 금액/금리/원금/이자 계산 및 현금흐름은 Fund에 맡긴다.

## 7. 실행 및 검증

```powershell
cd backend
uv run python -m agent.node_agents.financial_product_agent
```

실제 검색/검토가 v4.3 기본값이다. 모의 결과는 실제 공시가 아니다. 실제 DB/모델 및 전체 그래프 실행은 팀 저장소 적용 후 검증한다.


## 본체와 독립 실행

- 운영 연결용 본체: `financial_product_agent/financial_product_agent_main.py`.
- LangGraph 등록: `build_financial_product_binding(searcher, selector=...)` → `AgentBinding(prepare, invoke)`.
- `build_financial_product_agent(...)`는 운영과 독립 실행에서 공통으로 사용하는 엔진 생성 함수다. `agent.py`는 기존 import 호환 모듈이다.
- VSCode에서 본체 파일 직접 실행, 또는 `backend`에서 `uv run python -m agent.node_agents.financial_product_agent` 실행 시 개발용 터미널이 열린다. 모듈을 import할 때는 입력/DB/API 호출을 시작하지 않는다.
- v4.3 기본값은 실제 Neo4j + 실제 OpenAI 자동 계획/검토다. `--fixture`로 명시적으로 가상 모드를 선택할 수 있으며 `--searcher module:callable` 주입과 `--guided` 수동 계획도 지원한다.
- `needs_input`이면 허용된 프로필 경로의 값을 추가 입력하고 새 run_id로 최대 한 번 재시도한다. 다음 질문은 독립 작업이며 명시적으로 설정한 로컬 테스트 프로필만 재사용한다. 실제 프로필 저장 또는 거래는 수행하지 않는다.

## v4.3 — 실제 검색과 자연어 단독 실행

- 본체 `financial_product_agent_main.py`는 기본 실제 Neo4j 검색기 + OpenAI 검토기를 사용한다. 검색 전 프로필 및 명시 필터 적용은 코드이다.
- `search/neo4j_searcher.py`가 FinancialProduct→ProductType/Institution/ProductDisclosure→RateOption 경로에서 유형별 정형 옵션을 읽는다. 현 카탈로그의 소규모(보고서 4,453개 옵션) 특성상 첫 조회는 유형별 정형 옵션 전체를 한 번 읽고 Python에서 동일 옵션 필터/정렬 및 고유 상품 Top 10을 선정한다. 선택한 상품 원문과 금리 옵션 Evidence만 각각 일괄 조회한다(보통 Neo4j 쿼리 3회, 검색기 1회). 원본이 조회 사이 달라지면 제외하고 partial.
- '금리가 가장 높은 적금'은 기본금리를 지정하지 않은 경우 최고 공시금리 정렬(`max_rate desc`)로 계획한다. 최고금리는 실제 적용금리가 아니며 공시 종료일 누락은 판매 미확인으로 남긴다. 대출은 현재 전세자금대출만 지원한다. 신용/주택담보 등은 `unsupported_scope`로 구분한다.
- `base_rate/max_rate/min_rate/average_rate`의 정확한 기준과 동일 `RateOption`을 유지한다. 적재 시 Evidence가 없는 `term_months` 등은 실제 노드 속성 참조 `neo4j:RateOption:<URL-encoded-id>#term_months`로 명시한다. Evidence 소비자는 이 두 형식을 구분해서 조회해야 한다.
- 개인 계약의 해지 조건/상환 특약은 공개 공시로 보장하지 않는다. 실제 적재되지 않은 항목은 partial/누락으로 반환한다. 상품명 사실 조회는 정확 일치만, 다중 일치는 확정하지 않는다.
- 백엔드 `.env`의 `NEO4J_URI`, `NEO4J_USERNAME`(또는 `NEO4J_USER`), `NEO4J_PASSWORD`, 선택 `NEO4J_DATABASE`, `OPENAI_API_KEY`, `SEARCH_AGENT_MODEL` 또는 `OPENAI_MODEL` 사용. `neo4j`, `python-dotenv`는 기존 의존성. 설정 및 DB 실패 시 가상 결과로 대체하지 않는다.
- `cd backend; uv run python -m agent.node_agents.financial_product_agent` 또는 본체 파일 직접 실행. 질문 입력 즉시 계획 LLM 1회→실제 검색→최대 검토 LLM 1회/작업, 결과 요약. 최대 2개 독립 검색 목적을 한 콘솔 계획에서 분리한다. 운영 Supervisor가 호출하면 이미 작성된 search_spec 사용(계획 LLM 추가 없음).
- `:json` 마지막 반환 전체, `:set`/`:profile`/`:clear` 임시 프로필, `:guided` 다음 질문 수동 설정, `:quit` 종료. `--fixture`만 가상 모드, `--guided` 실제 DB 수동 계획. 실제 호출 비용 발생. 개인 저장/거래 없음.
- v4.3 검증은 로컬 모의 DB 행/API 응답 및 회귀 테스트까지; 실제 서버와 실제 모델 평가는 사용자 환경에서 필요하다.
