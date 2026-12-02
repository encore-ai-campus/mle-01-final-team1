# Neo4j 대표 조회 성능 검증

팀 AuraDB의 적재 데이터에서 상품 금리, 정책 혜택, 정책 벡터 검색의 조회 시간을 측정합니다. 테스트 데이터와 쿼리는 [검증 스크립트](../../scripts/neo4j_query_performance.py)에 있습니다.

## 2026년 12월 2일 AuraDB 실측

AuraDB는 Bolt 연결에서 `Neo4j/5.27-aura`로 식별됐고, Python 드라이버는 6.4.1을 사용했습니다. 세 조회 모두 기대 데이터를 반환했습니다. [실측 JSON](query-performance-2026-12-02.json)

| 조회 | 일반 중앙값 (ms) | 일반 p95 (ms) | `PROFILE` 클라이언트 (ms) | 서버 결과 준비 / 소비 (ms) | DB Hits | 결과 행 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| WON플러스예금 12개월 단리 기본금리와 Evidence | 80.388 | 87.442 | 119.808 | 20 / 1 | 54 | 1 |
| 가족돌봄청년 자기돌봄비 지원 혜택과 Evidence | 102.774 | 183.981 | 210.458 | 22 / 2 | 19 | 1 |
| 청년정책 벡터 검색 상위 10건 | 88.758 | 111.978 | 95.006 | 1 / 2 | 미제공 (확인된 소계 20) | 10 |

이번 측정에서는 정책 혜택 조회의 p95가 183.981ms로 가장 높았습니다. 벡터 검색의 `ProcedureCall`은 DB Hits를 제공하지 않았습니다. 현재 검색기가 사용하는 `db.index.vector.queryNodes`의 지원 중단 예정 알림을 JSON에 기록했습니다.

## 재현

팀 저장소 루트에서 실행합니다. Python 환경은 백엔드의 Neo4j 드라이버와 python-dotenv를 사용합니다. 접속 파일은 저장소 외부에 두고 `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`를 설정합니다. `NEO4J_DATABASE`의 기본값은 `neo4j`입니다.

```powershell
uv sync --project backend
$neo4jCredentials = Join-Path $env:USERPROFILE 'neo4j-aura-credentials.txt'
$performanceReport = Join-Path $env:TEMP 'neo4j-query-performance.json'
.\backend\.venv\Scripts\python.exe scripts/neo4j_query_performance.py --credentials $neo4jCredentials --report $performanceReport
.\backend\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_neo4j_query_performance.py'
```

각 쿼리는 읽기 세션에서 예열 3회, 일반 측정 30회, `PROFILE` 1회 순서로 실행합니다. 일반 조회 시간은 Python 드라이버의 요청부터 전체 결과 수신과 요약 수신까지의 경과 시간입니다. p95는 오름차순 표본에서 `ceil(0.95 × 표본 수)`번째 값입니다. `PROFILE`의 클라이언트 경과 시간과 서버의 결과 준비·소비 시간은 별도 필드로 저장합니다. 사용자 질문에서 답변 생성까지 걸리는 시간은 이 측정의 범위 밖입니다.

벡터 검색은 고정 정책의 기존 1,536차원 벡터를 측정 전에 읽어 입력으로 사용합니다. API 호출을 통한 임베딩 생성 시간은 측정에서 제외합니다. 벡터 인덱스 프로시저가 DB Hits를 제공하지 않는 경우 그 연산자와 전체 합계를 `null`로 기록합니다. 확인 가능한 연산자의 소계는 `reported_db_hits`에 남깁니다. [Neo4j 실행 요약 문서](https://neo4j.com/docs/python-manual/current/result-summary/)
