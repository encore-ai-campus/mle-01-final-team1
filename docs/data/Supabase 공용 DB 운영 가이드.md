# MLE 1기 최종 프로젝트 — Supabase 공용 DB 운영 가이드

**버전:** v1.0  
**대상:** 최종 프로젝트 팀원 4명  
**목적:** Profile, Memory, Supervisor 등 각 기능이 동일한 PostgreSQL 데이터를 사용하면서 안전하게 통합 개발하기

## 1. 공용 DB 운영 목적

팀원 4명은 Supabase의 동일한 PostgreSQL 데이터베이스를 사용합니다.

- 공용 DB: Supabase PostgreSQL
- DB 연결: Python `psycopg`
- 연결 설정: 각자 `backend/.env`
- 현재 생성된 테이블: `public.memories`
- 공용 DB 사용 목적: 상담 기록 공유 및 멀티에이전트 통합 테스트

**공용 DB와 개인 로컬 DB는 별도 환경입니다.** 공용 DB의 데이터 수정·삭제는 다른 팀원에게도 영향을 줄 수 있습니다.

## 2. 최초 연결 방법

### STEP 1. GitHub 최신 코드 받기

본인 작업 브랜치에서 최신 `main`을 반영합니다.

```powershell
git status
git fetch origin
git merge origin/main
```

기존 수정 사항이 있거나 병합 충돌이 발생하면 임의로 초기화하지 말고 먼저 확인합니다.

### STEP 2. Python 의존성 설치

`backend` 디렉터리에서 실행합니다.

```powershell
uv sync
```

### STEP 3. `.env` 연결 정보 설정

각자 `backend/.env`에 아래 항목을 설정합니다.

```dotenv
DB_HOST=<Supabase Session pooler Host>
DB_PORT=5432
DB_NAME=postgres
DB_USER=<Supabase Session pooler User>
DB_PASSWORD=<공용 DB 비밀번호>
```

실제 Host와 User는 Supabase의 **Connect → Session pooler**에서 확인합니다.

- `.env`는 GitHub에 커밋하지 않습니다.
- 비밀번호는 공개 채팅이나 문서에 남기지 않습니다.
- 프런트엔드 코드에 DB 접속 정보를 넣지 않습니다.
- 공용 관리자 계정을 사용 중이므로, 접속 정보 유출 시 즉시 비밀번호 변경을 논의합니다.

### STEP 4. 연결 테스트

`backend` 터미널에서 다음 명령어를 실행합니다.

```powershell
@'
import os
import psycopg
from dotenv import load_dotenv

load_dotenv(".env")

with psycopg.connect(
    host=os.getenv("DB_HOST"),
    port=os.getenv("DB_PORT"),
    dbname=os.getenv("DB_NAME"),
    user=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    sslmode="require",
    connect_timeout=10,
) as conn:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT current_database(), to_regclass('public.memories')"
        )
        print("DB CHECK:", cur.fetchone())
'@ | uv run python -
```

정상 출력 예시:

```text
DB CHECK: ('postgres', 'memories')
```

이 테스트는 연결과 테이블 존재 여부만 확인하며 데이터를 수정하지 않습니다.

## 3. 공용 DB 사용 규칙

### 규칙 1. 테이블 전체 삭제 금지

팀원 협의 없이 다음 작업을 실행하지 않습니다.

- `DROP TABLE`: 테이블 삭제
- `TRUNCATE`: 테이블 전체 데이터 제거
- 조건 없는 `DELETE`: 테이블의 모든 행 삭제
- `DROP DATABASE`: 데이터베이스 삭제

특히 Supabase SQL Editor에서 SQL을 실행할 때는 실행 대상을 반드시 확인합니다.

### 규칙 2. 테이블 구조는 협의 후 변경

다음 작업은 먼저 팀에 공유합니다.

- 새로운 테이블 생성
- 기존 컬럼 삭제·이름 변경
- 컬럼 자료형 변경
- 제약조건 변경
- 접근 권한 및 RLS 정책 변경

변경할 때는 **변경 목적, 대상 테이블, 변경 SQL, 다른 Agent에 미치는 영향**을 기록합니다.

최종 반영한 스키마 변경 SQL은 GitHub에도 남겨 팀원들이 재현할 수 있도록 합니다.

### 규칙 3. 테스트 사용자 ID 구분

서로 다른 테스트 데이터를 구별하기 위해 팀원별 접두어를 사용합니다.

| 담당자 | 테스트 user_id 예시 |
|---|---|
| Memory 담당 | `dev_memory_001` |
| Supervisor 담당 | `dev_supervisor_001` |
| Profile 담당 | `dev_profile_001` |
| 기타 Agent 담당 | `dev_agent_001` |

위 ID는 테스트 전용입니다.

**통합 테스트 시에는 팀에서 정한 동일한 테스트 사용자 ID**를 사용해야 Profile과 Memory를 하나의 사용자로 연결할 수 있습니다.

실제 서비스의 `user_id`는 임의 입력이 아닌 로그인 인증 정보에서 가져와야 합니다.

### 규칙 4. 테스트 데이터 구분 및 정리

- 개인 실험에는 가상의 금융정보만 사용합니다.
- 테스트 목적을 알 수 있는 `source_ref`를 설정합니다.
- 개인 테스트 데이터만 정리하며 다른 팀원의 데이터를 삭제하지 않습니다.
- 공용 DB에 테스트 데이터를 계속 쌓지 않도록 주기적으로 정리합니다.
- 통합 테스트에 필요한 기준 데이터는 임의로 수정하지 않습니다.

### 규칙 5. DB 연결 정보 관리

- 모든 팀원은 각자의 `.env`를 사용합니다.
- `.env`를 GitHub에 Push하지 않습니다.
- Supabase 데이터베이스 비밀번호를 코드에 직접 작성하지 않습니다.
- 관리자 계정으로 접속한 SQL은 큰 영향을 줄 수 있으므로 주의합니다.

## 4. Supabase 화면별 사용 목적

| 메뉴 | 용도 | 주의사항 |
|---|---|---|
| Table Editor | 데이터 조회 및 개별 행 확인 | 편집·삭제 시 대상 행 확인 |
| SQL Editor | SQL 실행, 테이블 생성 및 변경 | 전체 삭제·스키마 변경 주의 |
| Database | DB 연결 및 설정 관리 | 임의 설정 변경 금지 |
| Connect | Python 연결 정보 확인 | 비밀번호·연결 URL 유출 금지 |
| Project Settings | 프로젝트 관리 | 관리자와 협의 후 변경 |

Table Editor에서 데이터가 보인다고 해서 무조건 수정하거나 삭제해도 되는 것은 아닙니다.

## 5. GitHub와 Supabase의 차이

**GitHub는 코드 저장소, Supabase는 데이터 저장소입니다.**

| 작업 | GitHub | Supabase |
|---|---|---|
| Python 코드 수정 | 커밋·Push·PR 필요 | 직접 영향 없음 |
| 상담 기록 저장 | 코드 변경 없음 | 즉시 기록 저장 |
| 상담 기록 삭제 | 코드 변경 없음 | 공용 데이터 삭제 |
| SQL Editor에서 테이블 변경 | 자동 반영되지 않음 | 즉시 반영 |

따라서 DB 테이블을 변경했더라도 GitHub에 기록하지 않으면 다른 팀원들이 변경 이유를 알기 어렵습니다.

## 6. Memory 기능 테스트

현재 공용 DB에서 검증된 기능은 다음과 같습니다.

- 상담 기억 저장
- 기억 검색
- 중복 저장 방지
- 사용자 ID별 검색 분리

테스트 명령어:

```powershell
uv run python -m pytest tests/test_postgres_memory.py -v
```

예상 결과는 `4 passed`입니다.

**주의:** 이 테스트는 실제 공용 DB에 데이터를 생성합니다. 반복 실행 전에 팀의 테스트 데이터 정리 방식을 확인합니다.

또한 현재 사용자 ID 검사는 실제 로그인 인증 통합 테스트가 아니므로 보안 검증과 구분합니다.

## 7. 오류가 발생했을 때

**DB 연결 실패**

- `.env`의 Host, Port, User, Password 확인
- Supabase 프로젝트 상태 확인
- 인터넷 연결 및 SSL 설정 확인

**테이블이 보이지 않을 때**

- 올바른 Supabase 프로젝트인지 확인
- `public.memories` 테이블 존재 여부 확인
- 테이블을 임의로 다시 만들지 않고 담당자에게 문의

**데이터가 갑자기 사라졌을 때**

1. 즉시 추가적인 수정·삭제 작업 중단
2. 실행한 SQL과 발생 시각 확인
3. 팀원에게 상황 공유
4. 백업·복구 가능 여부 확인

무료 플랜은 자동 일일 백업을 제공하지 않으므로 중요한 데이터는 별도로 백업해야 합니다.

## 8. 앞으로 진행할 작업

- Profile과 Memory의 사용자 ID 규격 통일
- Supervisor에서 Memory 저장·검색 실제 호출
- 공용 테스트 데이터 정리 방법 마련
- DB 스키마 변경 이력 관리
- 관리자 계정 대신 제한된 개발 계정 검토
- 실제 로그인 인증 기반 사용자별 접근 제어 구현

**최종 원칙: 공용 DB는 모두의 개발 환경이다. 데이터를 수정하거나 삭제하기 전에 다른 팀원에게 어떤 영향을 주는지 확인한다.**