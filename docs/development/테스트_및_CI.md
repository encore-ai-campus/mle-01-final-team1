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
