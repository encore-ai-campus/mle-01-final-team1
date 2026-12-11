# 테스트와 CI

## 테스트 위치

| 경로 | 대상 | 실행 위치 |
|---|---|---|
| `backend/tests/` | API, 상담 그래프, 검색·Fund·검수·최종 답변 통합 | `backend/` |
| `backend/agent/**/testing/`, `backend/agent/**/tests/`, `backend/agent/dev_evaluation/` | 각 Agent·Supervisor 단위 계약 | `backend/` |
| `backend/tests/test_frontend_api_contract.py` | 프런트엔드가 호출하는 API 경로·응답 필수 키·진행 에이전트 이름 대조(`frontend/src`가 없으면 건너뜀) | `backend/` |
| `tests/` (저장소 루트) | `scripts/`의 데이터 전처리·Neo4j 적재 검증 | 저장소 루트 |

`backend/pyproject.toml`의 `testpaths`가 백엔드 범위를 정한다. 테스트 패키지에는 `__init__.py`를 두어 같은 모듈이 두 번 import되지 않게 한다.

```bash
cd backend && uv run --no-sync python -m pytest -q
```

```bash
uv run --project backend --no-sync python -m pytest -q tests
```

## 외부 서비스가 필요한 테스트

| 의존성 | 처리 |
|---|---|
| PostgreSQL | `@pytest.mark.postgres`로 표시한다. `DB_HOST:DB_PORT`에 연결할 수 없으면 `backend/conftest.py`가 건너뛴다. |
| Neo4j | `NEO4J_URI`가 없으면 각 테스트가 스스로 건너뛴다. |
| OpenAI | 단위 테스트는 Replay/Stub 모델만 쓴다. 실제 호출 평가는 [개발 평가](development_evaluation.md)를 본다. |

DB 테이블은 첫 사용 시 반사하므로 DB 없이도 API 모듈을 import할 수 있다. 오프라인 실행에는 더미 접속값만 있으면 된다(`DB_HOST=127.0.0.1 DB_PORT=1 DB_NAME=x DB_USER=x DB_PASSWORD=x JWT_SECRET_KEY=test`).

## 정적 분석

CI는 정확성 규칙만 검사한다(`ruff`의 pyflakes `F`와 구문 오류 `E9`). 스타일 규칙은 강제하지 않는다.

```bash
uvx ruff check backend
```

정리 작업에서는 다음 도구도 사용했다. CI에는 넣지 않는다.

| 도구 | 용도 |
|---|---|
| `vulture` | 참조되지 않는 함수·모듈 후보 탐지(FastAPI 라우트, 데코레이터 등록 도구는 오탐) |
| `pylint symilar` | 중복 코드 블록 탐지 |
| `tsc -b` | 프런트엔드 타입 검사 |

## CI

`.github/workflows/ci.yml` 하나에서 lint, 백엔드 테스트, 루트 데이터 파이프라인 테스트를 실행한다. 배포 단계는 없다.

## 검수 노드 제거 이후 테스트 기준

- 운영 그래프는 별도 Evidence/Reflection 노드를 호출하지 않는다. Collector의 `run_acceptance()`가 현재 task/run/revision, 검색 출처, Fund 원본과 재현 계산, 선행 작업 정합성을 검증한다. 이전 `evidence`/`reflection` 판정은 새 `acceptance` 판정으로 재사용하지 않는다.
- `tests/` 및 `agent/**/test_*.py`는 결정적 단위·통합·회귀 테스트다. 금융 수치, 데이터 출처, 인증 및 개인정보, 입력 범위, Output Guard, 그래프/프런트 연결 검증을 보존한다. 운영에 존재하지 않는 의미 검수 모델의 호출/응답 복구 테스트는 제거하거나 Collector 수락 검증으로 이전한다.
- `backend/agent_test/`가 설치된 경우에는 골드셋 기반 AI 품질 평가와 실제 API E2E 실행을 이 폴더에서 선택 실행한다. pytest 기본 수집 경로(`tests`, `agent`)와 구분한다. 평가 프레임워크 자체 검증은 `uv run python -m pytest -q agent_test/tests`로 별도 실행한다(해당 폴더가 있을 때). 실제 LLM/DB 평가는 기존 실행 진입점 및 안내를 따른다.
- 기존 회귀 테스트의 파일명에 과거 버전이 남아 있어도 검사 대상이 다르면 보존한다. 테스트를 합칠 때에는 입력·실패 조건·assertion의 동등성을 확인한다. 현재 유효한 테스트를 단순 개수 축소나 CI 통과 목적으로 삭제하지 않는다.
- `.github/workflows/ci.yml`, 운영 코드, 골드셋과 로그 저장 정책은 변경하지 않는다. 기존 `evidence_refs` 등 원본 데이터 근거 계약은 삭제된 에이전트와 별개이므로 유지한다.

### 로컬 검증 순서 (저장소 루트, PowerShell)

```powershell
uvx ruff check backend
Push-Location backend
uv run python -m pytest --collect-only -q
uv run python -m pytest -q
Pop-Location
git diff --check
```

수집 성공과 실제 테스트 성공을 구분한다. DB 통합 테스트의 skip은 pass로 집계하지 않는다. 운영 에이전트의 실제 품질/비용/지연은 별도 골드셋 평가로 검증한다.
