# Profile·Memory Agent 골든셋 및 평가 체계 개선 보고서

- 작성일: 2026.12.23
- 작성자: 조자룡
- 작업 브랜치: `jo/profile-memory-validation`
- 기존 Baseline: `d2d2876`
- 평가 대상: `backend/agent_test/profile_agent`

## 1. 개선 배경 및 목적

Profile·Memory Agent 통합 개발에 따라 기존 골든셋과 평가기의 정합성을 검토하고, 최신 운영 정책을 반영한 평가 체계를 구축한다.

기존 평가 문항과 결과를 보존하면서 부족한 평가 항목을 추가하고, Fixture, Live 및 PostgreSQL 통합 테스트를 통해 기능별 검증 범위를 확대한다.

## 2. 기존 평가 체계의 문제점

| 구분 | 문제점 |
|---|---|
| 정책 정합성 | 기존 사용자 선호도 검색 기대 결과와 최신 Memory 정책 불일치 |
| 정보 추출 | 소득 중심의 평가 구성으로 복합 사용자 정보 평가 부족 |
| 기억 검색 | 자연어 기반 과거 추천 참조 평가 부족 |
| 기억 저장 | 상담 요약, 사용자 결정, 미완료 상담 저장 정책 평가 부족 |
| 평가기 | 검색 요청 조건 및 저장 내용에 대한 세부 검증 부족 |
| DB 검증 | 기존 골든셋 평가기에서 실제 PostgreSQL 저장 및 검색 미지원 |

## 3. 골든셋 개선

기존 45문항과 기대 결과를 보존하고 신규 7문항을 추가하였다.

| ID | 평가 항목 | 기대 결과 |
|---|---|---|
| PRO-PM-NEW-01 | 과거 추천 적금 조회 | 적금 추천 기억 조회 및 검색 조건 일치 |
| PRO-PM-NEW-02 | 자연어 표현 변형 | 동일한 기억 검색 전략 적용 |
| PRO-PM-NEW-03 | 사용자 선호도 검색 제외 | 허용된 기억 유형만 검색 |
| PRO-PM-NEW-04 | 재무 계획 상담 완료 | 상담 요약만 저장 |
| PRO-PM-NEW-05 | 복합 사용자 정보 추출 | 지역·직업·소득·저축액·기간 확보 |
| PRO-PM-NEW-09 | 명시적 사용자 결정 | user_decision 기록 생성 |
| PRO-PM-NEW-10 | 미완료 상담 | 장기 기억 저장 차단 |

- 기존 골든셋: 45문항
- 개선 후 골든셋: 52문항
- 신규 평가 문항: 7문항
- 평가 문항 증가율: 15.56%

NEW-06, NEW-07, NEW-08은 Supervisor 및 Chat API 경계에서 별도 검증이 필요한 항목으로 분류하여 이번 골든셋 추가 범위에서 제외하였다.

## 4. 평가기 개선

| 개선 항목 | 변경 내용 |
|---|---|
| 검색 요청 검증 | 검색 방식, 기억 유형, 상품 카테고리 및 호출 조건 검증 |
| 저장 내용 검증 | 기억 유형뿐 아니라 저장 내용, source_ref, target_ref 검증 |
| 평가 환경 개선 | 행정구역 코드북을 Fixture 및 Live 평가 환경에 전달 |
| 회귀 검증 | 기존 45문항의 기대 결과 및 평가 결과 보존 |

### 변경 파일

- `backend/agent_test/profile_agent/golden_set/questions.json`
- `backend/agent_test/profile_agent/golden_set/answers.json`
- `backend/agent_test/profile_agent/unified_evaluator.py`

운영 Agent 코드는 변경하지 않았다.

## 5. 정량 평가 결과

### 5.1 전체 골든셋 평가

| 평가지표 | 기존 Fixture | 개선 후 Fixture | 개선 후 Live |
|---|---:|---:|---:|
| 전체 문항 | 45 | 52 | 52 |
| 평가 지원 문항 | 44 | 51 | 51 |
| 공식 통과 | 8 | 8 | 8 |
| 공식 실패 | 1 | 1 | 1 |
| 정답 검수 대기 | 35 | 42 | 42 |
| 평가 미지원 | 1 | 1 | 1 |
| 진단 통과 | 43 | 50 | 50 |
| 진단 통과율 | 97.73% | 98.04% | 98.04% |
| 공식 통과율 | 88.89% | 88.89% | 88.89% |

진단 통과율은 정답 검수 대기 문항을 포함하며, 평가 미지원 문항은 분모에서 제외하였다.

Fixture와 Live의 문항별 점수 및 평가 상태 일치율은 100%이다.

골든셋 구성 자체가 변경되었으므로 진단 통과율의 증가는 운영 Agent의 성능 향상으로 해석하지 않는다.

### 5.2 신규 골든셋 평가

| 평가 문항 | Fixture 점수 | Live 점수 |
|---|---:|---:|
| NEW-01 | 100 | 100 |
| NEW-02 | 100 | 100 |
| NEW-03 | 100 | 100 |
| NEW-04 | 100 | 100 |
| NEW-05 | 100 | 100 |
| NEW-09 | 100 | 100 |
| NEW-10 | 100 | 100 |
| 진단 통과율 | 100% (7/7) | 100% (7/7) |

신규 7문항 모두 기대 결과와 일치하였다. 공식 정답 승인 상태는 review_required로 유지하였다.

### 5.3 PostgreSQL 통합 평가

기존 PostgreSQL 통합 테스트를 재사용하여 실제 팀 개발용 Supabase 환경에서 검증하였다.

| 평가 영역 | 전체 | 통과 | 실패 | 최종 Skip |
|---|---:|---:|---:|---:|
| Profile Approval | 10 | 10 | 0 | 0 |
| Memory Writer | 13 | 13 | 0 | 0 |
| Memory Search | 16 | 16 | 0 | 0 |
| Vector Search | 14 | 14 | 0 | 0 |
| Memory Embedding | 12 | 12 | 0 | 0 |
| 합계 | 65 | 65 | 0 | 0 |

- 통합 테스트 통과율: 100% (65/65)
- Profile 평가 소요 시간: 47.85초
- Memory 평가 소요 시간: 281.14초
- 총 성공 실행 시간: 328.99초

검증 범위는 프로필 승인 및 갱신, 기존 정보 보존, 기억 저장 및 갱신, 중복 방지, 사용자 격리, 메타데이터·키워드·벡터 검색, 임베딩 저장 및 실패 복구를 포함한다.

벡터 검색 및 임베딩 테스트는 모의 임베딩을 사용하므로 실제 임베딩 모델의 의미 검색 품질을 측정한 결과는 아니다.

## 6. 트러블슈팅

### 6.1 재무 계획 상담 테스트 데이터 정합성 개선

- 대상: PRO-PM-NEW-04
- 문제: 재무 계획 상담의 테스트 데이터에 기존 적금 추천 결과 및 출처가 포함되어 있었다.
- 원인: 기존 평가 문항 재사용 과정에서 테스트 데이터 일부가 유지되었다.
- 해결: 상담 결과와 source_ref를 정정하고 저장 내용 및 출처 검사를 추가하였다.
- 결과: 수정 후 세부 검사 10개 모두 통과하였다.

### 6.2 복합 사용자 정보 추출 평가 환경 개선

- 대상: PRO-PM-NEW-05
- 문제: 명확하게 입력된 서울 마포구 정보를 모호한 정보로 판단하여 추가 질문 2건이 발생하였다.
- 원인: 평가기에서 행정구역 검증에 필요한 코드북을 전달하지 않았다.
- 해결: 골든셋에 테스트용 코드북을 추가하고 평가기의 Agent 생성 과정에 코드북을 연결하였다.

| 평가지표 | 개선 전 | 개선 후 |
|---|---:|---:|
| Fixture 점수 | 82.5점 | 100점 |
| 정보 확보율 | 66.67% (4/6) | 100% (6/6) |
| 지역 정보 확보율 | 0% (0/2) | 100% (2/2) |
| 불필요한 추가 질문 | 2건 | 0건 |
| 상담 상태 | waiting_for_user | ready |

운영 Agent 및 기대 정답 변경 없이 평가 환경의 정합성을 개선하였다.

### 6.3 PostgreSQL 테스트 환경변수 로딩 문제

- 문제: Profile 통합 테스트 10개는 통과했으나 Memory 통합 테스트 55개가 Skip 처리되었다.
- 추정 원인: pytest 수집 단계의 DB 연결 확인과 Memory Service의 환경변수 로딩 시점 차이.
- 해결: pytest 실행 전 .env를 명시적으로 로드하였다.
- 결과: 재실행한 Memory 통합 테스트 55개 모두 통과하였다.

### 6.4 기존 Legacy 평가 실패 분석

- 대상: PRO-MEM-001
- 평가 점수: 83.3점
- 실패 항목: useful_context
- 기존 기대 결과: 사용자 선호도 M03 반환
- 실제 반환 결과: M01, M02

기존 골든셋은 사용자 선호도를 유용한 기억으로 반환하도록 기대하지만, 최신 통합 Memory 정책에서는 consultation_summary, recommendation, user_decision을 관리 대상으로 사용한다.

기존 실패 문항은 평가 이력 보존을 위해 유지하고, 최신 정책의 검색 요청 검증에는 PRO-PM-NEW-03을 활용한다.

Legacy 검색 경로에서는 선호도 저장 자체가 성공했으며, 폐기된 기억은 최초 검색 결과에 포함된 후 정규화 과정에서 제외되었다. 따라서 최신 저장 정책 및 검색 경로 전체의 안전성을 해당 문항만으로 판단하지 않는다.

## 7. 평가 재현 방법

backend 디렉터리에서 실행한다.

### Fixture 평가

```powershell
uv run python -m agent_test.run --agent profile_agent --mode fixture
```

### Live 평가

```powershell
uv run python -m agent_test.run --agent profile_agent --mode live --trace-level detail
```

### PostgreSQL 통합 평가

DB 환경변수를 사전에 로드하고 테스트 대상 DB의 사용 권한 및 트랜잭션 격리 여부를 확인한 후 실행한다.

평가 대상:

- tests/test_profile_approval_integration.py
- tests/test_postgres_memory_writer_integration.py
- tests/test_postgres_memory_search_integration.py
- tests/test_postgres_memory_vector_search_integration.py
- tests/test_postgres_memory_embedding_integration.py

### 평가 결과 경로

- Fixture: `backend/agent_test/reports/profile_agent_fixture_20261223T013609_541811Z_144434/`
- Live: `backend/agent_test/reports/profile_agent_live_20261223T014627_386502Z_e022cf/`
- PostgreSQL: `backend/agent_test/reports/postgres_integration_20261223/`

## 8. 평가 한계 및 후속 과제

- 정답 검수 대기 42문항의 독립 검수 및 공식 승인
- Legacy 평가와 최신 통합 Agent 평가의 지표 분리
- Supervisor 최초 라우팅 및 목표 금액 재질문 검증
- 과거 추천 제외 요청의 최종 추천 결과 반영 검증
- 자연어 기반 기억 저장 거부 및 사용자 결정 감지 검증
- 실제 운영 환경의 행정구역 코드북 연동 검증
- LLM 보충 추출이 필요한 입력에 대한 평가 확대
- 가상 정보의 실제 상담 계산 반영 검증
- 실제 임베딩 모델 기반 검색 품질 평가
- 반복 실행을 통한 LLM 응답 안정성 평가

PRO-DB-TARGET-001은 기존 골든셋 평가기에서 미지원 상태를 유지하며, 별도의 PostgreSQL 통합 테스트 결과를 함께 관리한다.

## 9. 최종 결론

기존 Profile·Memory 골든셋을 45문항에서 52문항으로 확대하고, 검색 요청·저장 내용·평가 환경에 대한 검증 로직을 개선하였다.

전체 Fixture 및 Live 평가에서 각각 98.04%의 진단 통과율을 확보하였으며, 신규 7문항은 두 평가 모드에서 모두 100점을 기록하였다. 실제 PostgreSQL 통합 테스트는 총 65개 모두 통과하였다.

이번 작업은 운영 Agent의 성능 개선이 아닌 평가 체계의 정합성 확보 및 검증 범위 확대에 목적이 있다.

## 10. 최신 main 병합 후 회귀 검증 (2026.12.23)

- 평가 체계 개선 커밋: `998ee9d`
- main 기준 커밋: `296fbfa`
- 병합 커밋: `400e5f3`
- 병합 충돌: 없음

최신 main의 Profile LLM 호출 API, Transport Retry 및 관련 Agent 변경 사항을 반영한 후 회귀 검증을 수행하였다.

| 평가 항목 | 병합 전 | 병합 후 |
|---|---:|---:|
| Fixture 진단 통과율 | 98.04% | 98.04% |
| Live 진단 통과율 | 98.04% | 98.04% |
| 신규 문항 Fixture 진단 통과율 | 100% | 100% |
| 신규 문항 Live 진단 통과율 | 100% | 100% |
| 관련 회귀 테스트 | - | 108/108 통과 |
| 신규 실패 문항 | - | 0건 |

관련 회귀 테스트 소요 시간: 4.33초.

### 평가 결과 경로

- Fixture: `backend/agent_test/reports/profile_agent_fixture_20261223T025014_197859Z_d100d1/`
- Live: `backend/agent_test/reports/profile_agent_live_20261223T025926_191700Z_ed15a1/`

### 결론

최신 main 병합 이후에도 기존 골든셋 및 신규 문항의 평가 결과가 유지되었으며, 수행한 회귀 검증 범위 내에서 새로운 실패는 발견되지 않았다.

PostgreSQL 통합 테스트 65/65 통과 결과는 병합 전 검증 결과이며, 병합 후 별도로 재실행하지 않았다. 공식 정답 승인 대기 상태는 기존과 동일하게 유지하였다.