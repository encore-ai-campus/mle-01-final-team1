# Fund Agent 설계안 — v4.3

## 1. 적용 범위

기준 저장소: `encore-ai-campus/mle-01-final-team1`, main `195324b3a852ab5590aaedec3efc268201c0c624` (조회 기준 2026-11-30). 기존 v4.1 기준 커밋 대비 검색 엔진·검색 바인딩·공통 입출력 계약·workflow 파일의 해시는 동일하다.

기존 v3의 19개 결정론적 연산 도구와 `fund.v3` 결과 스키마를 유지한다. 신규 진입점은 `backend/agent/node_agents/fund_agent/fund_agent_main.py`이다. `build_fund_agent().invoke(payload, config)`와 `build_fund_binding()`은 현재의 `financial_product_agent_main.py`, `policy_agent_main.py` 연결 방식과 동일하다. 검색, 프로필 저장, 시나리오 비교, UI 구성은 Fund가 수행하지 않는다.

v4.3은 v4.2의 역할별 내부 구조를 유지하면서 패키지명을 `fund`에서 `fund_agent`로 통일한 버전이다. Supervisor의 작업 식별자 `fund`, AgentBinding 등록 키 `fund`, 결과 스키마 `fund.v3`은 그대로 유지한다. 금융 계산 알고리즘, 결과 스키마, 검색 반환 규격, 호출 횟수 정책은 변경하지 않는다. 압축을 프로젝트 루트에 풀어 `backend/agent/node_agents/fund_agent/`, `backend/tests/test_fund*.py`, `docs/agents/Fund_Agent_설계안.md`를 갱신한다. 기존 두 검색기, Supervisor, workflow, MainState 및 공통 contracts.py는 덮어쓰지 않는다. 추가 라이브러리 설치 없이 기존 백엔드 환경(Pydantic v2, python-dotenv)에서 실행한다.

### 폴더 구조

```text
backend/agent/node_agents/fund_agent/
├── fund_agent_main.py       # 공식 운영 연결점 및 독립 실행
├── fund_test.py             # Supervisor 방식의 평가 진입점
├── agent.py                 # 기존 공개 함수 import 경로 호환
├── __init__.py              # 공개 API
├── __main__.py              # python -m 실행
├── README.md                # 설계안 링크
├── runtime/
│   ├── agent.py             # Tool Calling, 작업 실행, 결과 반환
│   ├── core.py              # Pydantic 타입, Decimal, 도구 선언
│   ├── tool_manager.py      # 입력 해석·검증, 도구 실행 및 근거
│   └── result_view.py       # 대시보드 원천 결과의 참조 규격
├── inputs/
│   ├── adapters.py          # 프로필·후보별 연산 입력
│   └── search_adapter.py    # 검색 지표·계약 facts 검증
├── llm/
│   └── openai_api.py        # 기존 backend/.env 기반 Responses API
├── tools/
│   ├── diagnosis.py        # 기초 재무 진단
│   ├── deposits.py         # 예·적금 및 중도해지
│   ├── loans.py            # 대출 및 조기상환
│   ├── benefits.py         # 정책 지원금
│   ├── goals.py            # 목표·기간·납입액 역산
│   └── projection.py       # 통합 자산 원장
└── testing/
    ├── console.py          # 임시 프로필·검색 JSON 독립 실행
    ├── evaluator.py        # 재현/실제 API 평가기
    ├── eval_questions.json # 편집용 질문 목록
    └── eval_cases.json     # 가상 입력 및 정답 기준

backend/tests/test_fund*.py  # 독립 단위 검사
docs/agents/Fund_Agent_설계안.md   # 정식 문서(현재 파일)
```

### 기존 설치본 갱신 시

신규 설치는 ZIP을 프로젝트 루트에 풀면 된다. 기존 `backend/agent/node_agents/fund` 폴더를 설치한 경우, ZIP은 파일이나 폴더를 자동 삭제하지 않으므로 해당 폴더를 백업한 뒤 프로젝트 외부로 이동한다. 기존 작업을 보존하려면 프로젝트 루트에서 아래 명령으로 먼저 백업할 수 있다. 다른 팀의 파일은 변경하지 않는다.

```powershell
$old = "backend/agent/node_agents/fund"
if (Test-Path -LiteralPath $old -PathType Container) {
    $backup = Join-Path (Split-Path -Parent (Get-Location).Path) ("fund_backup_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
    Move-Item -LiteralPath $old -Destination $backup
}
```

이후 ZIP을 프로젝트 루트에 풀고, 기존 호출부의 `agent.node_agents.fund` import를 `agent.node_agents.fund_agent`로 바꾼다. Supervisor의 작업 이름과 AgentBinding 등록 키는 `fund`를 유지한다. `fund.v3` 결과 스키마도 변경하지 않는다. 기존 `agent.py`의 공개 API 연결 기능은 새 패키지 안에서 유지한다. ZIP에는 생성된 `validation/`, `examples/`, `testing/results/`, 로그, 캐시, 환경 파일을 포함하지 않는다.

## 2. 운영 연결

상위 그래프가 실제 Agent 등록을 담당한다. 기존 `build_search_bindings()` 등록 위치에 Fund를 추가한다.

```python
from agent.node_agents.search.bindings import build_search_bindings
from agent.node_agents.fund_agent.fund_agent_main import build_fund_binding
from agent.graph.workflow import build_workflow

workflow = build_workflow(agents={
    **build_search_bindings(),
    "fund": build_fund_binding(),
})
```

또는 `from agent.node_agents.fund_agent.fund_agent_main import build_finance_bindings`를 사용하여 `build_workflow(agents=build_finance_bindings())`로 조립한다. 기존 사용자 서비스/인증/슈퍼바이저 설정이 있다면 그대로 유지한다. 기본 `build_workflow()`가 자동 등록하도록 수정한 것은 아니다. `build_fund_binding(model=...)`으로 모델을 주입할 수 있으며 기본은 요청마다 `OpenAIFundModel.from_env()`로 구성한다. 기존 `make_fund_binding()` 명칭도 유지한다.

`prepare_fund()`는 기존 `profile_view_for_task(..., 'fund')`를 이용하고 현재 조회된 보유 계약/부채 목록을 포함한다. 분기별 `holding_actions`, `liability_actions`, `horizon_months`, `allocation_pct`, `baseline_ref`는 기존 workflow의 투영을 따른다. 목록이 전체 보유내역이라고 확정하지 않는다. `AgentInput.upstream_results`는 Dispatcher가 직접 선행 완료 결과만 전달한다. Fund는 다른 검색 Agent를 직접 호출하지 않는다.

## 3. 현재 main 검색 결과 연결

| 출처 | 실제 반환 위치/필드 | 처리 |
|---|---|---|
| Product recommendations | `data.candidates[].key_attributes.rate_options[]`, `selected_rate_option_id`, `disclosure_id` | 선택된 단일 옵션만 사용. `%/year`/`month`, 금리 기준, 근거 참조를 검증하고 Python 스키마로 변환. |
| Product rate | `base_rate`, `max_rate`, `min_rate`, `average_rate`의 `{value, unit, evidence_ref, as_of}` | 값과 단위 및 근거 검증. 우대 최고금리와 대출 공시금리는 조건부. `average_new_loans`를 개인 적용금리로 확정하지 않음. |
| Product type | `rate_type`, `saving_type`, `repayment_type` | 단리/복리, 정액·자유적립식, 만기일시/원리금균등/원금균등 연결. 자유적립식은 사용자의 월 납입액을 일정으로 보고 "매월 같은 금액 납입" 가정을 표시한다. 적금 납입 시점을 사용자가 말하지 않았으면 문서화된 기본값(월말)을 가정으로 표시한다. 분할상환 일반 명칭은 보류(`source=product`). 공시에 복리 주기가 없으면 문서화된 기본값(월복리, 연 12회)을 가정으로 표시한다. 예금 만기 도구의 `principal_krw`는 상담의 예치 예정 금액(`deposit_principal_krw`)을 뜻하며(도구 입력의 `STATED_AS` 선언), 전체 자금과 비상금만 말한 경우 예치 금액은 그 차이로 파생된다. 사용자 금액이 후보의 공시 한도·최소 가입금액을 벗어나도 금액은 이미 주어졌으므로 다시 묻지 않고 그 후보만 보류한다(`source=product`). 적금·예금 후보 작업은 입력 전체가 근거이므로 서버가 모델 호출 없이 만기 계산 하나를 직접 만든다(배정 옵션 + 사용자가 말한 금액, 말한 기간은 옵션 기간과 대조). 기간이 다르면 사용자에게 다시 묻지 않고 공시 조건상 제외(`source=product`)한다. 근거가 부족할 때(대출 후보, 금액 미진술)만 아래 모델 경로를 쓴다. 모델 경로에서도 모델은 어떤 계산을 할지만 정하고, 금리·기간·이자 방식은 배정된 공시 옵션이, 금액은 이번 상담에서 확인된 사용자 값(`consultation_inputs`)이 근거다. 모델이 `candidate_terms` 없이 평면 인자를 넘기면 서버가 배정 후보로 감싼다: 다시 적은 후보 식별자는 배정 범위와 같을 때만 받고, 금리·이자 유형 사본과 null은 버리고, 기간은 어댑터가 옵션과 대조하며, 생략한 금액은 검증된 상담값으로 채운다. 다른 후보·알 수 없는 인자·근거 없는 금액은 감싸지 않으며, 그때의 인자 이름(값 제외)은 평가 진단 `unbound_argument_keys`에 남는다. |
| Policy recommendations | `key_attributes.benefits[]`의 `benefit_id`, `description`, `evidence_ref`, 구조화된 매칭 조건 | 정확한 지급조건이 모두 구조화된 경우에만 기존 BenefitInput으로 변환. 조건부 지원, 최대금액, 지급일/기간/수단 미상은 `needs_input`. 현재 검색기의 matching_contribution은 실제 지급 총액을 확정하기에 부족할 수 있음. |
| Product/Policy facts | `data.facts[]`의 `fact_id`, `entity_ref`, `field`, `status`, `source_kind`, `value`, `unit`, `baseline_ref` | `fact_ref`로 숫자/지원금 일부 및 지원하는 계약 열거값/날짜를 직접 참조. 실제 개인 계약의 ID, snapshot, 값 충돌, 단위, 출처 검사. 공개 공시를 개인 계약값으로 승격하지 않음. |

기존 v3의 단순 숫자 후보 fixture도 호환한다. 현재 검색 계약(`search_meta` 또는 선택 옵션/근거가 있는 후보)은 더 엄격한 검사를 적용한다. 후보 ID는 `task_id/run_id/candidate_id`, 사실 ID는 `task_id/run_id/fact_id`로 격리된다. 현재 분기와 리비전, 완료 여부를 확인한다. 후보마다 연산하고 다른 후보가 실패해도 성공한 계산을 보존한다.

실제 main의 정책 검색기는 `description` 및 일부 원문의 매칭 금액을 제공하나, `payment_timing`과 `duration_months`를 null로 둘 수 있다. 이 경우 지원금 총액이나 자산을 임의 계산하지 않는다. 지급 일정이 명확히 구조화된 후 연산할 수 있다. 정확한 계약 해지/조기상환 정산에는 추가 계약조건이 필요하다. 사실 조회의 복합 `rate_options`, `benefits`, 자연어 해지/환수 약관은 직접 숫자 계산으로 변환하지 않는다. 상품/정책 후보 조회 또는 별도의 구조화된 정산/지급 조건이 필요하다. Fund는 목록을 검색 결과로 노출하고 필요한 경우 추가 조회를 요청한다. 향후 지급 조건 추출/정산 규격은 검색기 담당자와 확정해야 한다.

## 4. 콘솔 / 평가 (Windows PowerShell)

```powershell
cd backend
# VSCode에서 파일 직접 실행해도 동일 진입점
uv run python agent/node_agents/fund_agent/fund_agent_main.py
# 패키지 진입점
uv run python -m agent.node_agents.fund_agent
# 실제 검색기의 AgentOutput JSON을 각각 읽기
uv run python agent/node_agents/fund_agent/fund_agent_main.py --upstream product_output.json policy_output.json --profile profile.json
# 단위 검사
uv run python agent/node_agents/fund_agent/fund_test.py --self-test
# 27 replay cases
uv run python agent/node_agents/fund_agent/fund_test.py --mode replay --suite all
# Standalone questions (no upstream, no scenario)
uv run python agent/node_agents/fund_agent/fund_test.py --mode replay --suite standalone
# Actual LLM standalone evaluation (API costs)
uv run python agent/node_agents/fund_agent/fund_test.py --suite standalone
# 실제 LLM의 검색 연결 판단 평가 (가상 데이터)
uv run python agent/node_agents/fund_agent/fund_test.py --suite N
```

실제 모드는 기존 `backend/.env`의 `OPENAI_API_KEY`, `OPENAI_MODEL`을 사용한다. API 실패 시 가짜 결과로 대체하지 않는다. 콘솔은 `:profile`, `:set <field> <JSON>`, `:upstream`, `:load <path>`, `:clear`, `:quit`을 지원한다. 질문별 독립 실행이며 임시 프로필/선행 결과만 유지한다. 검색 결과 파일은 실제 AgentOutput 또는 task_id별 AgentOutput 객체여야 한다(콘솔 화면 문자열, 검색 Hit 목록은 직접 입력 아님). 독립 콘솔에서 다른 리비전/시나리오 결과를 섞지 않는다. `--output`은 단일 실행에서 새 JSON 파일에만 저장한다. `needs_input` 및 `failed`는 exit code 1, 파일/입력 오류는 2. 예상된 누락이 있는 예제 역시 exit code 1이다.

평가의 `N-01~N-06`은 최신 검색기 반환 형식의 가상 fixture이다. `--mode replay`는 기록된 도구 호출을 재현하므로 실제 모델의 의미 판단 점수가 아니다. 결과 파일은 `fund_agent/testing/results/<실행시간>/`에 저장된다.

## 5. 반환 / 검수

공통 `AgentOutput`의 status/summary/data/evidence_refs/warnings/needed_fields 및 작업/실행/분기/revision ID를 유지한다. 대시보드 원천 `metrics`, `series`, `goal_results`, `asset_snapshots`, `calculations`, `calculation_evidence`, `roadmap`을 그대로 제공한다. `fund.v3` 결과 스키마는 호환되며 새 계산 근거에는 `disclosure_id`, `rate_basis`, `fact_ref`, `source_kind`, `entity_ref` 등이 포함될 수 있다. 미충족 항목은 `missing_requirements`와 `needed_fields`로 반환한다. 기존 workflow는 `needs_input/failed`에 대해 제한적 재계획을 수행한다. 화면 조립은 별도 모듈에서 담당한다.

## 6. 검증 및 제한

- 140개 Python 단위 검사 통과(기존 136 + 폴더 이동 회귀 검사 4); 질문 재현 평가 27/27 (검색 없는 독립 연산 11/11). 신규 회귀 검사는 backend/.env 경로, 공개 import 호환, 다른 작업 디렉터리에서 직접 실행, 패키지 실행을 확인한다.
- 최신 main의 검색 스키마를 직접 확인하고 이를 재현한 테스트이며 실제 Neo4j 조회나 OpenAI API 호출은 하지 않았다. 현재 실행 환경에 LangGraph가 없어 전체 운영 그래프 실행을 검증하지 않았다. 신규 AgentBinding의 호출 계약은 모의 workflow 포트로 검증했다.
- 기존 계산 엔진의 제약(세금/일수/복리 주기/수수료/기존 부채 일정, 정책 지급 조건)과 자연어 LLM의 작업 충족 판단 한계는 그대로 유지된다. 실제 모델 평가와 운영 통합 검증이 추가로 필요하다.

## 7. 검색 없는 독립 연산

원금 합계, 명시 금리 기반 이자, 현금흐름, 순자산, 목표 자금 및 가상 대출 연산에는 상품·정책 검색이 필요하지 않다. 원질문에 필요한 값이 모두 명시되어 있다면 `profile_view`는 비어 있어도 된다. 도구 인자를 생략하면 서버가 이번 상담에서 검증된 같은 의미의 사용자 값(`consultation_inputs`, 예: "매달 30만원씩 12개월 적금"의 월 납입액·기간), 그다음 프로필의 같은 키로 채운다. 이미 말한 값은 다시 묻지 않는다. 필수 정보가 그래도 없으면 0으로 치환하지 않고 `needs_input`을 반환한다. 상위 그래프 등록 방식은 2절과 동일하다.

| 평가 ID | 검증 결과 |
|---|---|
| F-02 | 12,000,000 KRW principal |
| F-03 | 10,887,803 KRW net maturity |
| F-04 | 7,514,109 KRW net maturity |
| C-05 | needs_input |
| G-02 | 24 months |
| F-05 | 1,300,000 KRW monthly surplus |
| F-06 | 8,000,000 KRW net worth |
| F-07 | 17,000,000 KRW projected; 3,000,000 KRW gap; 625,000 KRW/month required |
| F-08 | 300,000 KRW total interest |
| F-09 | needs_input: annual_rate_pct |
| F-10 | 17,000,000 KRW projected total assets; no product interest |
