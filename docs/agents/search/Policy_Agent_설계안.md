# Policy Agent — 정책 에이전트 v4.1

> 2026-11-30 · 실행 ID `policy`, 폴더 `backend/agent/node_agents/policy_agent/`. 실제 Neo4j 검색기를 기본 제공하며 검색기 주입도 지원하는 전문 Agent 구현. 공통 명령/반환 계약은 [Search_Agents_설계안.md](Search_Agents_설계안.md). 프로필 담당 계약은 [Profile_Agent_변경요청서.md](../profile/Profile_Agent_변경요청서.md).

## 1. 정책 데이터의 범위

청년 정책 원본 `YouthPolicy` 4,018개, `Benefit` 4,018개, `Region`, `Institution`, `Evidence`를 검색한다. `youth_policy_semantic_embedding`은 보고서 기준 ONLINE 1536차원 COSINE. 모델은 적재에 사용한 `embedding_model`과 동일한 것을 검색기에서 확인한다. 정책 신청일/종료일/소득/URL은 누락될 수 있으므로 임의로 자격을 확정하지 않는다.

정책 출처의 청년 적금/대출은 이 에이전트가 담당한다. 일반 금융 적금의 계약 이자는 Product, 정부 매칭지원금·저축장려금·자격·환수 규칙은 Policy다. 정책 데이터에 금리 수치가 포함되더라도 정책에서 제공하는 약정/지원 조건이라는 출처를 유지한다. 검증된 금융기관 계약 정보가 별도 필요할 때 Supervisor가 Product facts/recommendations를 배정한다. 기존 Neo4j 노드를 중복 생성하거나 정책을 금융상품 카탈로그로 이동하지 않는다.

## 2. 실행 파일 및 입력

| 파일 | 기능 |
|---|---|
| `policy_agent/policy_agent_main.py` | 실제 Agent 팩토리, LangGraph 연결 팩토리, 단독 실행 진입점 |
| `policy_agent/agent.py` | 이전 import 호환 전용 |
| `policy_agent/search_conditions.py` | 목적 검색어 + 정량 프로필 조건 구성 |
| `search/engine.py` | 공통 실행/모드/후보 검토/반환 |
| `search/validation.py` | 정량 조건 및 텍스트 제약, 단순 매칭지원 원문 구조화 |
| `search/bindings.py` | 작업별 profile_view |
| `agent/contracts/search_spec.py` | Supervisor 공유 명령 계약 |

```json
{
  "mode": "recommendations",
  "semantic_query": "청년 자산형성 저축 장려 정부 매칭지원금",
  "filters": [{"field":"application_status","op":"eq","value":"active"}],
  "review_constraints": [{"kind":"require_benefit_type","value":"matching_contribution","required":true}],
  "review_focus": ["납입 연계 지원", "수혜 자격", "지급 시점", "중도해지 환수", "중복수혜 제한"]
}
```

명시된 제약이 없으면 관련 정책을 넓게 탐색하되 실제 신청 여부·자격을 구분한다. 검색 목적의 문장만 임베딩에 사용하고 생년월일·정확 소득·개인 ID를 임베딩에 합치지 않는다. 기존 정책 상세 조건/환수/중복 수혜는 `facts` 모드의 정확 ID/이름 및 fact_fields로 조사한다.

## 3. 프로필과 검색 순서

1. `profile_view`에서 만 나이(기준일), 거주 시도/시군구, 재직, 가구, 무주택, 결혼 여부, 세전 연소득, 관련 목표를 추출. 특정 수혜 이력/중복수혜 검토 시 관련 `policy_benefits`를 선택한다. 실제·일회성·가상 프로필의 경계를 유지한다.
2. Python이 `search_criteria`를 생성한다. 기본 벡터 탐색 50개, 필터 이후 부족 시 내부 100개까지 제한 확대를 요청하는 계약. 실제 확대/region 코드 적용은 검색기 구현 책임이다. 검색기에서 명확한 필수 조건을 적용하고 고유 policy_id 최대 10개를 반환한다.
3. 지역 관계는 보고서에서 약 21만 개이므로 Region 및 Evidence를 동시에 전개해 카티션 곱을 만들지 않는다. 지역 매핑이 검증된 경우만 정량 탈락. age flag Y, min/max 0 등 불명확한 값은 미확인. 종료일만 존재하면 종료는 확인할 수 있으나 현재 신청 가능을 단정하지 않는다. 날짜/소득은 실제 원문 기준에 따라 검사한다.
4. Agent가 정량 조건, 필수 날짜/신청 상태, 자격과 근거를 재검증. 벡터 점수가 자격 충족을 의미하지 않는다. 무조건 부적격은 추천 제외, 일반 자격 누락은 `needs_check`.
5. LLM은 최대 10개 세부 원문을 비교하고 적합한 후보 ID, 이유, 미확인 조건, `constraint_checks`를 반환한다. 명시된 제외/포함 혜택 유형이 정형 정보에 있으면 Python이 강제한다. 원문 조건에 대한 matched는 실제 review_text 부분 인용과 근거 연결 필요. 확인되지 않은 필수 조건은 최종 후보에서 제외/partial. 의미적 판단 자체는 Evidence 및 실제 평가가 필요하다.
6. 후보는 관련성/적합성 순으로 최대 3개(서버 상한에 따름); 명시된 semantic_score 정렬이면 서버가 재정렬. `facts`는 LLM 없이 검색기에서 요청한 사실만 반환. 전체 과정은 원본 State를 변경하지 않는다.

## 4. 정책형 금융 혜택의 표현

정책형 적금의 핵심은 경제적 지원 효과이며 공시 계약 연이율로 환산하여 저장하지 않는다.

| 예시 유형 | 표준 값 |
|---|---|
| 현금 지원 | `cash_support` |
| 정부 납입 매칭 | `matching_contribution` |
| 이자 지원 | `interest_subsidy` |
| 세제 혜택 | `tax_benefit` |
| 정책자금 대출 | `loan_support` |
| 특정 지출 지원 | `expense_support` |

다음은 설명을 위한 가상 원문 "매월 50만원을 납입하면 정부가 15만원을 추가 지원"을 현재 코드가 단순 구조화하는 예다.

```json
{
  "benefit_id":"b_example",
  "benefit_type":"matching_contribution",
  "description":"매월 50만원을 납입하면 정부가 15만원을 추가 지원",
  "evidence_ref":"e_example",
  "required_contribution_krw":{"value":500000,"unit":"KRW/month","evidence_ref":"e_example","value_kind":"published_condition"},
  "support_amount_krw":{"value":150000,"unit":"KRW/month","evidence_ref":"e_example","value_kind":"published_condition"},
  "contribution_frequency":"monthly",
  "support_accrual_frequency":"monthly",
  "payment_timing":null,
  "duration_months":null,
  "amount_kind":"conditional"
}
```

`source_quote`도 유지한다. 지급 시점/수혜 기간이 확인되지 않으면 null. "최대", 구간별 차등, 비율, 복합 조건 등은 단순 정규식으로 확정하지 않는다. 실제 복잡한 원문은 검색기가 근거와 함께 구조화하거나 검토 결과를 보존하고 후속 Evidence에서 검증한다. v4.1의 LLM은 선택 및 텍스트 조건 판단에만 사용하며 임의 지원금 수치를 생성하지 않는다. 이 때문에 복잡한 혜택의 정량 자동 추출은 추가 개발 범위다. 정규식이 잡지 못한 내용은 삭제하지 않고 원문으로 유지한다.

정부 적립금과 현금 지급 시점은 구분한다. 만기 지급이면 현재 월소득/가용자산에 바로 더하지 않는다. `loan_support`의 대출 원금은 지원금·수익이 아니고, 이자 보조만 해당 혜택으로 계산한다. Policy와 Product 양쪽이 같은 혜택을 참조하면 Fund에서 중복 계산하지 않는다.

## 5. 반환과 수혜 조회

`data.candidates[]`: policy_id/name/category, rank, 자격 status/checks, key_attributes.benefits[], 신청 상태 및 확인된 URL, 근거. `data.facts[]`: 정확 정책/수혜 기록의 요청한 필드만. `data.search_meta`는 found/partial/no_match/unsupported_scope 등과 검색 통계를 제공한다. 개인 신청·승인·지급 상태는 `policy_benefits` 기록을 조회하고 실제 지급액은 정책 공시 최대액과 구분한다. 개인 지급 상세가 없는 경우 unknown 또는 user_reported로 구분한다. Profile/Policy 검색은 실제 저장이나 정책 신청을 실행하지 않는다.

## 6. 검증 및 연결

```powershell
cd backend
uv run python -m agent.node_agents.policy_agent
```

현재 모의 테스트는 매칭지원금 분리/최대금액 미확정, 혜택 유형 제외/포함, 출생일 제거, 필수 제약·근거 검사 등을 포함한다. 실제 Neo4j vector query/임베딩/지역 필터 및 정책 원문 의미 평가, PostgreSQL 수혜 이력과의 인증 연결은 실제 환경에서 수행한다.


## 본체와 독립 실행

- 운영 연결용 본체: `policy_agent/policy_agent_main.py`.
- LangGraph 등록: `build_policy_binding(searcher, selector=...)` → `AgentBinding(prepare, invoke)`.
- `build_policy_agent(...)`는 운영과 독립 실행에서 공통으로 사용하는 엔진 생성 함수다. `agent.py`는 기존 import 호환 모듈이다.
- VSCode에서 본체 파일 직접 실행, 또는 `backend`에서 `uv run python -m agent.node_agents.policy_agent` 실행 시 개발용 터미널이 열린다. 모듈을 import할 때는 입력/DB/API 호출을 시작하지 않는다.
- v4.3 기본값은 실제 Neo4j + 실제 OpenAI 자동 계획/검토다. `--fixture`로 명시적으로 가상 모드를 선택할 수 있으며 `--searcher module:callable` 주입과 `--guided` 수동 계획도 지원한다.
- `needs_input`이면 허용된 프로필 경로의 값을 추가 입력하고 새 run_id로 최대 한 번 재시도한다. 다음 질문은 독립 작업이며 명시적으로 설정한 로컬 테스트 프로필만 재사용한다. 실제 프로필 저장 또는 거래는 수행하지 않는다.

## v4.3 — 실제 벡터 검색과 자연어 단독 실행

- `search/neo4j_searcher.py`의 실제 읽기 전용 벡터 조회 사용. 실제 적재 스크립트 기준 `text-embedding-3-small` 1,536차원과 `youth_policy_semantic_embedding`을 고정하고 최초 정책 추천 시 저장 `embedding_model`/차원을 확인한다. 불일치 시 검색 실패이며 가상 결과로 대체하지 않는다. semantic_query만 임베딩 API로 전송한다.
- Neo4j `db.index.vector.queryNodes`로 50개 탐색, 확실한 연령/날짜/명시 조건을 Python으로 검사한 뒤 10개 미만이면 최대 100개까지 한 번 확대한다. LLM은 상위 최대 10개 정책 원문을 한 번 검토한다. 벡터 검색은 근사 검색이며 전체 정책에서 최적 정책을 보장하지 않는다.
- 실제 원문 필드는 `YouthPolicy.policy_description`, `Benefit.description`, `income_condition_note`, 신청 기간/방법/URL. Region과 Evidence는 별도 집계 단계로 조회해 곱집합을 방지한다. 현재 보고서의 Region 코드만으로 정확한 지역명 매핑은 검증되지 않아 지역의 하드 필터는 비활성, 미확인 경고와 정책 원문 검토를 사용한다. 정책별 정확한 나이 기준일/소득 인정 기준은 추가 확인 필요.
- 정부 지원형 적금과 정책대출은 정책 원본에서 검색한다. 명확한 매칭지원금은 기존 정량 추출 규칙을 사용하고, 복합 지원 조건은 원문으로 보존한다. 코드북 없는 delivery_method는 코드 그대로 유지한다. 지원금과 금리를 합치지 않는다.
- 정확 이름/ID의 정책 혜택·신청 기간·방법 등 정형 사실 조회는 벡터/검토 LLM 없이 수행한다. 환수·중복수혜·계약 이력 등의 정형 자료 미확보 시 partial 처리. 근거는 실제 Evidence ID 또는 `neo4j:YouthPolicy:<URL-encoded-id>#property` 형식(실제 노드 속성)이다.
- `cd backend; uv run python -m agent.node_agents.policy_agent` 또는 본체 파일 직접 실행. 질문 입력 즉시 계획 LLM→정책 질의 임베딩→Neo4j→검토 LLM. `:json`, `:set`, `:profile`, `:clear`, `:guided`, `:quit` 사용. `--fixture`만 가상 모드. 프로필은 임시값이며 실제 저장 없음.
- 환경변수는 금융상품 에이전트와 동일. 실제 API 비용 발생. v4.3 검증은 모의 DB 행 및 API 응답까지, 실제 서버/모델은 사용자 환경에서 확인한다.
