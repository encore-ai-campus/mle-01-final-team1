# Neo4j 적재 데이터 무결성 검증

[전수 검증 스크립트](../../scripts/neo4j_verify_full.py)로 팀 AuraDB를 읽기 전용 조회하고, `data/processed`의 정제 JSON 7개에서 계산한 기대값과 대조합니다. 이 검증은 금융상품·청년정책 일괄 적재에 사용하는 카탈로그 DB를 대상으로 합니다.

## 판정 기준

| 항목 | 검사 기준 |
| --- | --- |
| 적재 누락·초과 | 라벨별 노드 ID 집합과 관계 유형별 건수를 기대값과 대조합니다. 관리 속성과 연결 상대 ID도 확인합니다. |
| 식별자 | 9개 적재 라벨의 식별자가 없거나 빈 문자열이면 누락으로 집계합니다. 문자열 이외의 값과 같은 라벨 내 동일 ID의 초과 노드도 기록합니다. |
| 고립 노드 | 들어오거나 나가는 관계가 하나도 없는 노드를 라벨 조합별로 집계합니다. |
| 관계 방향 | 적재 코드가 사용하는 시작 라벨·관계 타입·종료 라벨 조합 11개를 기준으로 검사합니다. |
| 중복 관계 | 같은 시작 노드·관계 타입·종료 노드의 조합에서 첫 관계를 초과하는 건수를 집계합니다. |

원천 정제본에서 값이 비어 있거나 충돌하는 항목은 결과 JSON의 `source_coverage_notes`에 남깁니다. 예를 들어 운영기관 코드가 비어 있는 정책은 해당 기관 관계를 만들지 않습니다.

## 2026년 12월 2일 AuraDB 실측

11시 49분(KST) 팀 AuraDB 읽기 전용 검증에서 **노드 52,932개와 관계 262,212개**가 정제 JSON의 기대 건수와 일치했습니다. [실측 결과 JSON](graph-integrity-2026-12-02.json)

| 검증 항목 | 결과 |
| --- | --- |
| 적재 대상 누락·초과 및 관리 속성·연결 상대 불일치 | 0건 |
| 식별자 누락·자료형 오류·중복 | 각각 0건 |
| 고립 노드 | 0건 |
| 관계 타입·방향 위반 | 0건. 관계 262,212개를 11가지 조합으로 확인 |
| 중복 관계 | 0건 |

정제본에서는 운영기관 코드가 없는 정책 2,502건, 평균금리가 없는 대출 옵션 52건, 금리 옵션이 없는 대출 상품 1건, 같은 기관 코드에 이름이 여러 개 있는 사례 24건이 확인됐습니다.

## 재현

팀 저장소 루트에서 기존 [적재 및 검증 가이드](ingestion-and-validation.md)의 자격 증명 형식을 사용합니다.

```powershell
$neo4jCredentials = Join-Path $env:USERPROFILE 'neo4j-aura-credentials.txt'
$integrityReport = Join-Path $env:TEMP 'neo4j-graph-integrity.json'
python -X utf8 scripts/neo4j_verify_full.py --data-dir data/processed --credentials $neo4jCredentials --report $integrityReport
python -X utf8 -m unittest discover -s tests -p 'test_neo4j_graph_integrity.py'
```

명령의 종료 코드와 JSON의 `passed` 값을 확인합니다. 이번에 추가한 상세 결과는 `checks.node_identifiers`, `checks.isolated_nodes`, `checks.relationship_integrity`에 있습니다.
