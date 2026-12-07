# Final Advice Agent 설계안

> 통합 v2: 기존 main `03f7dd302bad209c4c4c8b1680495f37ea3f6c12` + LangGraph 전체 통합 v1에 적용하는 최종 답변 안정화 패치. 공용 MainState와 전문 Agent Envelope, Supervisor, 검색·Fund의 원본 계약은 유지한다. `workflow.py`의 최종 작성/검증 경로만 보완한다.

## 1. 목적 및 책임

Final Advice는 전문 작업의 결과를 **검증된 범위에서 종합하고 상담 답변 초안을 생성**한다. 사용자가 비교를 요청하거나 복수 시나리오가 있다면 내부 Comparison Tool을 실행한다. 별도의 Comparison Agent나 최상위 Comparison 노드가 필요하지 않도록 설계한다.

| 담당 | 책임 |
|---|---|
| Supervisor | 의도, 작업 계획, 분기, 추가 질문, 제한적 재계획 |
| Product / Policy | 상품·정책 정보, 사실 및 후보 조회 |
| Fund | 금융 계산, 자산 예측, 목표·로드맵 계산 |
| Evidence / Reflection | 원본과 계산·금융 판단에 대한 검수 |
| Final Advice | 현재 검수 결과의 선별, 조건부 비교, 종합 설명 및 화면 참조 |
| Output Guard | 현재 원본 참조와 초안의 무결성 검증·최종 출력 통과 판정(자연어 의미의 완전 보증은 아님) |
| Renderer | 검증된 후보·지표·시계열·로드맵을 프론트 응답으로 구성 |

Final Advice는 Neo4j 조회, 새로운 금융상품 검색, 이자 재계산, 가입/신청, 프로필·기억 저장을 하지 않는다.

## 2. 내부 흐름

```mermaid
flowchart TD
    A[MainState] --> B[Result Resolver]
    B --> C{실행·검수 통과 결과 있음?}
    C -- 미검수/미해결 --> X[blocked / needs_input]
    C -- 통과 --> D{비교 필요?}
    D -- Yes --> E[Comparison Tool - Python]
    D -- No --> F[Advice Composer - LLM]
    E --> F
    F --> G[Response Builder - Python]
    G --> H[final_advice 초안 / validation pending]
    A -. 서버가 명시한 일반 설명 .-> F
```

독립 Final Advice 호출은 최대 한 번의 LLM 호출이다. 통합 그래프에서는 구조화 오류/Output Guard 반려에 한해 추가 작성 최대 한 번, 이후 검수 원본이 있을 때만 Python 제한 답변을 한 번 시도한다. 제한 답변도 같은 Output Guard를 통과해야 한다. 테스트에서는 명시적으로 ReplayModel을 주입한다.

## 3. 입력과 검수 경계

공개 연결점: `backend/agent/node_agents/final_advice_agent/final_advice_agent_main.py`.

```python
from agent.node_agents.final_advice_agent import build_final_advice_agent

agent = build_final_advice_agent()
result = agent.invoke(state, config=config)
```

`state`는 기존 MainState를 읽기 전용으로 받는다. 전문 작업별 `AgentInput/AgentOutput`을 변경하거나, Final Advice를 `product/policy/fund` 작업 레지스트리에 등록하지 않는다.

- `messages`: 마지막 사용자 질문 (LangChain HumanMessage 또는 JSON 메시지).
- `intent`, `scenario_state`: 의도, 분기 ID·표시명·기간·공통 baseline 참조.
- `execution_plan`, `agent_results`, `review_results`: 최신 작업과 원본 결과 및 검수.
- `pending_input`, 프로필 변경 대기: 해결되지 않은 사용자 질문/승인이 있으면 작성하지 않음.
- 전체 프로필, 장기기억, 계산 시계열 원본을 LLM에 재전송하지 않는다.

전문 결과 채택 조건:

1. 해당 task가 완료 상태이고 `task_id/run_id/plan_revision/scenario_id`가 현재 실행과 일치.
2. 같은 run의 Evidence와 Reflection이 모두 `passed`. 검수 판정 `needs_check/revise`는 사용하지 않는다.
3. 선행 작업이 모두 채택되고 시나리오 간 의존성이 섞이지 않음.
4. 후보·사실·계산 원본을 참조할 수 있으며 필요한 근거 및 식별자가 일치.

개별 후보의 `eligibility.status=needs_check`와 검수 노드의 `needs_check`는 다르다. 전자는 검수를 통과한 후보의 조건부 표시가 가능하며, 후자는 결과 자체를 최종 종합에서 제외한다. `ineligible`, `expired`, `upcoming`은 추천 카드에서 제외한다. 검색 `no_match`는 유효한 검색 결과일 수 있으나 시장 전체에 대상 상품/정책이 없음을 의미하지 않는다.

일부 작업만 통과했다면 확인된 범위의 초안을 `partial`로 반환하고 누락 원인을 진단에 남긴다. 검수 통과 결과가 없으면 `blocked`로 종료한다. 진행 중 작업이 있거나 추가 질문/저장 승인이 대기 중이면 먼저 해당 경로를 처리해야 한다.

### 일반 설명 경로

```python
result = agent.invoke({"messages": [{"role": "user", "content": "적금이 뭐야?"}]}, general=True)
```

`general=True`는 서버가 일반 설명으로 명시적으로 분류한 경우에만 사용한다. 기존 계획·결과·검수·시나리오가 있는 State를 일반 설명으로 우회할 수 없다. 개인별 계산이나 최신 금융상품 추천에 사용하지 않는다. 통합 v1 이후 Supervisor는 명시적 일반 설명에 한해 `compose`로 직행할 수 있다. 일반 경로에는 검수된 전문 결과가 없으므로 작성 실패 시 원본 기반 대체 답변은 하지 않는다.

## 4. 조건부 Comparison Tool

별도 LLM 호출 없이 `intent.analysis_mode`, `intent.operation`, `scenario_state`로 비교 여부를 결정한다.

| 상황 | 처리 |
|---|---|
| 단일 진단·추천 | 비교 생략 |
| 후보 비교 | 같은 시나리오·Agent·상품/정책 유형의 후보를 나란히 표시 |
| 복수 전략 | 각 시나리오의 비교 가능한 원본 지표 정렬 |
| 비교 기준 누락/불일치 | 정량 비교 보류, 개별 확인 결과 설명 |

상품 비교는 선택된 `rate_option_id`의 값만 사용하며 기준일, 기간, 단위, 공시금리 기준, 금리/저축/상환 방식의 일치 여부를 확인한다. 기본금리/최고금리/평균금리 등을 섞어 비교하지 않는다. 수치가 있어도 적용 금리·전체 수익을 단정하거나 우열을 자동 결정하지 않는다. 정책은 혜택 설명과 자격을 나란히 표시하며 서로 다른 지원액을 합산하거나 순위를 임의로 매기지 않는다.

시나리오의 비교 가능한 지표는 v1에서 다음 Fund 계산에 한정한다.

- `project_future_assets`: 평가 기간, 기준일, 동일 시작 총자산·가용자산·부채, 세전/세후, 실행 가능 여부 일치.
- `calculate_deposit_maturity`, `calculate_savings_maturity`: 기간, 시작 원금 또는 월납입액/납입 시점, 세전/세후 기준 일치.
- `calculate_goal_amount`, `solve_savings_goal`: 동일 목표액·초기 목표 자산·기간·금액 기준 일치.

모든 시나리오의 선언 기간과 실제 계산 입력이 일치해야 한다. `baseline_ref`는 Supervisor가 검증해 공급한 참조만 사용한다. 저장 baseline이 없는 단순 가상 시나리오는 같은 turn의 명시적 시작 입력이 모두 일치하는 경우에 한해 비교한다. 기준이 맞는 원본 숫자의 단순 차이만 Decimal로 계산하고 차이의 방향과 두 지표 참조를 보존한다. % 차이는 percentage point로 구분한다. 이 계산은 금융 예측 재실행이 아니다. 복합 계약/대출의 새 상환·해지 계산 및 지원금 재산정은 Fund에 위임한다.

비교 상태: `not_requested`, `side_by_side`, `comparable_metrics`, `not_comparable`. 비교 가능 상태는 지표의 비교 가능성을 나타낼 뿐 전략 전체의 추천이나 최적성을 확정하지 않는다. 검수 실패·참조 누락이 있는 복수 시나리오는 정량 차이를 확정하지 않는다.

## 5. LLM 입력과 출력 참조

Result Resolver는 검수된 결과를 짧은 요청별 참조로 정리한다.

| 내부 키 | 원본 |
|---|---|
| `C0001` | 검색 후보의 task/run/candidate ID |
| `M0001` | Fund 원본 metric, 선택된 공시 수치, 원본 로드맵 지표 |
| `F0001` | 검색 사실 fact_id 및 검증 상태 |
| `D0001` | 동일 기준에서 계산한 차이와 양쪽 원본 metric |
| `T0001` | 현재 후보의 근거가 연결된 반환 텍스트 필드와 `source_path` |
| `S0001` | Fund `series_id` (원본 schedule 참조) |
| `G0001` | Fund goal_result 계산 참조 |
| `A0001` | Fund asset_snapshot 계산 참조 |
| `R0001` | Fund 로드맵 원본 계산 별칭과 행 경로 |

이 키는 한 요청에만 존재하는 내부 별칭이다. 영속 식별자로 사용하지 않는다. LLM은 `summary`, `sections[].title/body/refs`, `warnings`를 구조화된 함수 호출로 제출한다. 수치 및 고유 후보 이름은 `[[M0001]]`, `[[C0001]]`, `[[F0001]]`, `[[D0001]]`, `[[T0001]]`을 본문에 사용하고 서버가 원본에서 치환한다. 제목은 C 참조 또는 숫자 없는 제목을 사용한다. summary/warnings는 숫자·링크·토큰 없는 정성적 문장이다. S/G/A/R는 화면 데이터용 refs에만 둔다. 후보 자격의 추가 확인, 실제·가정·계획·추정 구분, 세전/세후를 유지한다.

### 5.1 v2 원문 참조와 정규화

실제 통합 실행에서 Policy 검색은 성공했지만 반환 자료의 정책명·지원액·기간·소득 조건이 기존 C 수준의 참조로만 전달되어 `UNREFERENCED_NUMBER_LINK_OR_TOKEN`이 연속 발생했다. 이 오류는 숫자/링크/토큰 규칙 위반을 뜻하며 거부된 모델 초안이 기록되지 않았으므로 실제 위반 문자열은 확정하지 않는다. v2는 숫자 검사를 없애는 대신 **근거가 있는 반환 텍스트를 참조 가능한 단위로 등록**한다.

| 원본 | T 등록 조건 |
|---|---|
| 정책 `benefits[].description` | 해당 필드에 연결된 `evidence_ref`가 후보 및 현재 작업의 근거 목록에 모두 존재 |
| 정책 신청 시작/종료일·신청 기간·신청 방법·소득 요건 | 동일 `policy_id`와 정확한 필드의 processed 또는 직접 Neo4j 속성 참조 일치 |
| 정책 최소/최대 연령 | `age_limit_flag=Y`, 유효한 범위의 정수, 동일 필드 근거; `N`이나 미확인 기본값은 등록하지 않음 |
| 상품 가입 대상·특별 조건·추가 유의사항·가입 방법·공시 시작/종료일 | 동일 상품/공시 ID에 대한 정확한 직접 Neo4j 속성 참조가 있을 때만 등록; 해석할 수 없는 불투명한 근거 ID를 추정 매핑하지 않음 |
| 검색 Agent 요약, 순위 점수, 지역 코드 | 원본 조건/숫자 참조로 사용하지 않음 |

`tools/source_text.py`가 T를 구성한다. `T`에는 후보의 source_task_id, source_run_id, plan_revision, scenario_id, candidate_ref, field, source_path, label, value, evidence_ref 및 자격/모집 상태가 들어간다. 서버는 원본 반환값과 항목명, 후보명을 함께 표시한다. 반환 자료가 이미 길이 제한에 걸렸을 가능성이 있으면 전체 원문 확인 필요로 표시한다. 월세 지원의 최대액·기간·가구 조건을 분리하여 확정 지급액으로 만들지 않는다. 공식 URL은 원본 후보 카드에서 가져온다. 모호한 사용자 월소득을 임의로 만원 단위 또는 세후 소득으로 확정하지 않는다.

`Response Builder`는 섹션에 선언된 참조와 정확히 일치하고 유일한 숫자 포함 후보명 또는 완전한 원문 문구를 토큰으로 정규화할 수 있다. 날짜/금액 등 단독 수치는 원문 어딘가에 같은 숫자가 있다는 이유로 허용하지 않는다. 후보명/문구가 모호하거나 원본과 달라지면 거부한다. 번호 목록의 숫자는 하이픈으로 정규화하며, 그 밖의 임의 숫자·대표적인 한글 금액 표현·URL·마크업·잘못된 토큰은 차단한다. 자연어의 모든 주장 및 한글 숫자를 기계적으로 보증하지는 않는다.

오류 진단에는 `error_details.field`(summary, sections[i].body 등), `reason`(unreferenced_number/raw_link/malformed_token 등), `allowed_text_refs`만 기록한다. 거부된 본문/숫자/URL은 진단이나 Langfuse에 기록하지 않는다. 재작성에 해당 진단을 전달하며 이전 답변 원문을 다시 전달하지 않는다.

시계열은 원본 배열을 복사하지 않고 `source_task_id`, `source_run_id`, `series_id`, `source`, `evidence_ref`, `as_of`, `scenario_id` 등의 참조를 반환한다. Renderer는 기존 Fund `resolve_series` 등을 활용할 수 있다. 후보의 공식 URL은 원본 후보에서 직접 해석한다. `source_path`는 후보 내부 또는 계산 레코드 내부에 상대적인 점 표기 경로다. 최종 Dashboard Builder의 UI 계약은 이 문서에서 확정하지 않는다.

## 6. 반환 계약

`run_final_advice(state, model=None, config=None, general=False)` → `AdviceResult`.

```json
{
  "status": "draft_ready",
  "final_advice": {
    "advice_id": "advice_<server-generated-id>",
    "summary": "확인한 조건을 기준으로 안내합니다.",
    "sections": [{"title":"상담 결과", "body":"...", "candidate_refs":[], "metrics":[], "evidence_refs":[]}],
    "warnings": [],
    "validation": "pending"
  },
  "diagnostics": {
    "code": null,
    "model_calls": 1,
    "accepted_task_ids": [],
    "blocked_tasks": {},
    "omissions": [],
    "reference_count": 0,
    "comparison_status": "not_requested"
  }
}
```

`candidate_refs`, `metrics`, `fact_refs`, `series_refs`, `goal_result_refs`, `asset_snapshot_refs`, `roadmap_refs`, `difference_refs`, `source_text_refs`, `evidence_refs`는 필요한 섹션에만 포함된다. 비교 요청이면 별도의 섹션에 `comparison` 구조를 추가한다. 추가 필드는 기존 `final_advice` 딕셔너리 내부에만 둔다. 공용 MainState의 키는 증가시키지 않는다.

상태 의미:

- `draft_ready`: 초안 작성 완료. 아직 최종 검수 아님.
- `partial`: 제한된 검증 결과로 초안 작성. 누락/비교 제한 안내 포함.
- `needs_input`: 사용자 정보/승인 대기. 초안 없음.
- `blocked`: 현재 검수·결과가 불충분하거나 작업 중. 초안 없음.
- `failed`: 입력, 참조, 모델, 통신 또는 생성 계약 실패. 초안 없음.

`validation: pending`을 Output Guard가 `passed` 등 최종 상태로 변경해야만 사용자에게 승인된 금융 답변으로 전달한다. `build_final_advice_node()`는 독립 연결용 최소 어댑터로 유지한다. 통합 그래프의 `final_advice_stage`는 `run_final_advice()`의 diagnostics를 workflow_report에 기록하고, 휘발성 `advice_draft` 채널을 Output Guard에 전달한다. Output Guard가 검수 원본으로 초안을 재구성해 동일성 검사를 통과하면 `validation=passed`를 확정한다. 실패 결과는 정상 상담으로 표시하지 않는다.

### 6.1 제한 답변 (safe_fallback)

통합 그래프는 작성 및 한 번의 허용된 재작성 이후에도 실패하거나, 작성 API 장애로 초안이 없을 때 `safe_fallback`으로 분기할 수 있다. `run_safe_fallback()`은 현재 검수된 참조를 다시 해석하고 `tools/safe_fallback.py`에서 후보별 원문·수치, 작업/시나리오별 계산 및 화면 참조를 사용해 결정론적 초안을 작성한다. LLM, Neo4j 재검색, Fund 재실행, 임의 순위/금액 계산은 없다. 표시 제한으로 상세 정보가 생략될 수 있음을 안내한다. 일반 설명·미해결 사용자 입력/승인·검수 실패 원본에 대한 우회는 금지한다.

`safe_fallback`은 동일한 `build_advice()`와 Output Guard를 거친다. 통과 시 `workflow_report.status=partial`, `phase=completed`, `final_advice.validation=passed`, `fallback.composition_mode=safe_fallback`, `fallback.model_calls=0`으로 표시한다. 원래 생성 실패 기록은 `composition_history`에 유지한다. 대체 답변이 불가능하거나 검증에 실패하면 기존 실패 상태를 반환한다.

## 7. 개발 실행 및 테스트

기존 통합 v1 적용 프로젝트의 루트에 v2 변경 파일 ZIP을 덮어쓴다. 변경분 패치이므로 기존 v1 파일은 필요하다. 신규 회귀 테스트는 `backend`에서 `python -m unittest discover -s tests -p "test_advice_policy_text.py" -v`로 실행한다.

저장소 루트의 PowerShell에서 실행한다. 기존 Python 3.12 가상환경을 사용한다. 추가 패키지 설치는 필요하지 않으며 실제 호출 시 기존 `python-dotenv`를 사용한다.

```powershell
$py = ".\backend\.venv\Scripts\python.exe"
$agent = ".\backend\agent\node_agents\final_advice_agent\final_advice_agent_main.py"

# 오프라인 회귀 테스트: API/DB 접속 없음
& $py $agent --self-test

# 비교 준비 결과만 확인 (가상 결과; 모델 호출 없음)
& $py $agent --case scenario --inspect

# 전체 초안 구조 확인 (고정된 테스트 모델)
& $py $agent --case scenario --replay
& $py $agent --case candidate --replay
& $py $agent --case mixed --replay

# 실제 OpenAI API로 가상 입력을 사용한 답변 생성 확인 (비용 발생)
& $py $agent --case scenario
& $py $agent --question "적금과 예금의 차이를 설명해줘."

# 실제 검수된 MainState JSON으로 실행 (개인정보 포함 가능, 신뢰한 로컬 파일만)
& $py $agent --state-file ".\reviewed_state.json"
```

`--case`는 테스트 전용 가상 상품/정책/수치와 가상 검수 판정을 사용한다. 실제 고객의 검수 결과를 가정으로 통과시키는 기능이 아니다. `--inspect`는 LLM을 부르지 않는다. `--replay`는 구조 검증만 수행하며 실제 모델의 응답 품질을 평가하지 않는다. `--output`은 JSON 파일 저장에 사용 가능하며 민감정보를 포함할 수 있으므로 공개 저장소에 커밋하지 않는다.

환경변수: 기존 `OPENAI_API_KEY`, `OPENAI_MODEL` 재사용. 필요할 경우 `FINAL_ADVICE_OPENAI_MODEL`로 모델만 별도 지정할 수 있다. 기존 `.env`는 수정하지 않는다. 직접 Responses API 호출 시 `store=false`를 전달하며 원시 응답·API 키를 오류에 포함하지 않는다. 통합판은 기존 `services/llm_observability.py` generation 계측을 사용한다. v2는 추가 모델 호출을 만들지 않으며 safe_fallback은 일반 노드 추적으로 남긴다.

## 8. 검증 결과 및 남은 작업

개발 환경에서 기존 Final Advice 42개, 통합 노드 33개, 신규 원문 참조/대체 답변 회귀 19개(총 94개) 통과. 첨부된 실제 실행의 반환 State를 로컬에서 재현했을 때 C 3개와 T 9개가 구성되었고, 참조 기반 초안 및 대체 답변이 각각 Output Guard를 통과하여 후보 카드 3개를 반환했다. 이 검사는 실제 정책 State를 사용하지만 모델 응답은 테스트 초안이며, 외부 API 재호출 검증은 아니다. 비교 대상·기간·기준일·초기 자산·세전/세후·실행 가능성, 최신 run/검수, 종속 작업 반려, 후보/사실/계산 참조, 잘못된 숫자/URL/토큰, 시계열과 로드맵 참조, API 요청 구조, 일반 질문 경로 및 원본 State 불변성을 확인했다. 직접 파일 실행 및 모듈 실행의 가상 입력 비교 경로도 확인했다.

실제 OpenAI/Neo4j 재호출, 팀 저장소의 전체 LangGraph 통합 테스트 9개, Langfuse Cloud 수신, 실제 모델의 문장 품질과 프론트 연동은 이번 패치에서 검증하지 못했다. 신규 통합 테스트는 로컬 의존성 설치 후 실행한다. 규칙으로 검증 가능한 비교 지표와 참조 범위를 우선 구현했으며, 지원되지 않는 계산 유형의 종합 비교는 개별 설명 또는 비교 보류로 처리한다.

통합 패치에서 Fund 등록, Evidence/Reflection, Final Advice 내부 비교, Output Guard, Renderer, 일반 설명 경로를 실제 최상위 그래프에 연결했다. 구체적인 실행·재계획·Langfuse 연결은 [LangGraph_Langfuse_개발안내.md](../../architecture/LangGraph_Langfuse_개발안내.md)와 [LangGraph_노드_개발안내.md](../../architecture/LangGraph_노드_개발안내.md)를 따른다. 실제 외부 API/Neo4j/Cloud 실행 검증은 팀 환경에서 수행한다.
