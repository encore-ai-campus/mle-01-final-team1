# 테스트와 CI

## 테스트 위치

| 경로 | 대상 | 실행 위치 |
|---|---|---|
| `backend/tests/` | API, 상담 그래프, 검색·Fund·검수·최종 답변 통합 | `backend/` |
| `backend/agent/**/testing/`, `backend/agent/**/tests/`, `backend/agent/dev_evaluation/` | 각 Agent·Supervisor 단위 계약 | `backend/` |
| `backend/tests/test_frontend_api_contract.py` | API 경로·응답 필수 키·실제 그래프 진행 노드·프런트 표시 레지스트리 대조(`frontend/src`가 없으면 건너뜀) | `backend/` |
| `backend/agent_test/tests/` | 평가 도구 자체의 결정적 계약 및 골드셋 파일 구조 검사(실제 평가 실행 아님) | `backend/` |
| `frontend/tests/` | SSE, 후보 전달, 검수 표시, 계산 화면 회귀 테스트 | `frontend/` |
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
uvx --from ruff==0.17.7 ruff check backend
uvx --from ruff==0.17.7 ruff check --select F,E9 tests scripts
```

정리 작업에서는 다음 도구도 사용했다. CI에는 넣지 않는다.

| 도구 | 용도 |
|---|---|
| `vulture` | 참조되지 않는 함수·모듈 후보 탐지(FastAPI 라우트, 데코레이터 등록 도구는 오탐) |
| `pylint symilar` | 중복 코드 블록 탐지 |

## CI

하나의 `.github/workflows/ci.yml`, 기존 `backend` 작업 하나를 유지한다. PR 및 main push에서 변경 경로에 맞는 검사만 실행한다. 문서·다이어그램·README만 수정하면 의존성 설치도 생략한다. 배포나 실제 외부 LLM/DB 호출을 추가하지 않는다.

| 변경 영역 | 자동 검사 |
|---|---|
| `backend/` 운영·기존 테스트 | Ruff + 기존 백엔드 오프라인 pytest (API 계약 포함) |
| `backend/agent_test/` | Ruff + 평가 프레임워크 자체 테스트만 |
| `frontend/` | API 계약 pytest + Node 테스트 + TypeScript/Vite 빌드 |
| `scripts/`, 루트 `tests/`, `notebooks/` | 데이터 파이프라인 Ruff + pytest |
| `data/`, `schema/`, `ontology/` | 데이터 파이프라인 + 백엔드 회귀 검사 |
| 백엔드 의존성·Python 버전 파일 | 백엔드 + 평가 프레임워크 + 데이터 파이프라인 |
| CI, 기타 루트 설정 또는 분류되지 않은 경로 | 전체 검사 |

여러 영역이 변경되면 검사 범위를 합집합으로 실행하고 중복 설치나 API 계약 테스트는 하지 않는다. 삭제/이름 변경도 검사 범위에 반영한다. 비교 기준 커밋을 찾을 수 없거나 수동 실행(`workflow_dispatch`)인 경우 전체 검사한다. shallow checkout에서 여러 커밋을 한꺼번에 push할 때도 기준 커밋이 없으면 전체 검사로 폴백한다. 문서 변경을 포함한 모든 PR에 작업 결과가 남으므로 경로 필터로 워크플로우 자체를 생략하지 않는다.

- Python 3.12, uv 0.13.14, Ruff 0.17.7, `uv sync --locked` 및 Node 24, `npm ci`를 유지한다. GitHub Actions 참조는 기존 검토 SHA로 고정한다.
- 같은 브랜치/PR의 오래된 실행은 취소한다. 설치가 성공한 영역은 앞선 검사 실패와 관계없이 독립적으로 검사하며 실패를 숨기지 않는다.
- 전체 회귀 확인은 GitHub Actions의 ci → Run workflow 또는 아래 로컬 전체 검사 명령으로 수행한다. DB/LLM 통합 및 품질 평가는 별도 실행한다.
- Windows에서도 JSON 리포트 읽기/쓰기에 UTF-8을 명시한다. `PYTHONUTF8` 강제 설정으로 테스트의 잘못된 인코딩을 숨기지 않는다.

### 에이전트 변경 시 계약

백엔드의 공개 진행 이벤트 허용 목록은 `backend/services/state_observability.py`의 `NODE_AGENTS`가 관리한다. 프런트엔드의 표시 레지스트리는 `frontend/src/api/progressAgents.json`이다. 실제 노드/에이전트 추가·삭제 시 두 경계를 의도적으로 함께 수정한다. 레지스트리에서 진행 표시와 완료 칩 이름을 가져오므로 UI의 중복 목록은 수정할 필요가 없다. 등록되지 않은 이벤트는 이전과 같이 차단한다.

현재 검수 판정은 `acceptance_status` / `acceptance_task_review`를 사용한다. 이전 저장 응답에 현재 판정 필드 자체가 없을 때만 과거 검수 상태를 호환 표시한다. 구버전 Excel 컬럼은 UNKNOWN으로 유지하고 실제 근거 참조(evidence_refs)는 변경하지 않는다.

## 검수 노드 제거 이후 테스트 기준

- 운영 그래프는 별도 Evidence/Reflection 노드를 호출하지 않는다. Collector의 `run_acceptance()`가 현재 task/run/revision, 검색 출처, Fund 원본과 재현 계산, 선행 작업 정합성을 검증한다. 이전 `evidence`/`reflection` 판정은 새 `acceptance` 판정으로 재사용하지 않는다.
- `tests/` 및 `agent/**/test_*.py`는 결정적 단위·통합·회귀 테스트다. 금융 수치, 데이터 출처, 인증 및 개인정보, 입력 범위, Output Guard, 그래프/프런트 연결 검증을 보존한다. 운영에 존재하지 않는 의미 검수 모델의 호출/응답 복구 테스트는 제거하거나 Collector 수락 검증으로 이전한다.
- `backend/agent_test/`가 설치된 경우에는 골드셋 기반 AI 품질 평가와 실제 API E2E 실행을 이 폴더에서 선택 실행한다. pytest 기본 수집 경로(`tests`, `agent`)와 구분한다. 평가 프레임워크 자체 검증은 `uv run python -m pytest -q agent_test/tests`로 별도 실행한다(해당 폴더가 있을 때). 실제 LLM/DB 평가는 기존 실행 진입점 및 안내를 따른다.
- 기존 회귀 테스트의 파일명에 과거 버전이 남아 있어도 검사 대상이 다르면 보존한다. 테스트를 합칠 때에는 입력·실패 조건·assertion의 동등성을 확인한다. 현재 유효한 테스트를 단순 개수 축소나 CI 통과 목적으로 삭제하지 않는다.
- CI 검사는 현재 계약을 검증하며, 백엔드 운영 에이전트와 골드셋/로그 저장 정책을 변경하지 않는다. 기존 `evidence_refs` 등 원본 데이터 근거 계약은 삭제된 에이전트와 별개이므로 유지한다.

### 로컬 검증 순서 (저장소 루트, PowerShell)

```powershell
uvx --from ruff==0.17.7 ruff check backend
uvx --from ruff==0.17.7 ruff check --select F,E9 tests scripts
uv sync --project backend --locked
Push-Location backend
uv run --no-sync python -m pytest -q -ra
uv run --no-sync python -m pytest -q -ra agent_test/tests
Pop-Location
uv run --project backend --no-sync python -m pytest -q -ra tests
Push-Location frontend
npm ci --no-audit --no-fund
npm test
npm run build
Pop-Location
git diff --check
```

수집 성공과 실제 테스트 성공을 구분한다. DB 통합 테스트의 skip은 pass로 집계하지 않는다. 운영 에이전트의 실제 품질/비용/지연은 별도 골드셋 평가로 검증한다.
