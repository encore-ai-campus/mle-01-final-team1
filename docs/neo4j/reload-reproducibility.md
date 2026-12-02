# Neo4j 전체 적재 재현성 검증

[검증 스크립트](../../scripts/neo4j_verify_reload.py) · [실행 결과와 적재 로그](reload-reproducibility-2026-12-02.json)

정제 JSON 7개의 구조화된 그래프 적재를 검증했습니다. 빈 로컬 Neo4j에 저장소의 스키마를 적용한 뒤, 기존 `neo4j_ingest.py --mode load --batch-size 60`을 같은 입력으로 두 번 실행했습니다. 두 번째 실행은 첫 실행이 끝난 같은 DB에서 진행했습니다. 입력 파일, 적재 스크립트와 Cypher의 바이트 SHA-256을 실행 전후에 확인했습니다.

## 2026년 12월 2일 실행 결과

입력과 기존 적재 코드는 팀 저장소의 `20351f3`을 기준으로 실행했습니다. 초기 DB의 노드·고유성 제약·애플리케이션 인덱스 개수는 모두 0이었고, 적재 전 제약·인덱스 명령 10개를 적용했습니다.

| 항목 | 최초 적재 | 같은 입력 재실행 |
| --- | ---: | ---: |
| 신규 노드 | 52,932 | 0 |
| 신규 관계 | 262,212 | 0 |
| 적재 후 노드 | 52,932 | 52,932 |
| 적재 후 관계 | 262,212 | 262,212 |
| 적재 명령 경과 시간 | 15.465초 | 6.226초 |

두 실행의 노드 라벨 9개와 관계 패턴 11개에서 식별자·속성·관계 양쪽을 포함한 SHA-256이 같았습니다. 구조화 데이터 CQ 검증은 양쪽 모두 통과 9개, 부분 검증 2개, 실패 0개이며, Evidence 검증 397건이 일치했습니다. 적재 시간은 로컬 실행에서 측정한 명령 경과 시간입니다.

## 비교 기준

- 최초 적재의 생성 건수와 최종 라벨별·관계 유형별 건수가 기대값과 일치해야 합니다.
- 두 번째 적재에서 노드와 관계의 신규 생성 건수가 각각 0이어야 합니다.
- 두 실행의 노드 식별자·속성, 관계의 방향·양쪽 식별자·속성으로 계산한 SHA-256이 같아야 합니다. Neo4j 내부 ID는 비교에서 제외합니다.
- 기존 CQ 검증의 기대값과 Evidence를 두 실행에서 확인하고, 판정과 조회 건수 및 대표 응답을 비교합니다.

## 실행 환경

이번 실행은 Windows, Neo4j Community 5.26.34, Zulu OpenJDK 21.0.11, Python 3.12.13을 사용했습니다. 새 임시 로컬 DB에 HTTP와 Bolt를 루프백 주소로 바인딩했습니다. 힙은 256MiB에서 1GiB, 페이지 캐시는 256MiB였습니다. 벡터 인덱스와 임베딩은 [별도 벡터 검증](vector-index.md)에서 다룹니다.

## 재현

격리된 새 로컬 Neo4j 인스턴스의 `neo4j` DB를 사용합니다. Windows에서는 [Neo4j 설치 안내](https://neo4j.com/docs/operations-manual/current/installation/windows/)의 콘솔 실행 방법을 사용할 수 있습니다. 격리 인스턴스의 `neo4j.conf` 설정 예시는 다음과 같습니다.

```properties
server.default_listen_address=127.0.0.1
server.default_advertised_address=127.0.0.1
server.http.enabled=true
server.http.listen_address=127.0.0.1:17474
server.bolt.enabled=true
server.bolt.listen_address=127.0.0.1:17687
server.https.enabled=false
dbms.security.auth_enabled=false
dbms.usage_report.enabled=false
server.memory.heap.initial_size=256m
server.memory.heap.max_size=1g
server.memory.pagecache.size=256m
server.jvm.additional=-XX:ActiveProcessorCount=4
```

팀 저장소 루트에서 아래 명령을 실행합니다. 검증 스크립트가 빈 DB와 애플리케이션 스키마 미적용 상태를 확인한 뒤 제약과 인덱스를 생성합니다.

```powershell
$reloadReport = Join-Path $env:TEMP 'neo4j-reload-reproducibility.json'
python -X utf8 scripts/neo4j_verify_reload.py --uri http://127.0.0.1:17474 --data-dir data/processed --report $reloadReport
python -X utf8 -m unittest discover -s tests -p 'test_neo4j_reload_reproducibility.py'
```

결과 JSON에서 `passed`, `comparison`, 각 실행의 `loader_stdout`과 `write_counters`를 확인합니다.
