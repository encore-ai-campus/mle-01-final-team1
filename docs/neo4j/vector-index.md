# Neo4j 청년정책 벡터 인덱스 검증

2026년 12월 2일 팀 AuraDB에서 `SHOW VECTOR INDEXES`로 실제 설정을 조회했습니다. 저장소 정제 JSON의 정책 ID와 Neo4j의 정책 ID를 대조했고, 저장된 벡터로 유사도 검색을 실행했습니다. [검증 스크립트](../../scripts/neo4j_verify_vector_index.py) · [실측 결과 JSON](vector-index-2026-12-02.json)

## 실제 인덱스 설정

| 항목 | 조회 결과 |
| --- | --- |
| 인덱스 | `youth_policy_semantic_embedding` |
| 대상 | `YouthPolicy.semantic_embedding` |
| 저장된 모델 메타데이터 | `text-embedding-3-small` |
| 벡터 차원 및 유사도 | 1,536차원, 코사인 |
| 상태 및 인덱스 구성 진행률 | `ONLINE`, 100% |
| 인덱스 제공자 | `vector-2026.08` |
| HNSW 설정 | `m=16`, `ef_construction=100` |
| 양자화 및 기본 검색 확장 계수 | `BINARY`, `3.0` |

청년정책 **4,018건 모두**에서 기대 모델·차원과 일치하는 영벡터가 아닌 벡터를 확인했습니다. 정제 JSON과 비교한 정책 ID 누락·초과·중복은 각각 0건입니다. [Neo4j 벡터 인덱스 문서](https://neo4j.com/docs/cypher-manual/current/indexes/search-indexes/vector-indexes/)

## 실제 검색 결과

각 정책에 저장된 벡터를 입력으로 사용해 상위 10건을 조회했습니다. 세 사례 모두 입력 정책이 1위로 돌아왔습니다. 이 테스트는 인덱스의 동작과 조회 결과를 확인합니다.

| 입력 정책 | 정책 ID | 반환 건수 | 입력 정책의 순위 | 점수 |
| --- | --- | ---: | ---: | ---: |
| 가족돌봄청(소)년 자기돌봄비 지원 | `20261113005400214853` | 10 | 1 | 1.0 |
| 청년 우울증 치료비 지원 추가 모집 공고 | `20261006005400213910` | 10 | 1 | 1.0 |
| 청년내일카드 사업 | `20261111005400214817` | 10 | 1 | 1.0 |

## 재현

팀 저장소 루트에서 기존 [적재 및 검증 가이드](ingestion-and-validation.md)의 접속 파일 형식을 사용합니다. 스크립트는 Neo4j에 읽기 전용 요청을 보냅니다. 검색 쿼리의 벡터는 AuraDB 안에서 읽어 사용하므로 임베딩 API 키가 필요하지 않습니다.

```powershell
$neo4jCredentials = Join-Path $env:USERPROFILE 'neo4j-aura-credentials.txt'
$vectorIndexReport = Join-Path $env:TEMP 'neo4j-vector-index.json'
python -X utf8 scripts/neo4j_verify_vector_index.py --data-dir data/processed --credentials $neo4jCredentials --report $vectorIndexReport
python -X utf8 -m unittest discover -s tests -p 'test_neo4j_vector_index.py'
```

종료 코드와 JSON의 `passed` 값을 확인합니다. `index`에는 AuraDB가 반환한 옵션, `policy_embeddings`에는 정책별 등록 상태의 집계, `search`에는 실제 반환된 정책 ID와 점수가 있습니다.
