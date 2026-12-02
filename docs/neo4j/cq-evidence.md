# Neo4j CQ 실행 및 출처 추적 검증

[온톨로지 설계서의 CQ 11개](https://docs.google.com/document/d/1irhj5buT0C581rm6zmcCThqSOm85JgX5ir-3BTuhC2A/edit)를 팀 AuraDB에서 읽기 전용으로 실행했습니다. 기대값은 저장소 정제 JSON에서 독립적으로 계산했습니다. 답변에 근거가 필요한 경우 연결된 Evidence의 파일명, 레코드 위치, 필드와 값을 해당 정제 JSON과 대조했습니다. [검증 코드](../../scripts/neo4j_verify_cq.py) · [실측 결과 JSON](cq-evidence-2026-12-02.json)

## 2026년 12월 2일 검증 결과

| CQ | 정제 JSON 기준 기대 답변 | AuraDB 결과와 판정 |
| --- | --- | --- |
| 01 | WON플러스예금 12개월 단리 기본금리 3.60% | 3.60%, 금리 Evidence 일치. 통과 |
| 02 | 우리SUPER주거래적금 12개월 단리 기본 2.45%, 최고 3.85% | 정액·자유적립식 모두 일치. 금리 Evidence 4건 일치. 통과 |
| 03 | 우리전세론 변동금리 4.04~4.74%. 분할상환 평균 미기재, 만기일시상환 평균 4.29% | 두 방식의 금리와 미기재 상태 일치. 제공된 금리 Evidence 5건 일치. 통과 |
| 04 | 청년 우울증 치료비 접수 2026-10-06~2026-10-23, 마감 10월 23일 18:00 | 날짜와 신청 안내 Evidence 일치. 온톨로지 설계서의 CQ-04 기대 답변에 마감 시각 반영 완료. 통과 |
| 05 | 자기돌봄비 정책 연령 13~35세. 실제 자격 판정에는 사용자 정보와 추가 조건 필요 | 연령과 Evidence 일치. 사용자 기본 프로필 연결 0건. 부분 검증 |
| 06 | 우리은행 상품 유형은 정기예금·적금·전세자금대출 | 상품 유형과 건수가 정기예금 1건, 적금 2건, 전세자금대출 2건으로 일치. 기관·상품·유형 경로 확인. 통과 |
| 07 | WON플러스예금 가입 채널은 인터넷, 스마트폰, 전화(텔레뱅킹) | 가입 채널과 Evidence 일치. 통과 |
| 08 | 우리SUPER주거래적금 급여·연금 이체 우대는 계약기간의 절반 이상 실적 충족 시 연 0.7%p | 우대조건 원문과 Evidence 일치. 통과 |
| 09 | 자기돌봄비 1회 200만 원을 우리카드 선포인트로 지급 | 지원 내용과 제공 방식 코드 `0042005` 일치. Evidence 2건 일치. 통과 |
| 10 | WON플러스예금 최소 가입금액 10,000원 | 금액과 Evidence 일치. 통과 |
| 11 | 24개월 적금 금리와 근거가 있는 비교 후보. 개인 추천에는 월 저축액과 가입 조건 적용 필요 | 후보 상품 271개, 금리 옵션 377건과 각각의 근거 일치. 목표·프로필 연결 0건. 부분 검증 |

## 근거 추적률

- 전체 CQ는 **통과 9건, 부분 검증 2건, 실패 0건**입니다. CQ-05와 CQ-11은 카탈로그 조회까지만 판정했습니다.
- 완전 검증 CQ 중 Evidence가 필요한 답변은 **8건 중 8건(100%)**을 추적했습니다. CQ-06은 기관·상품·상품 유형의 관계 경로로 검증했습니다.
- 부분 검증 CQ 2건은 각각 정책 연령과 24개월 적금 후보의 근거를 확인했습니다. 전체 검증 쿼리에서 요구한 Evidence 필드는 **397건 중 397건**이 정제 JSON과 일치했습니다.

## 재현

팀 저장소 루트에서 [적재 및 검증 가이드](ingestion-and-validation.md)의 접속 파일 형식을 사용합니다.

```powershell
$neo4jCredentials = Join-Path $env:USERPROFILE 'neo4j-aura-credentials.txt'
$cqEvidenceReport = Join-Path $env:TEMP 'neo4j-cq-evidence.json'
python -X utf8 scripts/neo4j_verify_cq.py --data-dir data/processed --credentials $neo4jCredentials --report $cqEvidenceReport
python -X utf8 -m unittest discover -s tests -p 'test_neo4j_verify_cq.py'
```

결과 JSON에는 CQ별 판정, 기대·관찰 결과 건수와 예시, Evidence 일치 집계가 포함됩니다. `passed: true`는 검사한 그래프 결과에 실패 판정이 없다는 뜻입니다. 개인화가 필요한 CQ의 검증 범위는 `PARTIAL`로 남깁니다.
