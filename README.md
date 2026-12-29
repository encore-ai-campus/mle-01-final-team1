# 청년 금융상담 GraphRAG

청년정책과 예금·적금·전세자금대출 정보를 조회하고, 검색 근거를 바탕으로 저축과 금융 목표를 상담하는 팀 프로젝트입니다. React·Vite 프런트엔드, FastAPI·LangGraph 백엔드, PostgreSQL, Neo4j를 사용합니다.

## 로컬에서 실행하기

Windows PowerShell에서 실행합니다. Git, Node.js 22 이상과 npm, uv를 준비하세요. 백엔드는 [`backend/.python-version`](backend/.python-version)에 지정된 Python 3.12를 사용합니다.

### 1. 저장소 받기 및 설치

```powershell
git clone https://github.com/encore-ai-campus/mle-01-final-team1.git
cd mle-01-final-team1
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

[`setup.ps1`](setup.ps1)은 환경 파일이 없을 때 예시를 복사하고, `uv sync`와 `npm ci`로 의존성을 설치합니다. 백엔드와 프런트엔드의 잠금 파일은 저장소에 포함돼 있습니다. 이미 받은 저장소에서는 루트에서 설치 명령만 실행하세요.

### 2. 환경변수 설정

[`backend/.env.example`](backend/.env.example)을 참고해 로컬 `backend/.env`를 채웁니다. 백엔드는 시작할 때 PostgreSQL에 연결하므로 프로필 테이블이 준비된 팀 개발 DB 연결 정보와 JWT 비밀키를 설정한 뒤 실행합니다.

| 설정 | 필요한 값과 용도 |
| --- | --- |
| PostgreSQL | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`. 로그인, 프로필, 상담 기록에 사용합니다. 팀 연결 정보는 [공용 DB 운영 가이드](docs/data/Supabase%20공용%20DB%20운영%20가이드.md)를 참고하세요. |
| JWT | `JWT_SECRET_KEY`. 로그인 토큰을 서명하고 검증하는 백엔드 비밀키입니다. |
| Neo4j | `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, 필요 시 `NEO4J_DATABASE`. 적재된 상품·정책 그래프와 벡터 인덱스를 조회하는 데 사용합니다. |
| OpenAI | `OPENAI_API_KEY`, `OPENAI_MODEL`. 상담 워크플로우의 모델 호출과 정책 검색용 임베딩 생성에 사용합니다. |
| 개발 모드 및 추적 | 로컬에서는 `APP_ENV=development`를 사용합니다. Langfuse 추적을 쓰려면 키와 `LANGFUSE_BASE_URL`을 설정하고, 추적 없이 실행하려면 `LANGFUSE_ENABLED=false`로 설정합니다. |

로컬 프런트엔드의 `/api` 요청은 [Vite 프록시](frontend/vite.config.ts)를 통해 `http://127.0.0.1:8000`으로 전달됩니다. 실제 접속 정보와 키는 각자의 환경 파일에만 설정하세요.

### 3. 실행 및 확인

루트에서 아래 명령을 실행하면 백엔드와 프런트엔드 터미널이 열립니다. 각각 `Ctrl+C`로 종료할 수 있습니다.

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

- [프런트엔드](http://127.0.0.1:5173)에서 로그인 화면을 열고, 테스트 계정으로 상담을 실행합니다.
- [API 상태](http://127.0.0.1:8000/api/health)에서 `"status": "ok"`를 확인합니다. [FastAPI 문서](http://127.0.0.1:8000/docs)는 개발 모드에서 열 수 있습니다.
- 로그인에는 팀 PostgreSQL 연결이 필요하고, 상품·정책 상담에는 Neo4j와 OpenAI 설정이 필요합니다.

수동 실행할 때는 루트에서 터미널을 두 개 열고 다음 명령을 각각 실행합니다.

```powershell
cd backend
uv run --no-sync uvicorn api.main:app --reload --host 127.0.0.1 --port 8000
```

```powershell
cd frontend
npm run dev -- --host 127.0.0.1
```

## 코드 위치

| 경로 | 역할 |
| --- | --- |
| [`frontend/`](frontend/) | 로그인, 프로필, 상담 화면 |
| [`backend/api/`](backend/api/) | FastAPI의 로그인·프로필·상담 엔드포인트 |
| [`backend/agent/`](backend/agent/) | Supervisor, 상품·정책 검색, 근거 검수와 답변 생성 |
| [`data/processed/`](data/processed/) | 적재에 사용하는 금융상품·청년정책 정제 JSON |
| [`scripts/`](scripts/) | Neo4j 스키마·적재, 정책 임베딩, 데이터 검증 스크립트 |
| [`docs/`](docs/README.md) | 기능별 설계·계약 문서, 테스트와 CI 안내 |

## 상담 가드레일

상담 API는 입력의 지정된 민감정보를 가리고 타인 정보·내부 지침 공개 요청과 명확한 미지원 상품 조회를 검사합니다. 답변에서는 금융 근거와 승인·수익 보장 문구, 민감정보와 등록된 시스템 지침의 복사 구절을 검사합니다. 일반 API와 SSE가 같은 검사 경로를 사용합니다. 카드·대시보드의 보장 문구도 전송·저장 전에 확인합니다.

NeMo Guardrails 0.25.0의 이메일 검사는 입력·출력에 선택적으로 연결돼 있습니다. 기본 모드는 `off`이며 `observe`는 판정을 기록하고 `enforce`는 제한을 적용합니다. LLM Self-Check는 합성 사례를 이용한 별도 평가 단계입니다. [NeMo 설정과 적용 범위](guardrails/implementation-guide.md#nemo-검사-설정)

| 검증 결과 | 확인 범위 |
| --- | --- |
| 관련 회귀 테스트 310건 통과 | 입력 마스킹·제한, 출력 정책, 일반 API·SSE의 로컬 테스트 |
| NeMo 이메일 비교 | 합성 차단 대상 누락 9/17 → 6/17, 정상 오차단 0/19. 공식 문의 이메일 입력 1건은 과잉 마스킹 |
| LLM Self-Check 반복 평가 | gpt-4o-mini로 합성 사례 40건을 지침별 3회 평가. 후보 지침별 누락·오탐이 달라 미사용 사례 추가 검증 필요 |

수치는 각 합성 평가와 로컬 테스트에 한정합니다. 실제 모델 응답, 운영 DB·인증 및 NeMo 운영 설정은 별도 확인이 필요합니다. [가드레일 최종 성능 요약](guardrails/evaluation.md#최종-성능-요약) · [13개 항목 점검표](guardrails/checklist.md) · [Self-Check 반복 평가](guardrails/nemo-self-check-repeat.md)

## Neo4j 적재·검증 및 GraphRAG PoC

처음 적재할 때는 저장소 루트에서 입력을 점검하고, [Neo4j 적재 및 검증 가이드](docs/neo4j/ingestion-and-validation.md)의 스키마 적용·적재·임베딩 등록 순서를 따릅니다.

```powershell
uv run --project backend --no-sync python -X utf8 scripts/neo4j_ingest.py --data-dir data/processed --mode dry-run
```

| 산출물 | 실행 결과와 재현 방법 |
| --- | --- |
| 적재 성공·실패 로그 | [적재 재현 문서](docs/neo4j/reload-reproducibility.md) · [12월 4일 실행 로그](docs/neo4j/load-execution-2026-12-04.json) |
| 중복 방지 및 무결성 | [재적재 중복 방지](docs/neo4j/reload-reproducibility.md) · [그래프 무결성](docs/neo4j/graph-integrity.md) |
| Cypher 및 그래프 검색 | [Cypher 질의·근거 검증](docs/neo4j/cq-evidence.md) · [검색기 통합 테스트](docs/neo4j/ingestion-and-validation.md#그래프-검색기-통합-테스트-재검증-2026-12-03) |
| 벡터 검색·GraphRAG PoC | [벡터 인덱스 실측](docs/neo4j/vector-index.md) · [GraphRAG PoC 실행 결과](https://github.com/encore-ai-campus/mle-01-final-team1/blob/0940086da43e20a2cf0b61e1199192b1735faabe/docs/neo4j/graphrag-poc.md) |

PoC의 대표 질문은 청년 월세 지원사업과 WON플러스예금 12개월 단리 기본금리입니다. PoC 실행 문서에서 질문, 실제 검색 경로, 사용한 원본 근거, 최종 답변과 판정을 확인할 수 있습니다.

## 빌드 및 배포 파일

- 프런트엔드는 `frontend`에서 `npm run build`로 `dist/`를 생성합니다. [Vercel 설정](frontend/vercel.json)은 SPA 경로를 처리합니다. 서비스 배포 시 실제 `/api` 요청은 백엔드로 전달되도록 구성합니다.
- 백엔드는 [Dockerfile](backend/Dockerfile)을 사용합니다. 빌드 컨텍스트는 `backend/`이고, 실행 시 플랫폼의 `PORT`를 사용합니다. 기본 포트는 8000입니다. 배포 환경에는 위 백엔드 환경변수와 해당 프런트엔드 주소를 `CORS_ORIGINS`에 설정합니다.
