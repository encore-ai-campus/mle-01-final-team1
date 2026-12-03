# Search Agent / Neo4j 검색 안정화

기준: `main` 커밋 `752b39d9b2758ea7aa5653d2c0fd5b68fff985e9` (PR #43, 2026-12-02).

## 적용

ZIP의 `backend/`, `docs/`를 저장소 루트에 덮어쓴다. 기존 `contracts.py`, `search_spec.py`, 정책·상품 Agent의 main, Supervisor, Profile Agent, Fund Agent, Final Advice Agent, DB 적재 스크립트 및 `.env`는 변경하지 않는다. 새 패키지 설치나 DB 재적재가 필요하지 않다. 운영 및 개발 콘솔 모두 기존 `Neo4jSearcher`/`live_search` 진입점을 유지한다. 기존 작업 파일이 있으면 적용 전 Git diff 및 백업을 확인한다.

## 변경점

- `search/neo4j_searcher.py`: 정렬 기준 없는 복수 상품 유형은 유형별 순위를 교차 배분한다. 명시 정렬은 그대로 유지한다. 1차 상세/금리 조회에서 누락·변경된 후보를 제외한 뒤 한 번만 추가 배치를 조회한다. 상품 추천 작업당 최대 5회 DB 조회(일반 3회), 최대 20개 상세 후보, 임베딩 0회. 사실 조회는 기존 대상/레코드 한도를 유지하며 모든 금리 옵션과 옵션별 근거를 보존한다.
- 정책: 기존 모델 `text-embedding-3-small`(1536), 인덱스 `youth_policy_semantic_embedding`을 유지한다. 추천 작업당 임베딩 1회, ANN 최대 2회(50/100), 상세 조회 최대 2회. 일반 검색은 상위 후보만 상세 조회하며, 지역 코드북 또는 원문 검토 제약이 있는 검색은 상세 후보 최대 40개로 제한한다. 나이/신청 기간 조건과 동일 스냅샷 검증을 유지한다. 확인 가능한 혜택 조건과 지역 범위는 별도 우선순위로 사용하며 실제 벡터 점수를 변조하지 않는다. 명시 정렬은 우선한다.
- `search/retrieval_stability.py`: 순수 Python 후보 배분, 정책 우선순위, 지역 코드북 검증 및 범위 비교를 담당한다. 금리/기간이 다른 옵션에서 혼합되지 않도록 기존 구조를 유지한다.
- `search/validation.py`: 검색기 및 에이전트 2차 조건 검증에 같은 배분/순위 로직을 적용한다. 지원금 매칭 원문이 모호하거나 여러 매칭이 존재하면 수치를 추정하지 않는다.
- `search/engine.py`: LLM이 수락한 후보만 서버에서 정렬/유형 배분한다. 기존 검색 호출 1회, 검토 호출 1회, 조회 풀 최대 10개 및 최종 후보 한도(기본 3개)를 유지한다. 단순 사실 조회는 검토 LLM을 호출하지 않는다. 검증된 옵션별 금리 근거를 상위 `evidence_refs`에도 보존한다. 제한된 검토 풀이 소진되면 전수 검색 실패로 해석하지 않도록 `partial` 및 `REVIEW_POOL_EXHAUSTED`를 반환한다. `SearchRequest`, `SearchResponse`, Agent 결과 envelope, `search_meta` 필드의 형식은 변경하지 않는다.

## 정책 지역 코드북 (선택)

현재 적재 스키마에는 `Region.region_code`가 있으나 전체 코드와 지역명/적용 의미의 검증된 매핑은 이 패치에 포함되지 않는다. 기본 동작은 지역을 확정하거나 임의 제외하지 않고 `POLICY_REGION_CODE_MAPPING_UNVERIFIED`를 반환하는 기존 방식이다.

팀이 온통청년 실제 데이터에 대응하는 코드북을 검증한 경우에만 UTF-8 JSON 파일을 만들고 backend `.env`에 `POLICY_REGION_CODEBOOK`을 절대 경로로 지정한 뒤 백엔드를 재시작한다. 아래는 형식 설명용 가상 코드이며 운영 코드로 복사해서는 안 된다.

```json
{
  "source": "팀이 검증한 코드북의 출처 및 버전",
  "regions": {
    "EXAMPLE_LOCAL": {"sido": "서울특별시", "sigungu": "종로구"}
  },
  "nationwide_codes": ["EXAMPLE_NATIONWIDE"]
}
```

지역명은 `sido`, `sigungu`에 저장한다. `sigungu`를 생략하면 시도 범위로 취급하므로 반드시 원본 코드 범위와 일치해야 한다. 전국 적용 코드도 출처로 명확히 확인된 코드만 등록한다. 코드북의 구조 오류는 `POLICY_REGION_CODEBOOK_INVALID`로 명시적으로 실패한다. `APPLIES_TO`는 지역 적용 범위 정보일 뿐 거주자 자격을 확정하는 근거가 아니므로 지역 불일치만으로 정책을 탈락시키지 않는다. 코드북이 있으면 `key_attributes.region_match`에 범위 힌트를 반환한다. 원본 `region_codes`는 보존하며 LLM 검토 문맥에는 원시 코드를 전달하지 않는다.

## 제한 사항

- 최종 LLM 검토 이후에는 DB/LLM을 재호출하지 않는다. 조건에 맞는 후보가 검토 풀 밖에 존재할 가능성은 남는다. 검색 풀이 제한되고 후보가 부족하면 경고/partial로 표현한다.
- 현재 데이터 범위는 기존 예금·적금·전세대출 및 청년정책이다. 정책↔상품의 직접 연결 관계나 검증된 지역 코드북, 정책의 차등 지원금 구조화는 원본 데이터/스키마 보강이 필요하다. 자동 추정하거나 새 관계를 임의 생성하지 않는다.
- 단일 상품의 여러 금리 옵션은 기존과 같이 `facts` 조회로 비교한다. 일반 추천에서는 선택한 단일 옵션만 반환한다.
- 사용자 프로필의 추정 월 잉여액을 확정 가입 가능액으로 해석하지 않으며, 사용자가 명시한 정형 필터는 기존 계약을 따른다.

## 검증

이번 패치는 GitHub 소스 조회 결과를 바탕으로 작성되었다. 전체 저장소 클론이 불가능한 환경이어서 기존 계약/프로필/진입점의 소스 기반 격리 사본과 실제 패치 코드를 사용해 모의 Neo4j/임베딩/검토 경로 회귀 테스트 10건을 실행했다. 10건 통과. 실제 Neo4j, OpenAI, 전체 LangGraph 및 CI는 실행하지 않았다. 격리 사본과 가상 데이터 파일은 ZIP에 포함하지 않는다.

저장소 루트에서 다음 명령으로 원본 프로젝트 내 테스트를 실행한다.

```powershell
cd backend
uv run pytest tests/test_search_agent_stability.py tests/test_savings_search_ranking.py tests/test_final_advice_rate_options.py tests/test_workflow_integration.py -v
```

실제 Neo4j/Aura 및 OpenAI 임베딩 연결 검증은 팀 환경에서 선택 실행한다. 실제 API 비용이 발생할 수 있다.

```powershell
$env:RUN_NEO4J_INTEGRATION = "1"
$env:RUN_NEO4J_POLICY_VECTOR_INTEGRATION = "1"
uv run pytest tests/test_neo4j_savings_recommendation_integration.py tests/test_neo4j_policy_vector_integration.py -v
```
