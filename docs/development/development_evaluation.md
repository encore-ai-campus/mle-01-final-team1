# 개발 모드 상담 검증 및 골드셋

이 문서는 기존 개발 모드의 상담 추적 기능과 별도 `backend/agent_test` 통합 평가 기능을 구분한다. 아래 설치 및 활성화부터 로컬 확인까지는 기존 상담 추적 기능의 도입 기록이며, 신규 통합 평가기의 사용 방법은 마지막 절을 참조한다.

## 설치 및 활성화

이 덮어쓰기 패키지는 GitHub `main` 커밋 `026eafc6ca59eeca2d606b49171f1e3ea3d7937a`의 기존 파일을 기준으로 작성했다. 압축을 풀어 루트의 `.gitignore`, `backend/`, `docs/`를 저장소 루트에 병합하고 같은 이름의 파일을 덮어쓴다. 적용 스크립트나 Git 브랜치 생성은 필요하지 않다. 기존 파일은 `backend/agent/graph/runtime.py`, `backend/agent/node_agents/search/engine.py`, `.gitignore`, `backend/pyproject.toml`만 수정했다. 해당 파일에 아직 커밋하지 않은 변경이 있다면 먼저 백업하거나 비교 병합한다. 이 기준 이후 main에 추가 변경이 들어온 경우에도 비교 병합한다.

`cd backend` 후 `uv sync`로 개발 의존성인 openpyxl을 설치하고 로컬 uv.lock을 갱신한다. 기존 백엔드 `.env`의 `APP_ENV=development`를 사용한다. 운영 모드, 미설정 또는 다른 값에서는 조회/저장을 하지 않는다. API 스키마, 프런트, Supervisor 명령, State 및 LLM 입력은 변경하지 않는다.

## 결과 경로

`backend/logs/dev_evaluation/YYYY-MM-DD/consultation_eval_HHMMSS_<turn_id>_<unique>.xlsx`와 동일 이름의 `_trace.csv`가 생성된다. 날짜는 KST. 파일은 상담 턴별로 분리하며 수동 골드셋을 덮어쓰지 않는다. 루트 `.gitignore`의 `/backend/logs/` 규칙으로 결과 파일을 포함한 백엔드 로그 폴더 전체를 Git에서 제외한다. 이미 추적된 파일은 자동으로 추적 해제되지 않는다. CSV는 02 시트의 평탄화된 데이터이며 UTF-8 BOM이다. Excel에서 열고 필터링할 수 있다.

| 시트 | 내용 |
|---|---|
| 01_상담기록 | 질문, 최종 답변, 검증 상태, 호출 작업 및 실행 시간 |
| 02_검색근거추적 | 작업/실행/시나리오/자료 ID별 검색·검토·선정·계산·최종 근거 상태, 순위, 검색 당시 값, 원본 조회 상태 |
| 03_중간최종근거 | Fund 계산 provenance 및 metric 참조, Collector acceptance 작업 단위 수락 검증, 검증된 Final Advice 섹션과 카드 참조 |
| 04_금융상품원본 | FinancialProduct, ProductDisclosure, RateOption, Institution 노드의 등록 속성 및 연결 정보 |
| 05_정책원본 | YouthPolicy, Benefit 등록 속성, 정책의 연결 혜택·지역·기관 |
| 06_근거원본 | Evidence 원본, Neo4j 직접 속성 참조의 필드/현재 값 |
| 07_골드셋평가 | 자료별 수동 정답과 검색/선정/최종 평가. 빈 행을 추가하여 미검색 정답을 입력할 수 있다. |
| 08_노드상태추적 | 노드 실행 순서대로 한 행씩: 상태(status·reason_code), 원인 요약(cause), phase·계획 revision 전이, 작업 상태 전이(예: `pending→running: a, b`), 수집한 에이전트 결과(상태·코드·누락 필드와 출처 input/product), 검수 결과, 생성한 질문, 기록한 state 필드. 사용자 문장·금액·검색어는 남기지 않고 식별자와 코드만 기록한다. 00_정리와 요약 CSV의 `노드 처리 흐름`은 이 시트를 한 줄씩 요약한 것이다. |
| 09_긴텍스트 | Excel 셀 길이 제한을 넘긴 내용을 분할 저장. 필요한 경우만 생성. |

## 해석 및 주의사항

- `retrieved`는 전체 DB 스캔 또는 ANN 풀 전체가 아니라 검색기가 반환하고 계약 검증을 통과한 후보를 의미한다. `reviewed`는 실제 selector 입력 경계에 도달한 후보로, selector 자체가 규칙 기반일 수도 있다. `selected`는 검색 에이전트 출력이다. 사실 조사 모드의 추천 단계는 `N/A`로 기록한다.
- `YES`는 기록된 단계 또는 명시적 근거 참조가 있다는 뜻이다. `NO`는 관측된 단계의 목록에 없거나 완료된 후보 출력에 없는 경우다. `UNKNOWN`은 충분한 기록 또는 명시적 연결이 없음을 의미하며 오답/미사용으로 단정할 수 없다. 최종 활용은 검증 및 렌더링이 완료된 답변의 구조화 참조를 기준으로 한다. 자연어 텍스트에서 ID를 추정하지 않는다.
- Collector의 acceptance는 작업 단위 수락 검증이며 개별 후보 검증 성공과 동일하지 않다. 현재 상태는 `acceptance_task_review`를 확인한다. 기존 `evidence_task_review`와 `reflection_task_review` 열은 과거 리포트 형식 호환을 위해 UNKNOWN으로 유지한다. Fund 및 최종 활용은 명시적 task/run/candidate, public fact 또는 유일하게 연결되는 근거 참조를 사용한다. 복잡한 간접 계산 계보/이전 턴의 참조는 일부 UNKNOWN일 수 있다.
- 검색 당시 스냅샷과 재조회 시점의 DB 속성을 분리한다. 원본 시트의 `lookup_at`, `data_hash`, `lookup_status`로 확인한다. `NOT_FOUND`, `DUPLICATE_ID`, `ERROR`, `FIELD_NOT_FOUND`를 별도로 기록한다. 전체 DB나 임베딩을 덤프하지 않는다. 노드 ID는 파라미터 바인딩으로 조회하며 정해진 노드 유형만 허용한다. 실제 Cypher 및 연결 검증은 프로젝트 DB에서 수행해야 한다.
- CSV에는 원본 노드 속성 시트가 포함되지 않으므로 원본 확인 및 골드셋 편집은 XLSX를 권장한다. 원본은 턴 내 유형/ID로 중복 제거한다. 날짜별 단일 누적 파일은 만들지 않는다(Excel 파일 잠금 및 수동 평가 덮어쓰기 방지).
- **개인정보 주의:** 합성 테스트 질문으로 실행한다. 프로필 전체, 인증 정보, 계산 원시 입력, 임베딩은 내보내지 않지만 질문과 답변 및 검색 조건에는 개인정보나 재무 정보가 남을 수 있다. 패턴 마스킹은 완전한 익명화가 아니다. 로그 공유 전 사람이 점검하고 필요 시 삭제한다. 사용자 개인 데이터가 포함된 운영 상담에 development를 사용하지 않는다. Windows Excel에서 수식 실행을 방지하기 위해 외부 문자열을 텍스트로 저장한다.
- 조회와 저장은 그래프 종료 후 동기 실행하므로 약간의 응답 지연이 추가될 수 있다. 읽기 전용 조회 및 저장 오류는 상담의 정상 결과를 변경하지 않는다. LLM/임베딩 추가 호출은 없다. 그래프 실행 오류도 가능한 범위에서 기록한다. API 입력 검증 단계에서 거절되어 그래프를 호출하지 않은 요청은 기록하지 않는다.

## 로컬 확인

```powershell
cd backend
uv sync
uv run python -m unittest agent.dev_evaluation.test_dev_evaluation -v
```

기존 백엔드 및 웹을 실행하고, 합성 질문으로 상품 추천/정책 추천/재무 계산/추가 질문을 각각 시험한다. `backend/logs/dev_evaluation`에 두 파일이 생성되는지, 원본의 ID/금리와 추적 시트를 대조한다. `APP_ENV=production`으로 변경 후 백엔드를 재시작하여 새 로그가 생성되지 않는지도 확인한다.

기준 커밋의 기존 수정 대상 4개 파일은 Git blob SHA를 대조하여 동일함을 확인했다. 수정 후 독립 단위 테스트 5개 통과, Python 구문 검사 및 Git ignore 적용을 확인했다. 전체 저장소와 실서비스 Neo4j/LangGraph를 연결한 통합 테스트는 아직 수행하지 않았으므로 실제 로컬 검증이 필요하다. `uv.lock`은 패키지에 포함하지 않으며 `uv sync`로 기존 프로젝트 환경에서 갱신한다.

---

## Multi-Agent 통합 평가 (`backend/agent_test`)

기존 상담 추적 기능(`agent.dev_evaluation`)과 독립적으로 에이전트별 골든셋 평가 및 전체 상담 E2E 평가를 실행한다. 기존 운영 에이전트와 `backend/tests`는 유지하고, 기존 Supervisor·Fund 평가기 및 E2E 실행기를 가능한 범위에서 재사용한다. 평가 전용 코드, 질문·정답, KPI 설정 및 실행 결과는 `backend/agent_test`에 모아 관리한다.

이 절은 별도 배포된 `agent_test_package.zip`의 초기 구현을 기준으로 한다. 루트 `.gitignore` 및 이 문서만 적용해서는 평가 프로그램이 설치되지 않는다. 실제 실행 옵션 및 데이터 계약의 상세 내용은 [통합 평가기 README](../../backend/agent_test/README.md)를 기준으로 한다.

### 실행 방법

저장소 루트에서 기존 `agent_test_package.zip`을 압축 해제한 뒤 실행한다. 기존 평가 폴더가 있으면 직접 편집한 골든셋과 평가 결과를 먼저 보존한다. 별도 CI/CD 추가나 의존성 변경은 요구하지 않는다.

```powershell
cd backend
uv run python -m agent_test.run
```

| 번호 | 평가 대상 | 주요 평가 기준 |
|---:|---|---|
| 1 | Supervisor | Decision 템플릿·전략·연속성, Planning 실행계획, 정보 계약, 호출 효율 |
| 2 | Profile Agent | 정보 추출·조회·수정 제안·보존, 상담 기억 조회·관련성 및 사용자 격리 |
| 3 | Financial Product Agent | 조건 적합성, 금리 및 후보 순위, 원본 정보 정확성 |
| 4 | Policy Agent | 자격조건, 모집 상태, 지원 혜택 및 후보 순위 |
| 5 | Fund Agent | 도구 선택, 입력값, 독립 금융 계산 기준과의 일치 |
| 6 | Final Advice Agent | 개별 업무, 검증 후보 보존, 근거·수치, 시나리오 종합, 답변 품질 |
| 7 | E2E | 실제 상담 API 연결, 상담 완료 및 기대 요구사항 |
| 8 | 전체 평가 | 1~7 통합 실행 및 종합 결과 저장 |
| 9 | 평가기 및 골든셋 자체 검증 | API 호출 없는 구조·채점 검증 |
| 0 | 종료 | - |

1~8 선택 후 실행 모드와 평가 범위(전체/앞 3개/이전 오답)를 선택한다. Fixture/Replay는 가상 데이터와 고정 호출을 사용하는 계약 검증이며 Live는 실제 LLM/Neo4j 경로의 평가이다. 두 실행 모드의 KPI는 합산하지 않는다. E2E는 전용 합성 계정과 테스트 서버를 준비한 Live 실행에서만 사용한다. 운영 DB를 연결한 서버에서는 실행하지 않는다.

```powershell
# 평가기 자체 검증
uv run python -m agent_test.run --check

# 전체 오프라인 평가 (실제 E2E 제외)
uv run python -m agent_test.run --all --mode fixture

# 개별 에이전트 실제 평가 및 의미 평가
uv run python -m agent_test.run --agent supervisor --mode live --judge

# 동일 모드에서 이전 오답 재평가
uv run python -m agent_test.run --agent fund_agent --mode fixture --failed-only

# 평가 결과 비교
uv run python -m agent_test.run --agent fund_agent --compare

# 전용 테스트 환경에서만: 전체 실제 평가 (API 비용 및 상담 기록 생성 가능)
uv run python -m agent_test.run --all --mode live --judge --allow-e2e
```

Live 환경은 기존 `backend/.env`와 운영 에이전트의 모델·Neo4j 설정을 사용한다. 의미 평가에는 `--judge`를 사용하고, 필요 시 `--judge-model` 또는 `EVAL_JUDGE_MODEL`을 지정한다. 기존 합성 E2E 계정 및 `E2E_SEED_PASSWORD` 등은 프로젝트의 테스트 환경에서 별도로 준비한다. 인증 정보는 골든셋과 결과에 입력하지 않는다.

### 골든셋 및 평가지표 관리

```text
backend/agent_test/
├── supervisor/
├── profile_agent/
├── financial_product_agent/
├── policy_agent/
├── fund_agent/
├── final_advice_agent/
├── e2e/
├── common/
├── reports/
├── tests/
├── run.py
└── README.md
```

각 평가 대상 폴더는 `golden_set/questions.json`, `golden_set/answers.json`, `metrics.json`, `evaluator.py`로 구성한다. 과거 실행 결과용 `results/`는 호환성을 위해 보존한다. 질문과 정답은 `case_id`로 연결하며 실제 에이전트에는 정답을 전달하지 않는다. 초기 패키지는 27개 예제 케이스를 제공한다. 기존 평가 자료에서 추가로 가져오는 파일은 원본을 변경하지 않으며 이미 가져온 데이터도 자동으로 덮어쓰지 않는다.

| 대상 | 주요 KPI |
|---|---|
| Supervisor | Template/Decision, Agent Selection, 필수·부가·조건부 정보, Memory Policy, 호출 효율 |
| Profile | 정보 추출·조회·보존 정확성, Memory Recall/Precision, Useful Context Recall, 사용자 격리 |
| 금융상품·정책 검색 | Constraint Satisfaction, Recall@3, Precision@3, Optimal Hit@1, nDCG@3, 정보 정확성 |
| Fund | 도구 선택 및 계산 정확성, 금액 오차 |
| Final Advice | 업무별 binding, 후보 보존, 수치·근거, 시나리오 coverage 및 지표별 비교, 답변 품질 |
| E2E | 상담 완료, 요구사항 충족, 관찰 가능한 연결 상태 |

검색 시 명백히 불충족하는 조건은 제외하고 사용자 정보 부족은 조건부 후보(`needs_check`)로 처리한다. 미확인 조건을 확정 자격으로 표현하지 않는다. 검색 골든셋은 평가 대상 검색 결과를 그대로 정답으로 사용하지 않고 독립적인 DB 조회 및 검수를 거쳐 확정한다. 전체 정답 집합이 미확정이면 공식 Recall/Precision/최적 순위로 해석하지 않는다. 정책은 동일한 혜택·비교 기준에서만 순위를 평가한다. 계산 결과는 별도 검증 기준을 사용하며 의미 평가가 필요한 결과는 자동 통과시키지 않는다.

원본 데이터 추출 명령(읽기 전용):

```powershell
uv run python -m agent_test.run --export-catalog product --out agent_test/catalog_products.json
uv run python -m agent_test.run --export-catalog policy --out agent_test/catalog_policies.json
```

`examples/catalog_judgment_example.json`을 참고해 검수 자료를 작성하고 `--build-gold`로 초안을 추가할 수 있다. 승인된 골든셋의 스냅샷 기준, 평가 기준일, 가중치 및 통과 기준을 고정한 뒤 성능을 비교한다. `--data-version`은 사용자가 확인한 스냅샷 버전을 명시하는 옵션이지 DB의 자동 동결을 보장하는 기능이 아니다.

### 결과 파일과 Git 관리 원칙

실행마다 고유한 `run_id`를 사용하며 이전 실행을 덮어쓰지 않는다. 새 결과는 `backend/agent_test/reports/<실행대상>_<mode>_<run_id>/`에 모인다. 종합 `summary.json`과 읽기용 `summary.md`는 실행 폴더에, `metrics.json`, `metadata.json`, `results.json`, `summary.csv`와 선택적 trace는 하위 `<agent>/`에 저장한다. 실패/검수/오류/미실행의 중복 JSON은 새로 생성하지 않으며 `summary.md`의 사례 목록과 `results.json`에서 확인한다. 전체 평가는 `all`, 단독 평가는 에이전트 이름으로 구분한다. 과거 파일은 삭제하지 않으며 `--compare`, `--failed-only`는 두 경로를 지원한다.

| 파일 | 내용 |
|---|---|
| `results.json` | 입력, 정답, 실제 출력 및 검사 결과 |
| `metrics.json` | KPI, 점수, 실행·채점 커버리지 및 수집 가능한 운영 지표 |
| `metadata.json` | 모델, 커밋, 실행 모드 및 골든셋 해시 등 |
| `summary.csv` | 케이스별 평가 요약 |

루트 `.gitignore`는 기존 `backend/logs/` 제외 규칙에 더해 통합 평가기의 실행 결과(`*/results/*`, `reports/*`), 기본 경로의 로컬 카탈로그 추출본(`catalog_products.json`, `catalog_policies.json`) 및 임시 파일(`*.tmp`)을 제외한다. 빈 폴더의 `.gitkeep`, 평가 소스, 검수된 합성 골든셋, 평가 기준 JSON은 추적 가능하도록 유지한다. 별도 경로에 내보낸 DB 스냅샷이나 민감한 자료는 커밋 전에 직접 확인한다. 이미 Git에서 추적 중인 결과는 `.gitignore`만으로 추적 해제되지 않는다.

### 구현 및 검증 범위

- 평가기 설치를 위해 운영 `backend/agent`를 변경할 필요는 없다. 현재 Profile과 Memory 서비스의 통합, 필수·부가정보의 명시적인 계약, DB 승인 전후 검증 및 세션 간 E2E 기억 활용은 별도 연동 또는 추가 검증이 필요하다.
- 기존 MemoryService 단독 평가의 성공을 통합 Profile Agent의 기억 관리 성공으로 간주하지 않는다. 관찰할 수 없는 기능은 검수 대기 또는 미지원으로 구분한다.
- 초기 평가 패키지의 공통 평가기 자체 테스트는 통과했으나, 실제 프로젝트 전체 checkout과 OpenAI/Neo4j/상담 API를 연결한 실연동 검증은 완료되지 않았다. 현지 개발 환경에서 9번 자체 검증과 개별 Fixture 평가를 먼저 수행한다.
- 골든셋과 지표 설정은 공식 평가 전에 검수·고정한다. 미측정 항목, 실행 오류, 오답, 의미 평가 대기는 서로 구분한다. 평가 결과에는 실제 상담 품질이나 통과율이 아직 검증되지 않은 경우 이를 명시한다.

평가 계약 v2는 `backend/agent_test/README.md` 상단을 기준으로 한다. 기존 결과와 골든셋을 보존하고 신규 사례는 draft로 추가한다. Profile Agent 안에서 기존 기억 기능을 평가하며, 인증된 통합 `prepare_context`/`record_memory` 및 Session 연결은 실제 구현 후 검증한다. E2E의 내부 DB·기억 추적이 없는 결과는 공식 전체 통과로 집계하지 않는다.

### Agent 평가 계약 v3 (geon/Agent)

기준 커밋 `157fea1d754e8e35b2881bb552d97507db39a1fc`. 기존 `golden_set/questions.json`, `answers.json`, CSV, 기존 회귀 테스트, 과거 보고서, 운영 Agent 및 CI/CD는 이 패치로 변경하지 않는다. 이전 절의 명시적 Fixture/Live 명령은 유지되지만, 옵션 생략 시 CLI 및 메뉴의 기본 정책은 아래와 같다.

| 대상 | 기본 모드 | 실제 평가 경계 |
|---|---|---|
| Supervisor | Live | 실제 Decision/Planner/서버 조립, 합성 Profile/Memory 포트 |
| Profile | Fixture | 실제 Profile 로직 및 격리 메모리/조회 경계 (LLM 강제 연결 없음) |
| Product/Policy | Live | 실제 Planner, Neo4j의 기존 read transaction, Selector |
| Fund | Live | 기존 실제 도구 선택·계산 평가기 |
| Final Advice | Live | 기존 실제 모델 및 합성 검증 결과 |
| E2E | 별도 명시 | 서버 측 테스트 쓰기 DB 격리 검증이 없으므로 이 버전에서는 실행 차단 |

```powershell
Set-Location backend
python -m agent_test.run --check
python -m agent_test.run --agent supervisor --list
python -m agent_test.run --agent supervisor --quick --judge
python -m agent_test.run --agent supervisor --judge
python -m agent_test.run --agent financial_product_agent --quick
python -m agent_test.run --agent policy_agent --mode fixture
python -m agent_test.run --all --mode fixture
# 실제 API 비용이 발생하는 독립 평가 기본 실행 (E2E 제외):
# python -m agent_test.run --all
# 이전 Supervisor v3 결과의 오프라인 부분 재채점 (API/DB 호출 없음):
# python -m agent_test.run --rescore-supervisor 'C:\path\to\results.json'
```

기존 CLI의 명시적 `--mode fixture/live`, `--case`, `--quick`, `--failed-only`, `--judge` 옵션은 유지한다. `--mode auto`가 추가되었다. Supervisor v3 골든셋은 Live 전용이므로 Fixture에서 0문항이 되는 것은 정상이며 `--check`로 파일/평가기 회귀를 검사한다. Product/Policy의 Fixture 문항은 Live 문항으로 변환하지 않는다. `--all`은 6개 독립 평가만 실행한다. E2E 어댑터 및 골든셋을 남겨 두되 로컬 서버의 DB 격리를 증명할 API 계약이 마련되기 전에는 실행할 수 없다. 기존 `--allow-e2e`만으로 차단을 우회할 수 없다.

#### Supervisor 관측과 채점

- `decision_oracle`: 최초 관측된 정상 Decision 응답의 route, 실제 전략 ID/PASS, `template_id@scenario_branch` 조합. Decision 호출/계약 오류/미호출과 최종 적용을 별도로 기록한다. 정상 응답 정확도와 관측 가능한 최초 시도 기준 정답 반환율의 분모는 다르다.
- `plan_oracle`: 실제 발행된 `execution_plan`/`scenario_state`의 분기 ID, 필수 역할, 선정 업무의 분기·대상·조회 필드, 의존 관계, 분기별 Fund 금액/금리 증거, 발행 정책을 검사한다. 정상 질문 대기 중 미발행 업무는 발행 실패로 세지 않는다. 초안/Composer의 선택만으로 발행 성공을 선언하지 않는다.
- `requirements_oracle`: 실제 관측된 Composer 계약의 `(scope, field)`를 비교한다. `strict_required=true`는 필수 정보 정확 일치, `false`는 최소 필수 충족을 검사한다. 부가 정보 차이는 정답·서비스 정책 재검수로 남긴다. 실제 `pending_input`은 별도 검사이며 필수 정보 선언 자체를 재질문으로 처리하지 않는다. 미확인 conditional trigger, scoped provenance, native fast path에 노출되지 않은 계약은 임의로 추정하지 않는다.
- Profile/Memory는 입력 fixture와 읽기 전용 합성 snapshot을 사용한다. 현재 제공된 v3 질문은 `input={}`이므로 실제 Profile prepare가 필요한 경우 기본 mock은 snapshot만 확인하고 추출 및 변경안을 만들지 않는다. 이 경우 평가 경계 제한을 기록하며 공식 집계에서 제외한다. `prepare_context` 등 운영에 연결되지 않은 통합 포트는 임의로 연결하지 않는다.
- Supervisor 평가 가중치: Decision 40, plan 35, requirements 25. 맥락/호출 제한은 필수 경계 검사 또는 별도 진단으로 표시한다. 기존 `agent_eval.v2` 점수와 직접 비교하지 않는다. `gold_status`는 원래 승인 상태를 유지한다. `diagnostic_status`는 검사 결과를 별도로 보여 주고 `check_coverage`는 채점 가능한 검사의 비율이다. `review_required`는 자동 승인하지 않는다.

#### 의미 평가 및 공통 보고서

Judge는 실제 출력 경로에 대한 JSON Pointer와 `value_json`을 반환한다. `quote`는 해당 문자열의 정확한 짧은 인용, `value`는 타입까지 같은 실제 값, `absent`는 지정 객체에 키가 없는 것을 검증한다. Judge 원문의 설명은 `reason`으로 분리한다. 잘못된 경로/인용/값은 검수 대기로 기록하고 무조건 승인하지 않는다. Supervisor의 Judge는 `actual.judge_evidence_view`에 기록된 실제 발행 계획·질문·정보 계약·호출 관측만 사용한다. 다른 Agent의 기존 Judge 호출 인터페이스는 동일하다.

결과 파일은 기존 `reports/<run>/<agent>/results.json`, `metrics.json`, `summary.csv`, `metadata.json`을 사용한다. `diagnostic_status_counts`, `decision_status_counts`, `decision_diagnostics`, `timings_seconds`, `stage_timings_seconds`로 분모와 측정 범위를 구분한다. `agent_execution_seconds`는 실제 Supervisor/Search/Final Advice 호출 경계 시간, `judge_seconds`는 별도 Judge 시간, `native_evaluator_seconds`는 Fund 실행·채점이 합쳐진 기존 호출 시간이다. Profile의 개별 호출 시간은 `stage_timings_seconds`에서 본다. 예외는 안전한 유형/계약 코드만 기록하고 가능한 Supervisor 중간 관측을 보존한다.

검색 Live는 기존 read transaction을 사용한다. 실제 DB 읽기 전용 계정 권한 및 데이터 스냅샷 동일성은 별도 환경 검증이 필요하다. `--data-version` 문자열만으로 동일 데이터를 확인할 수 없으므로 이 버전은 Live 공식 순위 KPI를 보수적으로 비활성화한다. 후보/검색/선정 기록과 참조 후보 hit는 진단 결과로 남긴다. Live 오류 시 Fixture로 대체하지 않는다.

`--rescore-supervisor`는 현재 골든셋의 ID·질문·입력·정답이 이전 결과에 기록된 값과 일치하는지 확인하고 실제 기록으로만 새 구조 검사 결과를 생성한다. 이전 Judge의 문자열 근거는 재승인하지 않으며 새 모델 호출도 없다. 결과는 `mode=rescore`, `agent_eval.v3-rescore`로 별도 저장한다. 관측이 없는 정보·계약 오류 원문은 복원하지 않는다.
