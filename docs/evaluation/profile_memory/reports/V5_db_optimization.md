# Profile Memory Agent V5 - Profile DB 조회 최적화 보고서

## 범위

- 프로젝트: FinY
- 브랜치: jo/profile-memory-db-optimization
- 기준 코드: c2c9488
- 목적: V4의 추출, 근거 검증, 저장 계약을 유지하면서 동일 요청의 Profile DB 재조회와 중복 변환을 줄이는 것
- 실제 PostgreSQL/Supabase 접근: 없음
- LLM Live 평가: 없음

원본 프로젝트의 쓰기 제한 때문에 별도 작업 복제본에서 구현했다. 전역 캐시, Redis, 스키마 변경, 인덱스 변경은 하지 않았다.

## 기존 조회 흐름 분석

ProfilePersistenceService.process는 추출 후 profile_persistence_pipeline을 실행한다. 저장 후보가 있으면 ProfileDBService.get_profile_save_snapshot으로 서버 값과 version을 읽고, 그 Snapshot을 기준으로 변경 안전성을 검증한다.

run_prepare_context는 persistence 결과의 observations를 context 수집에 재사용하지만, 요청 필드가 관찰값에 없으면 ProfileDBService.get_profile_fields를 다시 호출할 수 있다. Supervisor의 build_profile_reader도 기존에는 호출마다 underlying service를 직접 호출했다.

ProfileDBService.get_profile_fields 한 번은 basic_profile과 financial_profile domain별 SQL을 실행할 수 있다. 따라서 Repository 호출 수와 SQL Query Count는 별도 지표다. 실제 PostgreSQL 연결을 사용하지 않아 SQL Count와 DB latency는 측정하지 않았다.

## 구현 내용

### 요청 단위 ProfileReadSession

backend/agent/profile/profile_db_service.py에 ProfileReadSession을 추가했다.

- 일반 필드를 필드 단위 read-through 재사용
- 저장 검증 Snapshot 값을 이후 일반 Profile 읽기에 재사용
- 동일 contract field 집합의 Snapshot 재사용
- 실패한 읽기는 캐시하지 않음
- 성공적인 저장 이후 invalidate
- ProfileDBService.begin_read_session으로 명시적 요청 범위 생성

세션은 사용자 ID가 고정된 ProfileDBService에 연결되고 새 요청마다 새로 생성된다.

### Profile Agent와 세션 연결

backend/agent/profile/context_service.py와 profile_persistence_service.py를 수정했다.

- run_prepare_context가 ProfileDBService 세션을 생성
- ProfilePersistenceService.process에 선택적 read_session 인자 추가
- 저장 검증 Snapshot과 context 수집이 같은 세션 사용
- 성공적인 Profile 저장 뒤 세션 무효화
- 기존 fake service가 세션을 제공하지 않아도 동작하는 호환 fallback 유지

### Supervisor reader 연결

backend/agent/supervisor/services/profile_read_adapter.py를 수정했다.

- 인증된 reader 생성 시 요청 단위 세션 연결
- 일반 Profile 필드 중복 읽기 제거
- 동일 contract field 집합의 중복 Snapshot 생성 제거
- 다른 field 집합, 다른 사용자, 새 요청은 재조회
- 기존 response envelope, missing/failed/access_denied 구분, baseline_ref 검증 유지

## 데이터 일관성 및 안전장치

- DB 읽기 예외를 missing으로 캐시하지 않음
- 실패한 읽기는 다음 호출에서 다시 provider에 전달
- 성공적인 저장 뒤 세션을 무효화
- 저장 실패 시 기존 세션을 새 값으로 임의 갱신하지 않음
- 사용자 ID는 인증된 ProfileDBService에 고정
- 상담 Scope와 가상 조건은 ProfileReadSession에 저장하지 않음
- contract Snapshot은 동일한 field 집합일 때만 재사용
- 다른 field 집합은 새 Snapshot을 요청
- allow_save, 인증, 저장 권한, Supervisor·Memory 계약 변경 없음

## 검증 결과

관련 테스트는 114개 통과했으며, 신규 test_profile_read_session.py는 6개 통과했다.

신규 테스트는 동일 일반 필드 반복 읽기, Snapshot 후속 읽기, 성공 저장 후 invalidate, contract Snapshot 재사용, 실패 read 미캐시, 요청 세션 간 격리를 확인한다.

기존 evaluator로 Profile Fixture 52문항을 1회 실행했다. 오프라인 DB module double이 최신 Profile/Memory service symbols를 제공하지 못해 결과에 execution_error가 포함되었으므로 공식 회귀 KPI로 사용하지 않았다.

- planned 52
- passed 8
- failed 1
- execution_error 29
- not_supported 1
- review_required 13

평가기와 정답은 수정하지 않았다. 실제 Profile Fixture 비교에는 disposable test DB 또는 기존 evaluator 전용 DB double이 필요하다.

오프라인 fake Repository 계측에서는 동일 일반 필드 재조회와 동일 contract Snapshot 재조회가 첫 provider 호출 뒤 재사용되고, 저장 검증 Snapshot 후 같은 필드 일반 조회에 추가 Profile provider 호출이 없음을 확인했다. 이 결과는 실제 SQL Count나 DB latency가 아니다.

Mock Repository 기준 호출 비교:

| 시나리오 | 기존 경로 | V5 | 변화 |
|---|---:|---:|---:|
| 동일 일반 필드 2회 조회 | 2회 | 1회 | 1회 감소 |
| 동일 contract field 집합 2회 조회 | 2회 | 1회 | 1회 감소 |
| 저장 Snapshot 후 동일 필드 일반 조회 | Snapshot 1회 + 일반 1회 | Snapshot 1회 + 일반 0회 | 추가 조회 제거 |

이 표의 기존 경로는 동일 fake provider를 캐시 없이 호출한 비교값이며, 실제 SQL 실행 횟수의 대체값이 아니다.

## 변경 파일

운영 코드:

- backend/agent/profile/profile_db_service.py
- backend/agent/profile/profile_persistence_service.py
- backend/agent/profile/context_service.py
- backend/agent/supervisor/services/profile_read_adapter.py

테스트:

- backend/tests/test_profile_read_session.py

V4 운영 코드, 평가 정답, DB schema, Memory 검색 코드는 변경하지 않았다.

## 한계와 후속 범위

실제 PostgreSQL SQL Count와 DB latency는 미측정이다. Supervisor preflight와 lazy Unified Profile Agent가 별도 서비스 인스턴스를 만드는 경로는 상태 관찰값으로 중복을 줄이지만 단일 DB 세션을 공유하지는 않는다. Memory 검색 최적화는 V6 범위로 남긴다.

## PR 초안

제목: profile: reuse request-scoped profile reads

Profile Agent와 Supervisor가 같은 요청에서 동일한 사용자 Profile을 반복 조회할 수 있는 경로를 요청 단위 읽기 세션으로 통합했다.

- 일반 Profile 필드 중복 read-through 제거
- 저장 검증 Snapshot과 context 준비 간 결과 재사용
- 동일 contract Snapshot 중복 생성 제거
- DB 오류를 missing으로 캐시하지 않음
- 성공 저장 이후 세션 invalidate
- 사용자·요청 간 캐시 공유 없음
- allow_save, Snapshot baseline, 인증 및 Supervisor 계약 유지
- 관련 테스트 114개와 신규 세션 테스트 6개 통과
- 실제 DB와 SQL latency는 측정하지 않았고 Fixture 오프라인 harness의 DB symbol 오류는 별도 기록

## 로컬 적용 및 커밋

PowerShell:

    git switch jo/profile-memory-db-optimization
    git rev-parse HEAD
    git apply --check .\profile_memory_v5.patch
    git apply .\profile_memory_v5.patch
    $env:DB_HOST='127.0.0.1'
    $env:DB_PORT='5432'
    $env:DB_NAME='offline'
    $env:DB_USER='offline'
    $env:DB_PASSWORD='offline'
    python -m pytest -q backend/tests/test_profile_read_session.py backend/tests/test_context_service.py backend/tests/test_profile_persistence_service.py backend/tests/test_profile_save_snapshot.py backend/tests/test_supervisor_v31_stability.py backend/tests/test_first_contract_registration.py
    git diff --check
    git status --short
    git add backend/agent/profile/profile_db_service.py backend/agent/profile/profile_persistence_service.py backend/agent/profile/context_service.py backend/agent/supervisor/services/profile_read_adapter.py backend/tests/test_profile_read_session.py docs/evaluation/profile_memory/reports/V5_db_optimization.md docs/evaluation/profile_memory/evidence/v5
    git commit -m "profile: optimize request-scoped database reads"

실제 DB 계정, 공용 PostgreSQL, 자동 commit, push는 이 작업에서 사용하지 않았다.

