# 개발 모드 상담 검증 및 골드셋

## 설치 및 활성화

이 덮어쓰기 패키지는 GitHub `main` 커밋 `026eafc6ca59eeca2d606b49171f1e3ea3d7937a`의 기존 파일을 기준으로 작성했다. 압축을 풀어 루트의 `.gitignore`, `backend/`, `docs/`를 저장소 루트에 병합하고 같은 이름의 파일을 덮어쓴다. 적용 스크립트나 Git 브랜치 생성은 필요하지 않다. 기존 파일은 `backend/agent/graph/runtime.py`, `backend/agent/node_agents/search/engine.py`, `.gitignore`, `backend/pyproject.toml`만 수정했다. 해당 파일에 아직 커밋하지 않은 변경이 있다면 먼저 백업하거나 비교 병합한다. 이 기준 이후 main에 추가 변경이 들어온 경우에도 비교 병합한다.

`cd backend` 후 `uv sync`로 개발 의존성인 openpyxl을 설치하고 로컬 uv.lock을 갱신한다. 기존 백엔드 `.env`의 `APP_ENV=development`를 사용한다. 운영 모드, 미설정 또는 다른 값에서는 조회/저장을 하지 않는다. API 스키마, 프런트, Supervisor 명령, State 및 LLM 입력은 변경하지 않는다.

## 결과 경로

`backend/logs/dev_evaluation/YYYY-MM-DD/consultation_eval_HHMMSS_<turn_id>_<unique>.xlsx`와 동일 이름의 `_trace.csv`가 생성된다. 날짜는 KST. 파일은 상담 턴별로 분리하며 수동 골드셋을 덮어쓰지 않는다. 루트 `.gitignore`의 `/backend/logs/` 규칙으로 결과 파일을 포함한 백엔드 로그 폴더 전체를 Git에서 제외한다. 이미 추적된 파일은 자동으로 추적 해제되지 않는다. CSV는 02 시트의 평탄화된 데이터이며 UTF-8 BOM이다. Excel에서 열고 필터링할 수 있다.

| 시트 | 내용 |
|---|---|
| 01_상담기록 | 질문, 최종 답변, 검증 상태, 호출 작업 및 실행 시간 |
| 02_검색근거추적 | 작업/실행/시나리오/자료 ID별 검색·검토·선정·계산·최종 근거 상태, 순위, 검색 당시 값, 원본 조회 상태 |
| 03_중간최종근거 | Fund 계산 provenance 및 metric 참조, Evidence/Reflection 작업 단위 검수, 검증된 Final Advice 섹션과 카드 참조 |
| 04_금융상품원본 | FinancialProduct, ProductDisclosure, RateOption, Institution 노드의 등록 속성 및 연결 정보 |
| 05_정책원본 | YouthPolicy, Benefit 등록 속성, 정책의 연결 혜택·지역·기관 |
| 06_근거원본 | Evidence 원본, Neo4j 직접 속성 참조의 필드/현재 값 |
| 07_골드셋평가 | 자료별 수동 정답과 검색/선정/최종 평가. 빈 행을 추가하여 미검색 정답을 입력할 수 있다. |
| 08_노드상태추적 | 노드 실행 순서대로 한 행씩: 상태(status·reason_code), 원인 요약(cause), phase·계획 revision 전이, 작업 상태 전이(예: `pending→running: a, b`), 수집한 에이전트 결과(상태·코드·누락 필드와 출처 input/product), 검수 결과, 생성한 질문, 기록한 state 필드. 사용자 문장·금액·검색어는 남기지 않고 식별자와 코드만 기록한다. 00_정리와 요약 CSV의 `노드 처리 흐름`은 이 시트를 한 줄씩 요약한 것이다. |
| 09_긴텍스트 | Excel 셀 길이 제한을 넘긴 내용을 분할 저장. 필요한 경우만 생성. |

## 해석 및 주의사항

- `retrieved`는 전체 DB 스캔 또는 ANN 풀 전체가 아니라 검색기가 반환하고 계약 검증을 통과한 후보를 의미한다. `reviewed`는 실제 selector 입력 경계에 도달한 후보로, selector 자체가 규칙 기반일 수도 있다. `selected`는 검색 에이전트 출력이다. 사실 조사 모드의 추천 단계는 `N/A`로 기록한다.
- `YES`는 기록된 단계 또는 명시적 근거 참조가 있다는 뜻이다. `NO`는 관측된 단계의 목록에 없거나 완료된 후보 출력에 없는 경우다. `UNKNOWN`은 충분한 기록 또는 명시적 연결이 없음을 의미하며 오답/미사용으로 단정할 수 없다. 최종 활용은 검증 및 렌더링이 완료된 답변의 구조화 참조를 기준으로 한다. 자연어 텍스트에서 ID를 추정하지 않는다.
- Evidence/Reflection 검수는 작업 단위 결과이며 개별 후보 검증 성공과 동일하지 않다. Fund 및 최종 활용은 명시적 task/run/candidate, public fact 또는 유일하게 연결되는 근거 참조를 사용한다. 복잡한 간접 계산 계보/이전 턴의 참조는 일부 UNKNOWN일 수 있다.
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
