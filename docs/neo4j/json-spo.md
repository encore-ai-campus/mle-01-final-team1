# Neo4j 적재 입력 JSON과 S-P-O 검증

[검증 코드](../../scripts/neo4j_verify_json_spo.py) · [2026년 12월 2일 실행 결과](json-spo-2026-12-02.json)

## 적재 입력 JSON

`data/processed`에서 Neo4j 적재에 사용하는 정제 JSON의 구문, `records` 배열, 개별 레코드의 필수값과 자료형, 식별키 중복, 금리 옵션과 상품 공시의 연결을 검사했습니다. 날짜는 `YYYY-MM-DD`, 공시월은 `YYYYMM`과 실제 월 범위, 금리 기간은 양의 정수로 확인했습니다. 금융상품과 정책의 ID는 문자열로 검사해 선행 0이 있는 코드를 그대로 비교합니다.

| 입력 | 상품 레코드 | 금리 레코드 | 정책 레코드 |
| --- | ---: | ---: | ---: |
| 정기예금 | 434 | 2,808 | |
| 적금 | 338 | 1,539 | |
| 전세자금대출 | 58 | 106 | |
| 청년정책 | | | 4,018 |

7개 파일 **9,301건**에서 필수값 누락, 자료형·형식 오류, 식별키 중복, 연결할 수 없는 금리 옵션은 모두 0건입니다. 예를 들어 대출 평균금리 52건, 정책 운영기관 코드 2,502건은 선택 필드의 결측으로 JSON에 기록했습니다. 단일 레코드 내부의 JSON 키 중복도 구문 파싱 단계에서 거부합니다.

## 대표 S-P-O 트리플

적재 스크립트가 쓰는 관계 패턴 11개마다 정제 JSON에서 주어와 목적어의 식별자를 계산했습니다. 팀 AuraDB에서 지정한 관계 방향으로 정확히 한 건이 연결되는지 읽기 전용으로 확인했습니다. Evidence 관계는 정제 파일과 레코드 위치까지 일치해야 통과합니다. **11개 예시 모두** 일치했습니다.

| 주어 | 관계 | 목적어 | 정제 JSON의 확인 위치 |
| --- | --- | --- | --- |
| WON플러스예금 | `HAS_DISCLOSURE` | 2026년 10월 공시 | `deposit_products.json`의 `/records/0/disclosure_month` |
| 2026년 10월 공시 | `HAS_RATE_OPTION` | 12개월 단리 금리 옵션 | `deposit_rates.json`의 `/records/3/term_months` |
| 12개월 단리 금리 옵션 | `SUPPORTED_BY` | 기본금리 Evidence | `deposit_rates.json`의 `/records/3/base_rate` |
| 자기돌봄비 정책 | `HAS_BENEFIT` | 자기돌봄비 혜택 | `youth_policy.json`의 `/records/0/support_content` |

[온톨로지 관계표](../../ontology/ontology_relations.csv)에는 실제 적재 관계 패턴 11개 중 10개가 정의되어 있습니다. `FinancialProduct -[:SUPPORTED_BY]-> Evidence`는 적재 코드와 AuraDB에서 확인됐고, 관계표에 추가할 항목으로 기록했습니다. 전체 DB 관계 방향 검사는 [그래프 무결성 검증](graph-integrity.md)에 있습니다.

## 재현

팀 저장소 루트에서 [적재 및 검증 안내](ingestion-and-validation.md)의 접속 파일을 사용합니다.

```powershell
$neo4jCredentials = Join-Path $env:USERPROFILE 'neo4j-aura-credentials.txt'
$jsonSpoReport = Join-Path $env:TEMP 'neo4j-json-spo.json'
python -X utf8 scripts/neo4j_verify_json_spo.py --data-dir data/processed --ontology ontology/ontology_relations.csv --credentials $neo4jCredentials --report $jsonSpoReport
python -X utf8 -m unittest discover -s tests -p 'test_neo4j_json_spo.py'
```

이번 결과 `DOCUMENTATION_GAP`(종료 코드 2)은 입력과 대표 트리플 검증은 통과했고 온톨로지 관계표에 누락 항목이 있다는 뜻입니다. `PASS`는 세 검사 일치, `FAIL`은 입력 또는 트리플 검증 실패나 실행 오류를 의미합니다.
