# 에이전트 개선 작업 가이드 — financial_product_agent · policy_agent · fund_agent

| 구분 | 내용 |
|---|---|
| 대상 | `financial_product_agent`(금융상품 검색), `policy_agent`(청년정책 검색), `fund_agent`(금융 계산) |
| 목적 | 골든셋 평가를 기준으로 에이전트를 개선할 때 같은 방식으로 작업·기록·공유하기 위한 가이드 |
| 근거 | 검색 에이전트 1차 개선(PR #128) 작업 방식 — `financial_product_agent` 통과 16.0 → 27, `policy_agent` 9.0 → 16 |
| 작성일 | 2026년 12월 18일 |

---

# 1. 대상 에이전트 한눈에 보기

| 항목 | `financial_product_agent` | `policy_agent` | `fund_agent` |
|---|---|---|---|
| 코드 위치 | `backend/agent/node_agents/search/` (공용) | `backend/agent/node_agents/search/` (공용) | `backend/agent/node_agents/fund_agent/` |
| 평가 이름 (`--agent`) | `financial_product_agent` | `policy_agent` | `fund_agent` |
| 골든셋 | 50문항 (`P-`) | 35문항 (`Y-`) | 30문항 (`C-`) |
| 베이스라인 평균 통과 (3회) | 16.0 (32%) | 9.0 (26%) | 15.3 (51%) |
| 1차 개선 후 (1회) | 27 | 16 | – |
| 필수 검사 (`must_pass`) | `expected_status`, `excluded_candidates`, `optimal_hit@1`, `empty_result`, `top_k_coverage`, `unique_candidate_ids` | `financial_product_agent`와 같음 | `expected_status`, `required_tools`, `allowed_tools`, `missing_fields` |
| 점수 가중치 | 조건 40 / 순위 40 / 사실 20 | `financial_product_agent`와 같음 | 계산 50 / 도구 30 / 출력 20 |
| 통과 기준 | 필수 검사 모두 통과 + 80점 이상 | 같음 | 같음 |

- **`financial_product_agent`와 `policy_agent`는 같은 검색 코드를 씁니다.** 한쪽을 고치면 다른 쪽에도 영향이 갈 수 있으니, 공용 코드를 고쳤다면 두 에이전트를 모두 평가합니다.
- 기준 문서: `backend/agent_test/baselines/20261217.md` (베이스라인 결과, 실패 원인, 평가기 한계)
- 상세 설계: `docs/agents/Fund_Agent.md` (`fund_agent`), 각 에이전트 폴더의 `README.md`

---

# 2. 처리 단계와 실패 위치

실패 원인은 **어느 단계에서 막혔는지**로 분류합니다. 같은 "결과 없음"이라도 단계마다 고칠 곳이 다릅니다.

## 2.1 검색 에이전트 (`financial_product_agent`, `policy_agent`)

```text
Supervisor 검색 지시
 → ① planner     LLM이 검색 계획(search_spec) 작성. 실패하면 규칙 기반 계획으로 대체   planner.py
 → ② 검색        Neo4j 조건 검색 / 키워드 / 의미(벡터) / hybrid                        neo4j_searcher.py, retrieval.py
 → ③ 필터·정렬   필수 조건 검사 후 상위 10개를 검토 대상으로                            validation.py
 → ④ selector    LLM이 후보 선택 + 조건별 판단(matched / unknown / not_matched)         selector.py
 → ⑤ 코드 검증   selector 판단을 코드로 재확인, 자격 상태 확정                          validation.py, engine.py
 → ⑥ 자기 복구   결과가 부족하면 1회 재계획                                             engine.py
```

| 증상 | 의심할 단계 |
|---|---|
| 실행 실패 (`INVALID_SEARCH_INPUT`, `SEARCH_CONTEXT_TOO_LARGE` 등) | 계약 검증, ⑤ |
| 기본 계획으로 대체됨 (`plan_source=agent_rules`) | ① planner (`plan_errors`에 사유 코드) |
| 검색 0건 / 정답이 검토 대상에 없음 | ② 검색, ③ 필터 |
| 검토 대상 10개 → 선택 0개 | ④ selector, ⑤ 코드 검증 |
| 정답은 있으나 1위가 아님 | ③ 정렬, ④ 선택 순서 |
| 금지 대상 포함 / 판정 오류 | ④ 판단, ⑤ 코드 검증 |

## 2.2 `fund_agent`

```text
상담 입력
 → ① 입력 정리       질문·상위 결과에서 계산 입력 추출                    inputs/
 → ② 도구 선택·입력   LLM이 계산 도구와 인자를 정함                        runtime/agent.py, runtime/tool_manager.py
 → ③ 계산            결정적 산술(LLM 미사용)                              runtime/arithmetic.py, tools/
 → ④ 결과 구성        출력 형식·인용 구성                                   runtime/result_view.py
```

- 베이스라인에서 **계산이 끝난 문항은 값이 모두 정답과 같았습니다(오차 0원).** 실패는 전부 ② 도구 선택·입력 단계에서 생겼습니다.

| 원인 (베이스라인) | 항상 실패 | 흔들림 |
|---|---|---|
| 금액 인용 형식 (`"월 30만 원"`처럼 앞 단어까지 인용) | C-010, 025, 027, 030 | C-005, 020, 026, 028, 029 |
| 다른 도구 사용 (목표 금액 문항에 `solve_savings_goal` 등) | C-021, 022, 024 | C-023 |
| 필수값 누락 (단리·복리 종류 등) | C-002 | C-001, 006, 007, 015 |
| 숫자 직접 입력 / 질문에 없는 값 인용 | – | C-012, 018 / C-017 |
| 세율 누락 | – | C-009 |

---

# 3. 작업 원칙

1. **원인부터 분류하고, 가장 많은 문항이 걸린 원인부터 고칩니다.**
   예: 검색 1차에서는 "검토 대상 10개 → 선택 0개"(`financial_product_agent` 14건)부터 고쳤고, 1건으로 줄었습니다.

2. **LLM이 흔들리는 부분은 프롬프트만으로 해결하지 않습니다.**
   형식 실수처럼 규칙으로 판단할 수 있으면 코드로 바로잡습니다.

   | 문제 | 프롬프트만 고쳤을 때 | 코드로 고친 방식 |
   |---|---|---|
   | planner가 "정기예금"을 이름 키워드로 넣음 | 실행마다 다시 나옴 | 상품 종류 단어는 키워드에서 제거 |
   | "은행만" 조건을 없는 기관 ID로 표현 | 0건 | `institution_group` 필터 추가 |
   | "금리 제일 높은 것"을 1개만 요청으로 해석 | 계약 오류로 실패 | Supervisor 예산을 planner가 줄이지 못하게 함 |

3. **한 원인 = 한 수정 = 한 커밋.** 커밋 메시지에 어떤 문제 때문에 무엇을 바꿨는지 적습니다. 나중에 회귀가 생기면 커밋 단위로 되돌릴 수 있습니다.

4. **수정할 때마다 해당 문항만 live로 다시 돌려 확인합니다.** 전체 평가는 여러 수정을 묶은 뒤 돌립니다.

5. **데이터 기반 규칙은 원천 데이터와 맞는지 테스트로 고정합니다.**
   예: 기관명으로 은행·저축은행을 판별하는 규칙은 원천 `financial_group`과 전부 일치하는지 테스트합니다. 데이터에 새 유형이 들어오면 테스트가 실패해서 알 수 있습니다.

6. **평가기(채점)와 골든셋은 에이전트 작업 중에 바꾸지 않습니다.**
   - 채점이 이상해 보이면 따로 정리해서 공유합니다.
   - 평가기를 고치면 베이스라인을 다시 채점해야 하므로, 에이전트 수정과 섞지 않고 별도 PR로 먼저 반영합니다.

7. **공용 코드를 바꾸면 영향받는 모든 에이전트를 평가합니다.** `financial_product_agent`·`policy_agent` 공용 검색 코드, 검색 계약(`agent/contracts/`)이 해당합니다.

---

# 4. 작업 흐름

```text
① 최신 main에서 브랜치 생성            git checkout main && git pull && git checkout -b fix/<agent>
② 실패 문항의 trace로 원인 확인         reports/<실행폴더>/<agent>/trace.md
③ 코드 수정 + 단위 테스트 추가
④ pytest 전체 + ruff 통과 확인
⑤ 해당 문항만 live 재실행해서 확인
⑥ 커밋 (원인별로 하나씩)
⑦ ②~⑥ 반복
⑧ 여러 수정이 쌓이면 전체 live 평가로 중간 점검
⑨ 베이스라인 대비 회귀 확인 → 결과 폴더 정리 → 보고서 작성
⑩ 최신 main 병합 → pytest 재실행 → push → PR
```

## 4.1 명령어

모두 `backend` 폴더에서 실행합니다.

```bash
# 전체 평가
uv run python -m agent_test.run --agent <agent> --mode live

# 특정 문항만
uv run python -m agent_test.run --agent <agent> --mode live --case P-007 P-015

# 단위 테스트 (LLM 호출 없음, 약 6분)
uv run --no-sync python -m pytest -q

# 평가 도구 테스트
uv run --no-sync python -m pytest -q agent_test/tests

# 린트
uvx --from ruff==0.17.7 ruff check .
```

- 결과는 `backend/agent_test/reports/` 아래에 실행별 폴더로 생깁니다. `--out` 옵션은 무시됩니다.
- 실패한 문항이 있으면 종료 코드 1로 끝납니다. 정상입니다.
- 전체 평가는 에이전트당 약 10~40분 걸립니다.

## 4.2 결과 파일

| 파일 | 내용 | 용도 |
|---|---|---|
| `summary.md` / `summary.csv` | 문항별 통과 여부와 점수 | 전체 결과 확인 |
| `results.json` | 문항별 검사 항목(`checks`)의 기대값과 실제값 | 어떤 필수 검사가 실패했는지 |
| `trace.md` / `trace.jsonl` | 단계별 입력·출력 (계획, 검색 결과, 선택, 경고) | 원인 분석 |
| `metadata.json` | 실행 커밋, `gold_hash`, `metrics_hash`, DB 지문, 모델 | 비교 가능한지 확인 |

## 4.3 원인 분석 요령

- **먼저 `results.json`에서 실패한 필수 검사를 봅니다.** 예를 들어 `optimal_hit@1`만 실패했으면 순위 문제, `top_k_coverage`가 0이면 결과가 비었거나 정답이 빠진 것입니다.
- **다음으로 `trace.md`에서 그 문항의 단계를 따라갑니다.**
  - 검색 에이전트: 계획(`search.plan`) → 검색 결과 ID(`search.retrieve`) → 검토 대상과 선택(`search.select`) → 최종 후보 순으로, 정답 ID가 어디서 사라지는지 찾습니다.
  - `fund_agent`: 도구 선택과 인자, 계산 결과를 봅니다.
- **경고 코드(`warnings`)를 확인합니다.** 예: `REVIEW_POOL_LIMITED_TO_TOP_10`, `SEARCH_ROUTE_KEYWORD`, `PRODUCT_FILTER_OR_SORT_UNVERIFIED`
- **LLM 출력이 trace에 없으면 해당 단계만 따로 돌려 원문을 확인합니다.** 예: planner 검증 함수를 감싸 원문 계획을 기록하는 측정 스크립트. 이런 측정 스크립트는 저장소에 넣지 않고 개인 작업 폴더에서 씁니다.
- **실제 DB에서 그 상품·정책이 어떻게 보이는지 직접 확인합니다.** 예: 정답 상품이 필터에서 빠진 이유를 찾다가 한도 파서가 "1천원 이상"을 한도로 읽는 문제를 발견했습니다.

---

# 5. 결과 비교 기준

## 5.1 비교 전 확인

`metadata.json`의 다음 값이 베이스라인과 같아야 비교할 수 있습니다.

| 항목 | `financial_product_agent` | `policy_agent` | `fund_agent` |
|---|---|---|---|
| `gold_hash` | `375de73d` | `ebee3968` | `583f1b5d` |
| `metrics_hash` | `58c119bb` | `58c119bb` | `40f2f43b` |
| `catalog_fingerprint` | `d233e972` | `7c1b7c3c` | – |

## 5.2 비교 순서

1. **회귀:** 베이스라인에서 3회 모두 통과하던 문항이 실패했는지. 가장 먼저 봅니다.
2. **통과 수:** 베이스라인 평균과 비교합니다.
3. **실패 원인 분포:** 원인별 건수가 어떻게 바뀌었는지 봅니다. 앞 단계를 고치면 뒤 단계 문제가 새로 드러나므로, 통과 수가 같아도 원인 구성이 바뀌는 경우가 있습니다.

| 에이전트 | 베이스라인 3/3 통과 문항 (회귀 확인 대상) |
|---|---|
| `financial_product_agent` | P-019, 022, 025, 030, 033, 034, 035, 036, 038, 040, 047 |
| `policy_agent` | Y-003, 005, 007, 022, 023, 024, 029 |
| `fund_agent` | C-003, 004, 008, 011, 013, 014, 016, 019 |

## 5.3 1회 실행의 한계

- 베이스라인은 **3회 평균**입니다. 같은 코드로도 `financial_product_agent` 통과 수가 12~19까지 움직였습니다.
- 중간 점검이나 1차 결과처럼 1회만 돌렸다면, 보고서와 PR에 **1회 실행 결과**라고 밝힙니다.
- 공식 비교는 에이전트별 3회 실행으로 합니다.

---

# 6. 기록과 공유

## 6.1 평가 결과 폴더

차수별로 묶어 둡니다. `reports/`는 git 제외 대상이라 로컬에만 남습니다.

```text
backend/agent_test/reports/
├── baseline_20261217/          베이스라인 (3회 × 3에이전트)
├── search_fix1_20261217/       검색 1차 (중간 점검 + 최종)
└── <agent>_fix<N>_<날짜>/       이후 차수
```

실행 폴더 이름(`<agent>_live_<시각>_<id>`)은 trace 기록과 연결되므로 바꾸지 않습니다. 어느 폴더가 어느 차수인지는 보고서에 적습니다.

## 6.2 보고서

`docs/test_and_fix/`에 작성합니다. 예시는 `261217_검색에이전트_성능개선보고서(1차).md`를 참고하세요.

| 장 | 내용 |
|---|---|
| 개요 | 개선 배경, 처리 흐름, 개선 방향 |
| 평가 환경 | 해시·DB 지문·모델, 실행 횟수 |
| 전체 결과 | 차수별 통과 수, 베이스라인 대비 새로 통과·회귀, 실패 원인 변화 |
| 차수별 수정 | 수정마다 문제, 수정 내용, 확인 결과, 파일, 커밋 |
| 남은 문제 | 원인별 문항과 다음 계획 |
| 부록 | 커밋 목록, 변경 파일, 테스트, 결과 폴더 위치 |

## 6.3 커밋과 PR

- 커밋은 원인별로 하나씩 만듭니다. 메시지 형식은 `<대상>: <무엇을 바꿨는지>`이고, 본문에 문제와 수정 이유를 적습니다.
- 개인 작업 중인 파일이나 비밀값(`.env` 등)은 커밋에서 뺍니다.
- PR 전에 최신 main을 병합하고 pytest를 다시 돌립니다.
- PR 설명에는 다음을 넣습니다.
  - 결과 요약 표
  - 커밋별 변경 내용
  - 리뷰 시 봐야 할 점: 공용 코드 변경, 계약 변경, 데이터 가정
  - 테스트 결과
  - 남은 작업
