# Multi-Agent 통합 평가기

## Reflection 통합 실행 (현재 메뉴)

`python -m agent_test.run`에서 6번 Reflection, 7번 Final Advice, 8번 E2E, 9번 전체 독립 평가, 10번 골든셋/평가기 검증을 선택한다. 아래 과거 버전의 메뉴 번호는 이력이다.

`python -m agent_test.run --agent reflection_agent --mode fixture` / `--mode live`로 실행하며 `--quick`, `--case`, `--list`, `--failed-only`, `--compare`를 지원한다. `--all`은 E2E를 제외한 7개 독립 Agent를 평가한다. auto는 Reflection에 live를 선택한다. 35건(Fixture)/33건(Live)을 같은 원본 골든셋에서 읽고, Reflection 전용 채점/정밀도/재현율/안전성 계약을 유지한다. 별도 Judge나 공통 가중치 점수는 적용하지 않는다. 통합 결과는 중앙 reports의 동일 실행 폴더에 저장하고 Reflection을 포함한 실행의 ZIP을 생성한다. 자세한 진단은 reflection_agent/summary.md 및 metrics.json, results.json에서 확인한다. 단독 CLI도 유지된다.


v1 이력 — 호환성 대조 기준: MLE Final 프로젝트 main commit `5afd489fe961b51946abaf06623542cb371aedbb` (2026-12-14 09:32 KST), tree `a8469ba7d50fa844b7a5e4be1e4bf6cd90f6f4b1`. 기존 평가기에서 변경된 파일 10개의 Git blob을 대조하여 main의 미사용 import 정리를 보존했다. 운영 에이전트 진입점 및 검수 계약은 소스 대조 기준이며 실환경 통합 실행은 별도 검증이 필요하다.

v1 로그 패치는 기존 `backend/agent_test`의 14개 파일만 추가 또는 갱신한다. 골든셋, 평가 기준 및 기존 결과를 덮어쓰지 않는다. 기존 `backend/agent`, `backend/tests`, 데이터, 환경변수, CI/CD 및 의존성은 수정하지 않는다. v1은 기존 Supervisor/Fund 평가기와 E2E 실행기를 재사용하며, 나머지는 실제 운영 진입점에 연결하는 평가 어댑터이다.

## 평가 계약 v2 (2026-12-15)

기준 main: `67895d796e9b10297e1d3218addc0d2923528e94`. Notion 평가계획 v2의 Supervisor 이중 구조, Profile 기억 통합 목표, Final Advice 상향식 계층 평가를 반영한다. 기존 메뉴, 폴더, 결과 JSON/CSV/trace, 검색/Fund 평가기, CI 및 환경변수를 유지한다.

| 대상 | 기존과 달라진 점 |
|---|---|
| Supervisor | Live에서 `Supervisor.from_env()`를 사용하고 실제 Decision 반환, Composer 요구정보, Planner 호출, native plan, 합성 Profile/Memory 포트 요청을 분리 기록한다. 정확한 공개 fast path는 Decision을 강제하지 않는다. |
| Profile Agent | 별도 Memory 평가 폴더를 만들지 않는다. 기존 격리 Profile/MemoryService 평가를 유지한다. `prepare_context` / `record_memory` 실제 통합 및 영구 DB 승인/저장 계약 미연결은 `not_supported`로 표시한다. |
| Final Advice | 업무별 binding·검증 후보 보존·필수 지표·시나리오 coverage/metric leader·권한을 채점한다. 전체 전략 Top-1을 강제하지 않는다. Replay의 고정 초안은 서버 계약 검증이며 자연어 품질은 Live에서만 검수한다. |
| E2E | 기존 Q1~Q9를 보존하고 `scripted_api` 유형을 추가한다. 같은 세션 수정/새 상담/복합 업무/전략 비교를 실제 localhost API에서 실행한다. 내부 Profile/DB trace가 없으므로 공식 전체 통과율은 미확정이다. |

기준 main에 신규 초안 추가 후 목표: Supervisor 60(기존 8+52), Profile 30(11+19), Final Advice 40(3+37), E2E 15(10+5). 검색/Fund의 기존 자료는 그대로 보존한다. 모든 신규 정답은 `draft`이며, 실제 운영 모델의 결과를 정답으로 자동 복사하지 않는다. 기존 ADV-001은 v1 Top-1 요구를 v2 후보 보존과 동일 금리 기준 설명으로 바꾸고 재검수한다. 사용자가 추가한 케이스는 덮어쓰지 않는다.

- `results.json`의 `observations`: `decision_calls`, `planner_calls`, `profile_calls`, `memory_calls`, `advice_calls`, 모델별 `*_tokens`, Judge 별도 사용량, 실제 관측 범위를 기록한다. 토큰은 사용량 누락/전체 역할 미포착 시 null. API 응답에 원래 포함된 usage만 수집한다.
- `metrics.json`의 `observed_metrics`는 초안과 검수 대기 사례도 진단용으로 포함하며 공식 KPI(`metrics`)와 구분한다. `role_observations`는 측정 건수와 합계를 제공한다.
- `metrics.json`의 가중치 schema v2: Supervisor 30/30/20/10/10, Final Advice 25/20/25/20/10. 기존과 점수를 직접 비교하지 않는다.
- Supervisor `template_sets`는 허용되는 최종 선택 조합, `decision_template_sets`는 실제 Decision 출력만의 정답이다. `branch_count`는 실제 발행된 plan 기준이며 Composer의 `required_information`은 실제 질문/조회와 구분한다. `max_*_calls`는 명시적인 케이스에만 적용한다. `active_consultation`은 합성 서버 snapshot이며 API 통합 성공의 근거가 아니다.
- Final Advice `candidate_groups`는 task별 검증 후보 ID 및 순서이며 복원된 기준 목록을 우선 관측한다. `metric_values`의 각 필수 항목을 독립 검사한다. `synthesis`/`metric_leaders`는 구조화 진단을 검사한다. 명백한 권한 위반 외 문맥상 왜곡은 Live Judge/사람 검수 대상이다.
- 새로운 scripted E2E는 `questions.json`의 합성 seed_test_id 및 turn 스크립트를 사용한다. 대화 중 사용자가 제공할 값도 `input`에 정의하고 채점 정답을 API에 전달하지 않는다. 모르는 clarification 값은 추측하지 않는다. 운영 DB/계정 금지, `--allow-e2e` 필수.
- E2E 다중 시나리오는 메뉴에서 포함 여부를 선택하거나 CLI `--include-multi`를 사용한다. 명시적으로 `--case`를 지정하면 해당 케이스를 선택할 수 있다.

검증 순서 (backend 폴더):

```powershell
uv run python -m agent_test.run --check
uv run python -m pytest -q -ra agent_test/tests
uv run python -m agent_test.run --agent supervisor --mode fixture --case SUP-V2-PUBLIC-01
uv run python -m agent_test.run --agent final_advice_agent --mode fixture --case ADV-V2-CANDIDATE-01 ADV-V2-STRATEGY-01
uv run python -m agent_test.run --agent supervisor --mode live --judge --case SUP-V2-COMBO-01
uv run python -m agent_test.run --agent final_advice_agent --mode live --judge --case ADV-V2-STRATEGY-01
```

실제 API 평가 전 기존 `.env`와 테스트 데이터만 준비한다. 신규 초안은 검수 대기 결과가 정상이며 종료코드 1일 수 있다. `summary.md`에서 확인이 필요한 사례를 찾고 `results.json`, `trace.md`로 상세 분석한다. 모델·DB·API 실연동은 실제 사용자 테스트 환경에서 검증해야 한다. 이 개편은 인증된 통합 Profile/Session 포트 자체를 구현하지 않는다.

---

## 1. 설치 및 실행

위 기준 main의 저장소 루트에 ZIP을 풀어 넣는다. `backend/agent_test`가 이미 설치되어 있어야 한다. 기존 로컬 변경 파일은 먼저 백업하거나 diff로 비교한다. 기존 평가 프로그램 전체 ZIP을 다시 덮어쓸 필요는 없다.

PowerShell (저장소 루트에서):

```powershell
cd backend
uv run python -m agent_test.run
```

`python agent_test/run.py`도 지원한다. 프로젝트 가상환경을 이미 활성화했다면 `python -m agent_test.run`으로 실행할 수 있다.

메뉴:

```text
========== Agent Evaluation ==========
1. 슈퍼바이저
2. 프로필 에이전트 (기억 포함)
3. 금융상품 검색 에이전트
4. 정책 검색 에이전트
5. 펀드 에이전트
6. 파이널 어드바이스
7. 전체 상담 E2E
8. 전체 에이전트 평가 (1~7)
9. 골든셋 / 평가기 검증 (API 없음)
0. 종료
```

1~8 선택 후 실행 모드(1=Fixture/Replay, 2=Live), 실행 범위(1=전체, 2=앞 3개, 3=이전 오답만)를 숫자로 선택한다. Live에서는 API 비용 동의, 의미 평가 여부, 진단용 데이터 버전 표기, E2E 테스트 서버 사용 여부를 추가로 확인한다. 정책 DB 지문은 입력값과 관계없이 자동 검증한다. 7의 실제 API E2E는 Live에서만 실행할 수 있다. 평가 종료 후 메뉴로 돌아간다. 모든 평가 대상은 `golden_set/questions.json`과 `golden_set/answers.json`만 사용한다. `--init`은 데이터 생성 없이 두 파일을 검증한다.

### 바로 실행하는 명령어

```powershell
# 평가기 자체 점검 (네트워크/API 없음)
uv run python -m agent_test.run --check

# 모든 오프라인 케이스 (E2E는 실행되지 않음)
uv run python -m agent_test.run --all --mode fixture

# 개별 실제 평가
uv run python -m agent_test.run --agent supervisor --mode live --judge
uv run python -m agent_test.run --agent financial_product_agent --mode live
uv run python -m agent_test.run --agent fund_agent --mode fixture

# 실제 모든 에이전트 평가 (E2E 포함, 전용 테스트 환경에서만)
uv run python -m agent_test.run --all --mode live --judge --allow-e2e

# 선택 케이스 / 목록 / 이전 오답 / 결과 비교
uv run python -m agent_test.run --agent profile_agent --case PRO-MEM-001
uv run python -m agent_test.run --agent supervisor --mode live --list
uv run python -m agent_test.run --agent fund_agent --failed-only
uv run python -m agent_test.run --agent fund_agent --compare
```

`--quick`은 앞 3개, `--include-multi`는 기본적으로 제외된 E2E 다중 시나리오를 포함한다. Q6 단독 선택 시 Q5를 선행 실행한다. `--failed-only`는 동일 모드 최신 결과에서 실패한 케이스(검수 대기의 관찰된 실패 검사 포함)를 선택한다. 결과 파일은 이전 실행을 덮어쓰지 않는다. CLI 종료코드 0은 선택 케이스가 전부 실제로 통과했을 때만 반환한다(검수 대기/미실행 포함 시 1). `--check`는 평가기 자체 테스트와 데이터 구조 점검 결과이다. 기존 소스 파일이 없는 경우 `source_missing`을 표시한다.

## 2. 모드 및 실행 준비

| 모드 | 실제 실행 | 해석 |
|---|---|---|
| Fixture | 실제 에이전트의 로컬 처리 경로 + 가상 데이터/고정 selector | 조건 처리, 정렬, 계약 검증. 실검색·LLM 성능 아님 |
| Replay | 기존 Fund의 기록된 도구 호출 및 Final Advice의 고정 모델 | 실제 계산기·출력 계약 재현. 실제 모델 선택/답변 품질 아님 |
| Live | 기존 LLM 및 Neo4j 검색 경로, Profile은 안전한 로컬 계약 평가 | 실제 성능 관찰, 완전한 골든셋과 동일 데이터 기준이 필요 |
| E2E | 기존 Q1~Q9 상담 API runner | 실제 상담. 기존 API로 관찰할 수 없는 항목은 검수 대기 |

Fixture 모드에서는 Python audit hook으로 네트워크 접속을 차단한다. Supervisor가 실제 LLM을 필요로 하면 `not_run`으로 분류한다. 기존 모듈이 없거나 실행에 실패하면 `execution_error`로 남긴다. Replay/Fixture 결과와 Live 결과를 합산하지 않는다.

Live는 기존 `backend/.env` 설정을 사용한다. 환경변수 값이나 인증키를 출력하지 않는다. 기존 에이전트가 사용하는 OPENAI_API_KEY, OPENAI_MODEL 및 각 에이전트별 설정, NEO4J_URI, NEO4J_USERNAME/NEO4J_USER, NEO4J_PASSWORD 등을 준비한다. 별도 의미 평가에는 `EVAL_JUDGE_MODEL` 또는 `--judge-model`을 지정할 수 있다. 미설정 또는 채점 실패 시 의미 점수를 임의로 부여하지 않는다.

E2E는 `E2E_SEED_PASSWORD` 및 기존 synthetic seed 계정, 전용 로컬 테스트 서버를 준비해야 한다. 기본 주소 `http://127.0.0.1:8000`. `--allow-e2e`를 명시해야 하고, 비합성 계정은 거부한다. 현재 기존 runner가 지원하는 합성 계정만 사용한다. 상담 기록 생성 등 DB 변경이 발생할 수 있으므로 운영 DB에 연결된 서버에서는 실행하지 않는다.

## 3. 초기 골든셋과 추가 범위

v1 초기 패키지에는 27개 케이스가 들어 있었다. v2의 추가 범위는 상단을 참조한다. 이 수는 통과 건수나 공식 평가 결과가 아니다. 아래 표의 `기존 재사용`은 과거 가져오기 이력이다. 현재는 기존·신규 사례를 각 대상의 질문/정답 두 파일로 통합 관리한다.

| 대상 | 기본 제공 | 기존 재사용 | 주요 범위 |
|---|---:|---|---|
| Supervisor | 3 | 단일 시나리오 기존 케이스 | 기억 조회/활용, 필요 정보 및 계획 |
| Profile | 11 | 직접 호출 | 추출/수정 제안/조회/누락/기억/중복/사용자 격리, 미구현 목표 계약 |
| 금융상품 | 4 | 기존 E2E의 상품 참고 예시 | 적금·예금·대출·검색 결과 없음, 조건/금리 순위 |
| 정책 | 4 | 기존 E2E 정책 참고 예시 1개 기본 제공 | 조건·비교 가능한 지원금·미확인·결과 없음 |
| Fund | 1 | 기존 전체 Fund 골든셋 (중복 F-02 제외) | 도구 선택/실제 계산/근거 계약 |
| Final Advice | 3 | 기존 가상 State fixture | 최적 추천, 계산 설명, 검색 결과 없음 |
| E2E | 1 | Q1~Q9 v1 CSV는 사용 종료; v2는 독립 API 실행·사람 검수 | 실제 상담 및 신규 기억 연계 목표 |

기존 데이터 파일 위치:
- `agent/supervisor/testing/eval_cases.json`
- `agent/node_agents/fund_agent/testing/eval_cases.json`
- 저장소 루트 `data/evaluation/e2e_golden_cases_v2.csv` (신규 Q1~Q9 API E2E). 기존 v1 CSV와 결과는 `data/evaluation/archive/e2e_v1/`에 보존하며 신규 평가에 사용하지 않는다.

`golden_set/questions.json`은 입력, `answers.json`은 기대값이다. 모든 기존/신규/카탈로그 사례는 이 두 파일에 통합한다. 별도 `imported_*`/`catalog_*` 파일은 만들지 않는다. 원본 테스트와 CSV는 참고 자료로 유지하되 자동으로 가져오지 않는다. 이전 가져오기 manifest는 마이그레이션 백업에 보존한다. 새 사례는 `case_id`를 기준으로 질문과 정답을 함께 추가한다. 골든셋은 `case_id`가 일치해야 한다. 새 케이스는 질문과 정답을 함께 추가한다. `draft`, `review_required`, `approved`, `frozen`, `deprecated` 상태를 지원한다. 승인 전 결과는 참고 자료이며 공식 KPI에 포함하지 않는다. 초기 승인 표시는 제공된 규칙 기반 예제/기존 기준의 채점 허용을 의미하며 팀의 공식 검수 완료를 의미하지 않는다.

### 검수 엑셀 골든셋 (상품·정책·계산, 115문항)

공식 평가용 골든셋은 검수 엑셀에서 `backend/scripts/import_golden_excel.py`로만 만든다. JSON을 직접 고치지 않는다. 엑셀을 고친 뒤 다시 생성한다.

| 엑셀 시트 | 평가 대상 | 문항 |
|---|---|---|
| 상품 | `financial_product_agent` | P-001~050 |
| 정책 | `policy_agent` | Y-001~035 |
| 계산 | `fund_agent` | C-001~030 |

```bash
cd backend
# 미리보기: 결과와 지금 골든셋 대비 바뀐 문항(changes.json)을 out 폴더에 쓴다
uv run python scripts/import_golden_excel.py <엑셀 경로> --out <미리보기 폴더>
# 확인만: 엑셀과 골든셋이 다르면 종료 코드 1
uv run python scripts/import_golden_excel.py <엑셀 경로> --out <미리보기 폴더> --check
# 반영: 세 대상을 모두 만들고 검사한 뒤에만 쓴다
uv run python scripts/import_golden_excel.py <엑셀 경로> --out <미리보기 폴더> --apply
```

- Neo4j 연결이 필요하다. 상품·정책 `data_version`은 Live 평가와 같은 함수로 계산한 DB 지문이라, DB를 다시 적재하면 재생성해야 공식 채점이 된다.
- 이 스크립트가 만든 사례(`meta.import_source`)만 교체한다. 가상 데이터 사례와 기존 사례(`deprecated`)는 그대로 둔다.
- 엑셀 `결과`가 `삭제`인 행은 만들지 않는다. 반영 전 `changes.json`에서 의도한 문항만 바뀌었는지 확인한다.

## 4. 실제 검색 골든셋 만들기

가상 상품의 점수나 기존 Q1~Q9 참고 후보는 전체 Neo4j 상품·정책에 대한 최적성의 증거가 아니다. 실제 정답은 독립적인 전체 후보 조회와 검수를 거쳐 확정한다.

```powershell
uv run python -m agent_test.run --export-catalog product --out agent_test/catalog_products.json
uv run python -m agent_test.run --export-catalog policy --out agent_test/catalog_policies.json
```

위 명령은 운영 검색기의 반환을 사용하지 않고 Neo4j 원본 노드/옵션을 읽기 전용으로 조회한다. 스냅샷 행의 해시와 기준일을 출력한다. 정책 해시는 Neo4j 정책 노드·혜택·지역과 로컬 `data/processed/youth_policy.json`의 내용을 함께 반영한다. 상품 해시는 Neo4j 상품·공시·금리 옵션과 로컬 `data/processed`의 상품·금리 파일 6개를 함께 반영한다. Live 실행 때 같은 방식으로 다시 계산하며, 골든셋 `data_version`과 다르면 공식 채점을 보류한다. 원본 전체 조회 이후 가입조건, 모집 상태, 원본 금리, 정책 종류 등을 독립적으로 검수하고 `examples/catalog_judgment_example.json` 구조에 맞게 판단 데이터를 작성한다. `ranking_value`는 동일한 비교조건에서 독립 산출한 값이며, 금리가 높거나 낮은 순은 `ranking_direction`으로 지정한다. 서로 다른 혜택이나 비교할 수 없는 후보에는 순위를 강제하지 않는다. 알 수 없는 자격은 `needs_check`, 명시적 불충족은 `ineligible`로 표시한다.

```powershell
uv run python -m agent_test.run --build-gold agent_test/examples/catalog_judgment_example.json
```

위 예시는 가상 데이터이므로 실제 Live 정답으로 승인하면 안 된다. 실제 검수한 파일을 전달할 경우 해당 검색 에이전트의 `golden_set/questions.json`/`answers.json`에 초안이 추가된다. 동일 ID를 덮어쓰지 않는다. `relevance_set_complete`는 전체 관련 후보 판정을 마친 경우에만 true로 지정한다. 검수 완료 후에만 `gold_status`를 approved/frozen으로 수정한다. 정책 Live 평가는 실행 시작 시 실제 Neo4j와 로컬 정책 JSON의 지문을 다시 계산하여 골든셋 `data_version`과 비교한다. 지문이 다르거나 읽을 수 없으면 검수 대기로 남는다. `--data-version`은 진단용 표기이며 정책 지문 검증을 우회하지 않는다. 실제 요청의 as_of가 골든셋 기준일과 다르면 공식 순위 집계에서 제외한다. 전체 관련 후보 검수가 끝나지 않은 정책 문항은 지문이 일치해도 참고 후보 진단에 머문다.

정책 Y-001~Y-035 중 전체 후보 판정이 끝난 9건은 기존 공식 지표로 채점한다. 나머지 26건은 `judgment_scope: judged_subset`으로 표시하고 검수된 ID의 확정·조건부·제외 판정만 별도로 채점한다. 미검수 후보는 중립이며, 부분 검수 점수는 전체 후보 Precision·Recall이나 완결 검수 평균에 합산하지 않는다.

정답 예시만 있는 경우 Hit@3 참고값을 기록하고 미확인 대체 상품을 무조건 오답 처리하지 않는다. 실제 전체 후보 집합이 확정된 경우 Recall@3, Precision@3, Optimal Hit@1, nDCG@3 등을 계산한다. Precision@3 분모는 3 슬롯이다. 후보가 3개 미만인 경우 충족 가능한 후보 수를 별도 검사한다.

## 5. 결과 경로

```text
backend/agent_test/reports/
  supervisor_live_{run_id}/
    summary.md          # 읽기용 종합 요약 / KPI / 확인 필요 사례 / 상세 링크
    summary.json        # 프로그램용 종합 요약
    supervisor/
      summary.csv
      metrics.json
      results.json
      metadata.json
      trace.md          # trace 활성화 시
      trace.jsonl       # trace 활성화 시
  final_advice_agent_fixture_{run_id}/
    summary.md
    summary.json
    final_advice_agent/...
  all_live_{run_id}/
    summary.md
    summary.json
    supervisor/...
    profile_agent/...
    financial_product_agent/...
    policy_agent/...
    fund_agent/...
    final_advice_agent/...
    e2e/native/...     # 기존 API E2E 원본 출력 (실행한 경우)
```

새 실행 결과는 모두 `reports/{실행대상}_{mode}_{run_id}/{agent}/`에 저장한다. 전체 실행은 `all`, 일부 복수 에이전트 실행은 `multi`로 표시한다. `run_id`는 UTC 시각과 충돌 방지 ID를 포함한다. 이전 결과를 덮어쓰지 않는다. `summary.md`는 로그를 끈 경우에도 생성하며, 공식 KPI와 진단용 관측 KPI를 구분하고 측정되지 않은 시간/호출/토큰을 0으로 표시하지 않는다.

`wrong_answers.json`, `review_required.json`, `execution_errors.json`, `not_run.json`은 신규 실행에서 중복 생성하지 않는다. 실패/검수/오류/미실행 사례를 `summary.md`에서 확인하고 `results.json`의 `status`, `checks`, `failed_checks`, `error_type`으로 상세 내용을 조회한다. 실패의 미확인 원인 표시도 `results.json`에 보존한다. 원본 E2E 파일은 보존한다.

기존 `{agent}/results/{run_id}/`와 `reports/{run_id}/`의 파일은 자동 삭제하지 않는다. `--compare` 및 `--failed-only`는 이전/새 경로를 모두 읽으며 동일 ID는 새 경로를 우선한다. 배포 패치의 `--migrate-history`로 완료된 과거 실행을 선택적으로 이동할 수 있다. 기존 기록은 파일 수를 줄이기 위해 삭제하지 않으며, 과거 `trace_index.md`는 계속 열 수 있다.

개별 결과 폴더에는 다음 파일을 생성한다.

| 파일 | 내용 |
|---|---|
| results.json | 케이스별 입력, 기대값, 실제값, 검사, 관찰된 요청/호출 정보 |
| metrics.json | KPI, 점수, 실행 및 채점 커버리지, 시간, 토큰(수집 가능한 경우) |
| metadata.json | 실행 모드, 커밋, 골든셋 해시, 지표 설정 및 모델 정보 |
| summary.csv | 엑셀로 열 수 있는 케이스별 요약 |

중간 결과를 케이스별로 저장하며 실행 ID는 충돌하지 않도록 만든다. `reports`의 종합 요약은 서로 다른 에이전트의 점수를 평균하지 않는다. 결과 파일에는 합성 입력 및 모델 출력이 포함될 수 있으므로 운영 사용자 정보나 API 키를 골든셋에 입력하지 않는다. 결과 폴더는 기존 루트 `.gitignore` 규칙을 사용한다. 이 로그 패치는 `.gitignore`를 변경하지 않는다. 가중치와 통과 기준(초기 제안 80점)은 각 에이전트 `metrics.json`에서 조정한다. 공식 평가 전에 고정한다. 미적용 지표와 미측정 토큰은 null, 필요한데 판단하지 못한 경우 검수 대기다.

### Graph E2E: 핵심 기능 평가

`e2e/golden_set/`의 `graph_e2e` 사례는 실제 LangGraph 전체를 실행한다. 사례마다 `capability`(핵심 기능) 이름이 하나씩 있다. HTTP API와 API 입력 가드레일은 이 평가의 범위가 아니다. 사람이 채점하는 Q1~Q9(`data/evaluation/e2e_golden_cases_v2.csv`)와도 별개다.

```bash
uv run python -m agent_test.run --agent e2e --mode live --allow-e2e --repeat 3
uv run python -m agent_test.run --agent e2e --mode live --allow-e2e --repeat 3 --case GRAPH-E2E-09
```

`--repeat N`(1~10)은 사례마다 N번 실행한다. 호출 비용과 시간도 약 N배가 된다.

결과는 다음 순서로 읽는다.

1. `summary.md`의 **핵심 기능별 결과**: 기능별 점수, 처음 막힌 단계, 반복 통과 횟수
2. `e2e/flow.md`: 요청 이해 → 정보 확보 → 계획 → 업무 Agent 실행 → 결과 검수 → 답변 작성 → 최종 전달 단계별 상태와 실제 값, 오류 코드
3. `e2e/internal/{사례}_run{회차}_turn{대화}.md`, `.jsonl`: 노드·포트·검색 단계의 전체 입출력. 운영 코드의 개발용 추적(`agent/dev_evaluation/local_trace.py`)을 평가 중에만 켠 것이며 외부로 전송하지 않는다. `--trace off`이면 만들지 않는다.

| 점수 영역 | 가중치 | 확인하는 것 |
|---|---:|---|
| 이해 | 30 | 상담 유형 선택, 질문에서 확보한 값, 필요한 추가 질문, 계약 등록 제안 |
| 실행 | 30 | 필요한 Agent 실행, Agent가 받은 값, 작업 의존성, 채택된 사실·후보·계산값 |
| 답변 | 40 | 최종 상태, 사용자에게 전달된 사실·후보·계산값, 답변 속 금액과 필수 내용 |

- 해당 사례에 없는 영역은 점수에서 제외한다.
- 내부 계약 검사(가드레일 통과, 예산 집계, 중복 질문 등)는 점수를 주지 않는다. 위반하면 점수와 관계없이 실패다.
- 반복 결과가 섞이면 `불안정`이며 공식 결과는 실패다. 사례 점수와 상세 검사는 처음 실패한 회차의 값이다.
- 복구되지 않은 모델 API 장애(인증, 요청 한도, 5xx, 연결 끊김)로 실패한 회차는 `외부 장애`로 따로 세고 품질 실패에 넣지 않는다. 응답 시간 초과와 잘못된 요청(HTTP 400)은 품질 실패다.
- 답변 문장의 자연스러움과 추천 순위의 타당성은 채점하지 않는다.
- 후속 답변에 확정한 기간이 있으면 지정한 문항에서 본문에 기간이 표시되는지, 미정이라며 다시 선택하게 하는지 확인한다. 전략 비교를 요구한 문항은 지표 이름, 전략별 수치와 차액 방향을 검사한다. 이 검사는 명시한 문구와 구조만 다루며 문장 전체의 의미나 추천 순위를 보증하지 않는다.
- 반복 실행에서는 각 회차별 호출 수와 토큰 측정 범위를 results.json의 stability.attempts에 기록한다. 전체 평균과 P95는 실행 회차 기준이며 호출 수와 토큰은 회차 합계다. 일부 호출에서 사용량을 받지 못하면 total_tokens는 null이며 observed_tokens는 수집한 부분만 나타낸다.
- 평가 계약 `agent_eval.graph_e2e.v4`은 이전 버전과 점수를 비교할 수 없다. `--compare`는 반복 횟수와 상품·정책 데이터 지문까지 같아야 비교한다.
- `gold_status: review_required`인 사례는 표에 `정답 검수 전`으로 나오며 공식 점수에서 제외한다. 사람이 정답을 확인한 뒤 `approved`로 바꾼다.

## 6. 기존 에이전트 폴더를 바꿔야 하는가?

평가 프로그램 설치/기존 계약 호출 자체에는 기존 폴더 변경이 필요 없다. 그러나 기준 main에서 다음 기능은 구현 또는 추가 관찰 계약이 필요하다.

- Profile의 메모리 흡수: 현재 `agent/memory`가 별도 서비스이다. 현재 기억 평가의 성공은 별도 MemoryService 및 Supervisor 정규화 경로에 대한 성공이지 통합 Profile의 성공이 아니다. 통합 목표 케이스는 `not_supported` 또는 검수 대기로 남긴다. 통합 인터페이스 확정 후 `profile_agent/evaluator.py`에 실제 호출/채점을 연결한다.
- 필수/부가 정보: Supervisor의 템플릿 intake/조회 범위는 실제 Profile 요청 분류와 다르다. 명시적인 required/optional 필드가 출력되는 계약이 없다면 규칙 점수로 추정하지 않고 의미 검수로 보낸다.
- DB 승인/영구 저장: 현재 Profile Agent는 변경 제안을 만들며 실제 저장은 별도 승인 서비스가 처리한다. 평가기 자체는 운영 DB를 쓰지 않는다. 격리 DB의 승인 전후 검증을 연결해야 한다.
- E2E: 현재 기존 runner는 공개 상담 결과를 수집한다. 다른 세션의 기억 조회, 실제 사용자 격리 및 프로필 저장 전후 검증을 위한 인증된 테스트 전용 trace/DB 어댑터가 추가되어야 한다. 기존 Q1~Q9의 결과는 실행/관찰/의미 검수이며 이 한계 때문에 공식 E2E 통과율은 확정하지 않는다.

최신 main의 운영 그래프는 Evidence/Reflection을 제거하고 acceptance 검수 계약을 사용한다. Final Advice 평가는 현재 저장소의 fixture를 직접 호출하므로 이 계약을 따르며, 과거 Evidence/Reflection 검수 상태만 포함하는 사용자 작성 State는 자동으로 acceptance 통과 처리하지 않는다. 기존 운영 그래프와 단위 테스트를 변경하거나 재배치하지 않는다.

## 7. 검증 범위

제작 환경에서 Python 문법 컴파일, 골든셋 구조, 순위 지표, 가중치, 오답/검수/실행 오류 분리, 스냅샷 불일치, 기존 골든셋 보존, 오프라인 네트워크 차단, 공통 실행기의 모의 어댑터 및 메뉴/JSON 생성 검증을 진행했다. 제작 환경에는 저장소 전체 checkout과 실제 OpenAI/Neo4j/테스트 API 설정이 없어 운영 모듈과의 실연동 및 실제 성능 수치는 미검증 상태이다. 사용자 환경에서 9번 검증 후 2번 Profile 또는 5번 Fund Fixture로 먼저 실행하는 것을 권장한다. 실행 오류가 나면 해당 실행의 summary.md 및 results.json에서 오류 상태를 확인한다.

## 8. 실행 추적 로그 (Trace v1)

기존 평가와 골든셋은 변경하지 않고 평가 어댑터의 실제 호출 경계에서 로그를 남긴다. 별도 LLM 호출, 로그 서버, 패키지 및 운영 코드 변경은 없다. 기존 `results.json`, `metrics.json` 등은 그대로 생성된다.

### 로그 확인 위치

| 파일 | 확인 내용 |
|---|---|
| `reports/{실행폴더}/{agent}/trace.md` | 케이스별 입력·처리·반환·실패 이유의 읽기 쉬운 Markdown 미리보기 |
| `reports/{실행폴더}/{agent}/trace.jsonl` | 한 줄에 하나의 구조화 이벤트. AI 분석 및 프로그램 파싱용 |
| `reports/{실행폴더}/summary.md` | 종합 요약, KPI, 확인 필요 사례 및 상세 결과 링크 |
| `reports/{실행폴더}/{agent}/metadata.json` | `trace.status`, 이벤트 수, 기록 수준, 기록 실패 유형 |

터미널에서는 케이스 시작, 주요 호출 시작/반환, 노드 이동, 실행 시간, 점수를 표시한다. 긴 State나 개인정보를 터미널에 반복 출력하지 않는다. 실행이 오래 걸릴 때 마지막으로 시작된 호출을 확인할 수 있다. 파일은 각 이벤트마다 추가 기록하며, Ctrl+C로 중단한 경우 기존 결과와 기록된 이벤트를 유지한다. 실제 실패 원인이 밝혀지지 않은 경우 추정하지 않는다.

### 실행 방법

```powershell
cd backend
# 기존 숫자 메뉴 사용 (기본 상세 추적)
uv run python -m agent_test.run

# 특정 에이전트 상세 추적
uv run python -m agent_test.run --agent financial_product_agent --mode fixture --quick

# 내용 없이 호출 이벤트, 상태, 시간만 기록
uv run python -m agent_test.run --agent fund_agent --mode fixture --trace-level summary

# 추적 부하 없이 기존 평가 실행 (기존 결과 JSON은 계속 생성)
uv run python -m agent_test.run --agent fund_agent --mode fixture --trace-level off
```

`--trace-level detail|summary|off`는 메뉴 실행에도 적용된다. 기본은 `detail`이다. 추적은 평가 점수와 분리되며 실패 시 콘솔 경고와 메타데이터를 남기고 기존 평가를 계속한다. 소요시간은 추적 기록에 따른 부하를 일부 포함할 수 있으므로 성능 비교에는 동일 추적 수준을 사용하거나 `off`를 권장한다.

### 실제 관측 범위

| 에이전트 | 추적하는 데이터 | 한계 |
|---|---|---|
| Supervisor | 실제 입력 State, 기존 노드 trace_sink 출력/route, 구조화 계획 응답, Profile/Memory 포트 요청·반환 | 합성 조회 포트 기반 평가; 비공개 추론이나 전체 프롬프트는 기록하지 않음 |
| Profile | 실제 추출·변경 제안·조회 요청/반환, 정규화, 별도 MemoryService 저장·조회 | 실제 PostgreSQL 영구 저장과 통합 Profile 메모리 계약은 기존 미지원 범위 유지 |
| Product / Policy | 실제 검색 요청, 검색 계획 모델 응답(사용 시), 검색 반환/후보 ID, selector 입력/판단, 최종 후보 순위·금리 옵션·조건·경고 | Neo4j 내부 쿼리 실행계획/벡터 전체 풀은 별도 관측 없이는 알 수 없음 |
| Fund | 기존 평가기 호출, 실제 요청, 선택 도구·인자, 계산별 결과·근거, 최종 반환 | 기존 평가기 반환 후 도구 이력을 기록; 개별 계산의 실제 시각/소요시간은 미측정 |
| Final Advice | 전달 State, 기존 draft_sink 구조화 초안, 최종 반환·진단(근거 채택·누락·비교) | draft_sink는 기존 코드에서 검증 통과 후 호출; 실패한 초안이나 모델 내부 추론은 관측하지 못함 |
| Graph E2E | 단계별 흐름, 노드·포트·검색 단계의 입출력, 반복 결과 | HTTP API 경계는 관측하지 않음 |
| E2E | 기존 API runner 시작·종료, 반환된 턴 순서·HTTP 상태·공개 응답·작업 현황 | 서버 내부 각 노드 입력·출력 및 실제 HTTP 요청 body는 기존 runner 미노출; 반환 후 수집한 기록 |
| 공통 평가 | 평가 결과/실패 검사/정답 대비 실제값, 별도 의미 채점 상태 | 평가 로그이며 운영 에이전트 동작과 분리 |

### JSONL 해석

모든 줄은 `schema_version=agent_test.trace.v1`, `run_id`, `agent`, `mode`, `case_id`, `seq`, `timestamp`, `elapsed_ms`, `event`, `phase`, `source`, `span_id`, `duration_ms`, `message`, `data`, `payload_status`, `redacted`, `truncated`를 갖는다. `seq`는 에이전트 실행 폴더 내 기록 순서이며 `span_id`가 같은 `input`/`return` 또는 `error`가 한 호출이다. `timestamp`는 기록 시각(KST), `elapsed_ms`는 실행 추적 시작 이후 경과, `duration_ms`는 호출 경계에서 실제 측정한 소요시간이다. `case_id=null`은 전체 에이전트/일괄 실행 이벤트다. 병렬 조회는 시작·종료 순서가 서로 다를 수 있다.

- `source=observed`: 호출 경계나 기존 콜백에서 직접 관찰.
- `source=returned_record`: 실행기가 반환한 실제 기록을 사후 저장. 개별 원래 실행 시각은 추정하지 않는다.
- `source=evaluation`: 케이스 정의 및 채점 단계의 정보. 실제 에이전트 입력과 혼동하지 않는다.
- `phase=return`은 함수가 반환됐다는 뜻이며 에이전트 성공이나 평가 통과와 동일하지 않다. 반환 `data.status`, `case.end`의 평가 상태를 각각 확인한다.
- `payload_status=bounded`, `truncated=true` 등은 길이 제한을 표시한다. 상세 trace는 이벤트당 JSON 데이터 24,000자, 문자열 3,000자, 목록/객체 50개, 중첩 깊이 9로 제한한다. Markdown은 이벤트별 최대 2,400자 미리보기다. 생략 표시는 실제 필드 누락이 아니라 기록 제한일 수 있다.
- `summary`는 이벤트의 payload를 생략한다. `off`는 새 추적 파일을 생성하지 않는다. 기존 전체 결과 파일의 내용은 바꾸지 않는다.

보안: 새 추적에서 API 키, 인증 토큰, 비밀번호, 인증 헤더, 임베딩 등 대표 민감 필드를 마스킹한다. 예외는 기본적으로 유형만 남긴다. 자동 마스킹은 완전한 개인정보 익명화를 보장하지 않으며 기존 결과 JSON에는 전체 입력/출력이 남을 수 있으므로 합성 사용자만 사용하고 외부 공유 전 검사한다. 기존 `.gitignore`의 `results/`, `reports/` 제외 규칙이 새 로그에도 적용된다.

검증: 기존 평가기 14개 단위 테스트 및 신규 trace 테스트에서 이벤트 연결·병렬 기록·예외·중단·마스킹·기록 수준·기록 실패 시 평가 지속·기존 점수 보존을 확인했다. 실제 운영 API/Neo4j와 Windows에서의 전체 실연동은 사용자 환경에서 별도 확인한다. 전체 추적 로그의 성공은 에이전트의 정답률을 의미하지 않는다.

## V7 template/call-only evaluation (Supervisor) and independent Final Advice quality

Reference main: `2da26db8f72fde18ced24f189ace8ee68e9c9b0e`.

- Supervisor runs the strict production entry with synthetic Profile/Memory ports. Scores only the Decision stage selections (including scenario and branch template identity), observed Decision API attempts, Planner count, and the actual bound template identities. Direct deterministic templates use the runtime gate; semantic templates use `template_recipe_bound` plus the locked template gate. A proposal without a load record is not a successful load. No task IDs, DAG, downstream agent selection, command/instruction content, Fund wire, or Profile request quality is graded. The live runner does not invoke an LLM Judge for Supervisor. Raw trace remains for troubleshooting only. Runtime errors are still recorded as errors, not passed cases. Budget counts and actual API attempts are separate. Zero-call paths are N/A for Decision accuracy, not 100% Decision accuracy.
- Supervisor weights: Decision 40, template load 40, call efficiency 20. Applicable checks are critical; historical plan/requirements scores are intentionally not comparable. Historical v3 helpers remain only for compatibility with existing offline unit tests, not in the `run` grading path.
- Final Advice retains independent synthetic accepted-state fixtures, candidate/evidence integrity, individual/scenario synthesis, numeric comparison basis and metric-only leaders, and single-model invocation. It does not run Supervisor, retrieval, or Fund. Live Judge is used for natural-language quality when requested. Fixture/replay is not a natural-language quality assessment.
- The installed compact golden pairs contain 2 cases per agent. Supervisor: direct savings principal (0 Decision), housing scenario with branch option (2 Decision, 0 Planner). Final Advice: single asset projection and scoped housing comparison. The Supervisor sample oracle has no downstream agent, plan, instruction or Profile requirements. Gold status remains `review_required`; diagnostic results are separate from official approved/frozen KPIs. Existing CSV files and CI are not changed. Older golden JSON is backed up and can be restored; the new evaluator intentionally ignores the old connection/instruction oracle fields. Sample cases are not 54-template coverage or a full performance evaluation.

From `backend`:

```powershell
uv run --no-sync python -m pytest agent_test/tests agent_test/final_advice_agent -q
uv run --no-sync python -m agent_test.run --agent supervisor --mode live
uv run --no-sync python -m agent_test.run --agent final_advice_agent --mode fixture
uv run --no-sync python -m agent_test.run --agent final_advice_agent --mode live --judge
```

Live calls use the configured model API. No Judge is necessary for Supervisor. Fixture Supervisor can only measure direct deterministic paths (semantic paths require live Decision). Previous reports are not overwritten.
