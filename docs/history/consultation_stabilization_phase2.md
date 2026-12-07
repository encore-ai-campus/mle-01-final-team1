# 상담 시스템 Phase 2 — 공개 검색 보강 및 실제 가입 진술의 임시 분석

기준 main: `7a542b00accfbef149cc585de0621106b524fdd9` (PR #54, 랭그래프 개편 phase1). Phase 1 병합 이후의 소스에 대한 덮어쓰기 패치다. Phase 1 ZIP을 다시 적용하지 않는다. `backend/`, `docs/`만 저장소 루트에 병합 복사한다. 원격 브랜치 생성/커밋/DB migration은 수행하지 않았다.

## 1. 변경 목적과 범위

| 항목 | Phase 2 구현 범위 |
|---|---|
| W5-1 | 기존 검색 명령 유지, `retrieval` 선택적 확장, exact/facts 우선, 경량 공개 조회 공통 서비스 |
| W5-2 | 이름 정규화, 명칭/키워드 제한 조회, 모호함과 조회 실패 구분; 유사 이름은 자동 동일시하지 않음 |
| W5-3 | 정책 검색 지역 명시, APPLIES_TO/Region의 검증된 codebook 우선, 텍스트 지역 보강; 거주/자격과 분리 |
| W5-4 | 공개 ID로만 RRF 검색 순위 결합; 기존 공시/옵션 선택, 검색 검증, 후보 상한 유지 |
| W5-5 | 종료 정책 발견 조사와 현행 추천의 분리; facts 시간 범위는 발견 조사에서 사용 |
| W5-8 | 요청 예산 기반 제한, 채널별 진단, 검증된 동일 공개 facts의 요청 단위 캐시 |
| W2-A1~5 | 명시적 실제 가입/수령 진술 추출, 관련 프로필 read-only 조회, 공개 식별 조회, 임시 레코드 및 Supervisor 연결 |
| W2-A9 | 동일 조회 조건의 공개 사실 재사용; 개인 데이터 캐시 금지 |

W5-6(조건별 상세 판정), W5-7(정책 버전/중복 수혜/목표 coverage), W2-A6~8/10(계약별 영구 저장/승인/충돌 처리 및 전 과정 통합), Final Advice의 부분 결과 비교는 후속 개편 범위로 유지한다. 새로운 등록/수정/해지 API나 승인 요청 생성은 없음.

## 2. 검색 호출 경로

```
Supervisor -> normalize_spec -> Product/Policy Agent -> Phase2Neo4jSearcher
                                      |                    |
                                      |                    +-- exact/public facts (기존 조회기)
                                      |                    +-- structured (기존 Product 조회기)
                                      |                    +-- semantic (기존 Policy 벡터 조회기)
                                      |                    +-- keyword / graph-region / hybrid
                                      |                        -> 기존 원본 상세/금리옵션 검증
                                      +-- 기존 SearchAgent selector / evidence / Collector
```

| 요청 | 경로 | 제한 |
|---|---|---|
| 정확한 ID, 명칭 facts | 기존 정확 조회, 명칭 실패 시 정규화 후보 조사 | ID는 키워드/ANN 불필요, 같은 이름 복수 대상 미확정 |
| 일반 금융상품 추천 | 기존 정형 조건 | Product의 semantic_query 금지 유지 |
| 특정 이름/주제 상품 추천 | 키워드 후 기존 정형 조건·공시/옵션 선택 | 검색 후보 40개 이내, 기존 상한·적격 조건 유지 |
| 일반 청년정책 추천 | 기존 벡터 검색 | 기존 방식 유지, 벡터 장애 시 유의미한 검색어만 1회 키워드 fallback |
| 지역/주제 정책 조사 | keyword/graph 또는 hybrid | 관계/텍스트 지역 단서, ANN pool 50, 상세 조회 기존 상한, ID RRF |
| 공개 facts 발견 조사 | 키워드/지역/벡터에서 최대 3개 공개 ID 선택 후 facts | 종료 기록도 조사 가능, 추천/가입 자격 아님 |

새 검색기는 기존 `neo4j_searcher.py`의 원본 mapping/검증 로직을 상속한다. 운영 Product·Policy 에이전트의 기본 searcher만 교체한다. 외부에서 searcher를 직접 주입하는 기존 테스트/개발용 호출은 유지한다. 직접 콘솔에서 기존 클래스를 주입하면 기본 기존 검색 경로가 유지된다. 검색기 자체를 DB에 연결하는 로컬 시험은 실제 DB와 설정이 필요하다.

### 2.1 SearchSpec 예시

기존 명령은 변경하지 않아도 된다.

```json
{"mode":"recommendations","product_types":["savings"],"filters":[{"field":"term_months","op":"eq","value":12}]}
```

지역·종료 정책 조사(지역명과 조건은 예시이며, 실제 정책 존재 여부를 의미하지 않음):

```json
{
  "mode":"facts",
  "semantic_query":"청년 자격시험 응시료 지원",
  "fact_fields":["policy_name","policy_description","application_period","application_status","application_url"],
  "retrieval":{
    "strategy":"hybrid",
    "purpose":"regional_history",
    "target_regions":["전남 영암군"],
    "keywords":{"required":["응시료"],"preferred":["자격시험","청년"]},
    "temporal_scope":"include_expired"
  }
}
```

상품 이름 조사:

```json
{
  "mode":"facts",
  "targets":[{"kind":"product_name","name":"예시 정기적금","institution_name":"예시은행"}],
  "fact_fields":["product_name","institution_name","rate_options"],
  "retrieval":{"strategy":"exact","purpose":"identify"}
}
```

- `retrieval` 생략 시 legacy spec과 동일하게 정규화한다. `keyword`/`graph`는 `semantic_query` 없이도 가능, `hybrid`는 공개 주제 semantic_query 필요. 추천과 조사 모드·도메인별 금지 필드를 기존과 같이 검증한다.
- `required`는 키워드 채널의 필수 텍스트 범위, `preferred`는 관련성, `excluded`는 관련성 순위 하향 단서다. 실제 가입 금지 조건은 기존 `filters`/`review_constraints`를 사용한다. 문자열 존재만으로 자격이나 불충족을 확정하지 않는다.
- `target_regions`는 조사 지역이다. 사용자의 실제 `region_sido`/`region_sigungu`를 수정하지 않는다. 기존 `POLICY_REGION_CODEBOOK`이 신뢰된 파일로 제공되면 해당 codebook을 사용한다. DB 관계/코드 근거가 없으면 텍스트 단서만 제한적으로 사용하고 경고를 남긴다. 전국/지역/텍스트 단서는 구분하되 사실의 신청 자격을 확정하지 않는다.
- 공시 시점, 실제 계약 시점, 정책 신청 기간은 다르다. 공개 rate_options와 가입 당시 약정금리는 교환 불가. 이전 공시의 전체 이력을 새로 조회하는 기능은 포함하지 않았다.

### 2.2 비용/범위 제어

- 키워드/명칭 보강은 최대 5,001 label 노드를 관찰하고, 명칭 후보는 최대 4개 판정/3개 표시, 키워드 후보는 최대 40개, ANN은 신규 hybrid에서 pool 50. 기존 상세 조회 상한과 후보 수 제한을 유지한다. 스캔/상한 도달 시 부분 조회 경고, 자동 단일 동일성 확정 금지. Full-text 인덱스나 DB 스키마 변경 없이 작동하도록 설계했으며, 인덱스 기반 튜닝/실제 recall은 검증되지 않았다.
- 사용자 입력은 Cypher 문자열로 조합하지 않고 매개변수로 전달한다. 계약 명칭 fallback은 공개 이름과 기관에만 적용한다. 식별자를 유사 문자열로 합치지 않는다.
- 요청 `ExecutionBudget` 단위 약한 참조 캐시, 최대 24개/TTL 300초. 동일 공개 ID/대상명·요청 필드·기준일·시간범위·상한의 완전 검증된 facts만 재사용한다. 성공한 이름→ID 단일 연결은 동일 조건 ID 조회에도 활용한다. 모호함/실패/부분 응답과 개인 holdings/liabilities/enrollment는 캐시하지 않는다. SearchAgent는 재사용 결과도 현재 task/run/revision으로 출력·검수한다.
- `SEARCH_ROUTE`, `SEARCH_KEYWORD`, `PUBLIC_FACT_CACHE_HIT`, `CONTRACT_INTAKE` 등 진단을 기존 execution budget notes에 기록한다. 워크플로우 report에는 개인 계약값 대신 종류/조회 상태/개수만 추가한다. 기존 XLSX/CSV 형식 및 trace 코드 자체는 수정하지 않았다.
- 신규 쿼리 전 작업 예산 확인 및 transaction timeout 축소. 기존 HTTP 임베딩, 연결 수립, DB 드라이버 재시도 및 외부 Profile 서비스의 실제 소요시간은 이 패치가 완전한 hard deadline으로 강제하지 못한다. 운영 소요시간을 별도로 확인해야 한다.

## 3. 가입 진술 처리

```
사용자 실제 가입/수령 진술
  -> AdaptiveSupervisor의 서버 주도 preflight (ContractAwareSupervisor)
  -> 관련 금융 프로필 1종 inspect (기존 인증/verified read 계약)
  -> 명시된 공개명 또는 이미 읽은 공개 ID로 최대 1회 short lookup
  -> reported_contracts_v2 (요청 단위, persist=false)
  -> Supervisor 계획 + Phase 1의 독립 Fund 분석
  -> 필요한 공개 사실만 정식 facts task, 기존 Evidence/Reflection/Final Advice
```

별도 LLM tool schema나 호출을 추가하지 않는다. 서버 주도 자동 단기 조회를 채택해 계획 비용과 실패 분기를 줄인다. 가상/미래/가입 고민·다른 사람의 진술, 모호한 복수 계약 및 correction은 자동 추출/연결하지 않고 기존 Supervisor 경로에 남긴다. 빠른 단순 경로 및 예산 부족은 preflight를 생략한다. 이미 해당 프로필을 조회한 경우 재조회하지 않는다. 실제 가입 문구를 감지하더라도 이름이 불명확하면 임시 진술만 남기고 공개 조회하지 않는다.

| 데이터 | 출처 및 용도 |
|---|---|
| `reported_contract_ref` | 사용자 진술 임시 참조. 실제 holding_id/liability_id/enrollment_id 아님 |
| `fields` | 사용자 진술 인용·단위·turn, Phase1에서 검증된 유도값; 확정 기관 값 아님 |
| `profile_match` | 기존 인증 inspect 상태 및 가능한 개인 레코드. `possible_match`도 계약 동일성 확정이 아님 |
| `public_reference` | 공개 카탈로그 식별·공시·근거. 실제 약정/잔액/수혜 여부와 분리 |

`profile_match` 상태: `possible_match`, `conflict`, `ambiguous`, `no_matching_loaded_record`, `identity_unresolved`, `unavailable`. 조회 실패/권한 오류/미조회 상태를 미등록 또는 미가입으로 바꾸지 않는다. 같은 상품으로 등록된 복수 개인 계약은 하나로 병합하지 않는다. `public_reference` 상태는 `matched`, `ambiguous`, `not_found`, `unavailable`, `budget_skipped`, `not_requested` 등으로 구분한다. 실제 신규 등록 제안/승인 생성은 하지 않는다.

임시 레코드는 `consultation_context.reported_contracts_v2`에 현재 turn만 유지한다. Supervisor Reason에서 같은 turn의 확인된 intake만 계획 문맥으로 사용한다. 공개 조회 결과를 AgentOutput이나 실제 개인 계약으로 직접 주입하지 않는다. 필요한 facts는 정식 작업에서 가져오며 캐시 조건이 맞으면 공개 조회를 재사용한다. 독립 계산은 기존 Phase 1의 사용자 진술/quote/scenario 범위 검증을 유지한다. 기존 보유 적금의 term/elapsed/remaining과 신규 월 납입액을 섞지 않는다. 대출 수령액은 최초 원금으로만 취급한다. `policy` 분류는 조회 힌트로, 계좌 계약과 지원사업 관계가 불명확하면 기존 플래너가 추가로 확인한다. 실제 수혜액/현재 잔액/계약 ID/해지 환급액은 추정해 확정하지 않는다.

## 4. 적용 / 검증

저장소 루트에서 현재 상태와 main 병합 여부를 확인하고(작업 중인 동일 파일은 백업/수동 병합), 이 ZIP의 `backend/`, `docs/`를 덮어쓴다. 삭제할 파일, 새 필수 환경변수, 새 Python 라이브러리, DB migration은 없다. 원래 `.env` 및 인증 서비스는 유지한다.

```powershell
git status --short
git log -1 --oneline
# 압축 해제 후 backend 및 docs 폴더를 프로젝트 루트에 덮어쓰기
cd backend
python -m unittest discover -s tests -p "test_*phase2.py" -v
python -m unittest discover -s tests -p "test_consultation_*phase1.py" -v
cd ..
git diff --check
git diff --stat
```

이번 제작 환경 검증: 실제 원본 blob과 교체 파일 10개 기준 대조, Python 문법 검사, Phase 2 입력·계약 테스트 29개 통과, 검색 모의 테스트 17개 통과(기존 Neo4jSearcher/예산 accessor의 인터페이스를 로컬 전용 fixture로 대체, 실제 수정한 검증/라우팅/캐시 코드는 실행). Phase 1 단위 테스트 33개를 기존 Phase 1 소스에 대해 재실행해 통과했다. 로컬 전용 fixture는 ZIP에 포함하지 않는다. 전체 저장소의 실행 의존성/실제 Neo4j, 인증 Profile, LLM을 연결하지 못했으므로 전체 LangGraph/기존 검색 테스트나 실제 질의 recall/지연에 대한 통과를 주장하지 않는다.

### 운영 스모크 권장 질문

1. "적금을 추천받고 싶어요." — 기존 정형 검색/후보 fanout/대시보드 보존.
2. "영암군에 과거에도 청년 응시료를 지원한 정책이 있었나요?" — facts 및 종료 자료, 지역/전국 구분, 조회 범위 경고.
3. "지금 청년 시험 응시료 지원을 신청할 수 있는 정책이 있나요?" — recommendations 및 현재 신청 상태/조건 확인.
4. "[실제 DB 상품명]에 가입해서 36개월 만기로 12개월째 매달 30만원씩 납입 중입니다. 유지와 갈아타기를 비교해 주세요." — 관련 holdings 읽기/공개 ID·개인 계약 분리/독립 계산 유지/미확인 해지금 구분.
5. "[실제 DB 상품명]에 가입할까 고민 중입니다." — 실제 계약 preflight·승인 요청이 없어야 함.
6. 기존 같은 상품 두 계약 / 공개 조회 실패 / Profile 읽기 실패 fixture — 임시 진술 유지, 중복 및 미확정 표시, 승인 생성 없음.

### 남은 검증 및 한계

- 실제 Neo4j property/관계, Unicode 이름 및 Cypher 쿼리의 운영 DB 실행 검증 필요. 공시/정책 버전 전체를 아우르는 과거 이력, 검증된 별칭 사전, full-text 인덱스 및 관계 기반 상품-정책 연결 확장은 포함하지 않았다.
- 명칭의 정규화 조회는 실제 공시 원본값을 바꾸지 않는다. 기존 SearchAgent의 문자 그대로 이름 비교로 인해 정규화 일치 facts가 `partial`로 보고될 수 있다(원본 facts는 유지). 이름 모호함은 자동 확정하지 않는다. 정책의 최종 후보 선택 및 조건 판정은 기존 selector/검수 계약이 우선한다.
- 지역 키워드 discovery는 지정한 정책 fact_fields만 반환한다. 지역 관계의 별도 구조화 facts 및 전국 구분을 최종 대시보드 전용 필드로 제공하는 기능은 아직 없다. 실제 DB codebook 없이 관계 코드 의미를 추측하지 않는다.
- 임시 계약 추출은 좁은 문형/명칭 범위만 지원한다. 복수 계약, 간접 표현, 개인 계약 수정/정확한 계약 식별, 세션에 걸친 정정 및 모든 Fund 도구의 정형 연동은 기존 Supervisor 판단 및 이후 검증이 필요하다. preflight를 못 탄다고 상담을 막지 않는다.
- Phase 3: 조건별 적격성/검수·부분 결과의 Final Advice/대시보드 종합 및 승인 서비스와의 안전한 계약 등록 연결. Profile Agent 본체와 인증/승인/DB schema/프런트는 변경하지 않았다.

## 5. 교체 원본 검증 (main Git blob SHA-1)

다음 경로의 원본 바이트는 GitHub에서 확인한 `7a542b0` 기준 blob SHA와 대조했다. main이 더 바뀌었거나 로컬에 동일 파일 수정이 있으면 무조건 덮어쓰지 말고 병합한다.

| 경로 | 원본 Git blob SHA |
|---|---|
| `backend/agent/node_agents/financial_product_agent/financial_product_agent_main.py` | `e5b351310e67f5839e65c93ac6bf937b2a0c9e98` |
| `backend/agent/node_agents/policy_agent/policy_agent_main.py` | `e2308283ce4b79d4a5573d81a0766a6719622c01` |
| `backend/agent/node_agents/search/retrieval_stability.py` | `611ea532d8a9fa8ad431d962f44e68f09e9a7e7a` |
| `backend/agent/node_agents/search/validation.py` | `2ae037d5df64204ce3c598b7d6324a52ea995382` |
| `backend/agent/graph/runtime.py` | `2fc357c6c837d90a33adcb909b4cc90a876092cf` |
| `backend/agent/contracts/search_spec.py` | `2f8163cee92fe8f0eecfb6c9633de2f1ba653858` |
| `backend/agent/supervisor/llm/prompts.py` | `afc8ddc2f0e69faa02eb97a32584ce771d524fa1` |
| `backend/agent/supervisor/llm/schema_constraints.py` | `30901af0e8c6cfcf5c8e1b8b6c2ad990af33c7d0` |
| `backend/agent/supervisor/nodes/reason.py` | `e81f7af2cb380d72ef40337b4ad808fadbfb41f8` |
| `backend/agent/graph/workflow.py` | `daf0eaefa0253b326c0a6fe0395b6ee65ddc3b3d` |
