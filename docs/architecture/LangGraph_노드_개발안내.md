# LangGraph 노드 개발 안내

> 2026-11-30 통합 패치. 전체 실행 및 환경 설정은 [LangGraph_Langfuse_개발안내.md](LangGraph_Langfuse_개발안내.md)를 따른다. 전문 에이전트 세부 계약은 기존 각 Agent 설계 문서를 정본으로 한다. 이번 문서는 개별 노드의 책임·연결·상태 수정 권한을 한 곳에서 관리한다.

## 1. 책임 분리

| 구분 | 구성 | LLM | 쓰기 책임 |
|---|---|---|---|
| 요청 진입 | Entry Router (`nodes/context.py`), Entry / Input Guard, Context Loader | X | 새 turn 초기화는 기존 `make_input`; 실행 보고서 초기화 |
| 판단 | Supervisor (내부 Profile/Memory 포트) | O | intent, scenario_state, execution_plan, pending_input, 승인 후보 |
| 작업 제어 | Plan Validator, Dispatcher, Task Runner, Skip Unavailable, Collector | X | 계획·run·outbox·agent_results |
| 전문 실행 | Product, Policy, Fund | O (Fund 계산은 Python) | AgentOutput만 반환; Collector가 저장 |
| 근거 검수 | Evidence | X | `review_results[task_id].evidence` |
| 분석 검수 | Reflection Agent | 조건부 | `review_results[task_id].reflection` |
| 제한 재계획 | Replan Execution, Replan Review → Supervisor | Supervisor | 보고서, 이후 새 계획/영향받는 run |
| 답변 | Final Advice Agent (내부 Comparison) | O | `final_advice` 초안, 휘발성 draft |
| 최종 검증 | Output Guard | X | validation 또는 초안 폐기 |
| 제한 답변 | Safe Fallback | X | 검수된 원본의 제한적 초안, 동일 Guard 재검증 |
| 출력 | Renderer + Dashboard Builder | X | `workflow_report.response`, phase |
| 추가 확인 | Ask User | X | waiting 상태 및 질문 출력 |
| 전달 후 | Snapshot/Memory Writer 포트 | X | 전달 확인 및 실제 저장 서비스 성공 시만 참조 갱신 |

공용 `MainState`와 기존 `AgentInput/Output`는 그대로 유지한다. `workflow_report`, `advice_draft`는 개발 그래프 내부 채널이다. 전문 Agent는 Dispatcher가 부여한 identity를 보존하고 `agent_outbox`에만 쓰며, 병렬 작업이 같은 reducer 없는 State 키를 수정하지 않는다.

## 2. 요청 진입과 실행 제어

- `nodes/context.prepare_input(raw, question)`는 기존 `supervisor.runtime.make_input()`으로 새 turn 또는 신뢰된 State를 구성하고 질문 길이/형식을 검사한다. Context Loader는 이미 확보된 프로필을 재조회하지 않는다. 실제 인증 및 Profile/Memory DB 포트는 요청별 Supervisor factory로 주입한다.
- Supervisor의 `reason → tools/plan → finalize` 구조는 유지한다. `compose` + 명시 `operation=explain`이고 현재 분석·이전 결과·분기·필수 질문·승인 대기가 없는 경우만 직접 일반 설명을 허용한다. 실패한 검색/계산을 일반 설명으로 숨길 수 없다. 분석 compose는 기존 현재 검수 통과 결과 규약을 따른다.
- Validator는 기존 `validate_intent_scenarios`, `validate_candidate_limits`와 `normalize_current`를 사용한다. Dispatcher는 `required_upstream`, `resolved_task_answers`, `revision_feedback`으로 전달 내용을 정하고 task별 `profile_view`를 투영한다. `Send`를 쓰는 작업에는 `run_id`를 발급한다.
- Collector는 원본 `workflow_control.collect_results`를 그대로 사용한다. 실행 가능 작업이 남으면 Dispatcher, 실제 실패/needs_input이면 최대 1회 재계획, 그렇지 않으면 검수로 이동한다. 미등록 작업은 `skipped`, 필수 선행 결과 없음은 `dependency_unavailable`이다.

## 3. Evidence Node

파일: `agent/nodes/evidence.py`, `review_common.py`. 공개 함수: `run_evidence(state) -> (reviews, counts)`.

| 대상 | 검증 |
|---|---|
| 공통 | 현재 task/run/revision/scenario 일치, completed만 대상, 최신 검수 재사용 |
| 검색 결과 | 후보/사실 모드와 outcome, 후보/사실 ID, 개별 근거와 원본 근거 목록, 자격/판매 상태, 선택 금리 옵션 |
| Fund | fund.v3, 원본 계산 별칭 및 evidence_ref, 원본 입력·provenance, 직접 선행 작업/계약 사실·계산 근거 연결 |
| 표시 데이터 | Fund 원본 수치/단위·가정 구분, 시계열·목표·자산 스냅샷/로드맵의 참조 정합성 |

새 Neo4j 검색 또는 공식 웹사이트 재조회는 하지 않는다. 근거의 **참조 정합성**을 검사하며 최신성/기관 원문 진실성을 별도로 보증하지 않는다. `eligibility.status=needs_check`인 후보는 조건부 안내가 가능하므로 이를 이유만으로 작업 반려하지 않는다. 미확인/충돌 facts는 확정 근거로 사용하지 않는다.

## 4. Reflection Agent

폴더: `agent/node_agents/reflection_agent/`. `reflection_agent_main.py`가 공개 연결점이며 `agent.py`의 `run_reflection()`을 호출한다.

1. Evidence가 통과한 현재 작업만 검사한다. 반려된 근거의 후속 작업은 `needs_check`로 보류한다.
2. Fund 원본 `calculation_evidence[evidence_ref].inputs`를 실제 등록된 도구 `discover_tools()`의 스키마로 검증하고 같은 순수 연산을 재현한다. 원본 결과 전체와 일치해야 한다. 재현 결과는 새 금융값으로 채택하지 않는다. 월별 시계열과 선언된 평가 기간도 검사한다.
3. 의미 검수 대상은 **Fund 계산 작업만**이다. Product/Policy 검색 결과의 원본 정합성은 Evidence가 맡으므로 Reflection 슬롯은 규칙상 `passed`이며, 검색 결과는 Fund 검수의 검증된 문맥으로만 전달된다(판정 대상 아님). 대상 Fund 작업, 그 선행 작업, 같은 계획의 Fund 작업을 문맥으로 묶어 `submit_review` 구조화 함수 호출 한 번으로 검수한다. 전체 프로필, 월별 schedule, 임의 원문 URL은 넣지 않는다.
4. 반환은 **작업별로 격리**한다. 잘못된 항목은 그 항목만 무시하고, 누락된 대상은 `needs_check`("의미 검수 결과가 누락되었습니다.")가 된다. 최상위 구조가 깨진 응답·불완전 응답·잘못된 함수 호출만 한 번 재시도한다. API 실패나 예산 소진은 Fund 대상만 `needs_check`로 두고, 이미 통과한 검색 결과는 그대로 최종 답변에 전달된다(가짜 통과 없음, 전체 폐기 없음). 모델은 Python 반려를 통과로 승격하지 않는다. 같은 run 재검수는 생략한다. 현재 반려만 Supervisor 재계획 대상이며 영향받는 작업은 기존 규칙으로 무효화한다.
5. Reflection의 모델 호출은 실행 예산의 **검수 예비분**(`CONSULTATION_REVIEW_RESERVE_*`)을 쓸 수 있다. 검색·Fund 같은 작업 단계는 이 예비분과 최종 답변 예비분을 쓰지 못하고, Reflection은 최종 답변 예비분을 쓰지 못한다.

공통 검수 외피 예시:

```json
{
  "task_fund": {
    "target_run_id": "run_current",
    "evidence": {"status": "passed", "issues": []},
    "reflection": {"status": "revise", "issues": ["평가 기간과 계산 기간이 다릅니다."]}
  }
}
```

`passed`: 해당 검사 범위 통과, `needs_check`: 검증 미완료/확인 필요(최종 분석에서 제외), `revise`: 수정 가능한 오류(제한 재계획). Evidence와 Reflection 슬롯을 서로 덮어쓰지 않는다. 최종 응답은 둘 다 passed인 최신 결과 및 검수된 의존 결과만 사용한다.

## 5. Final Advice + Comparison

폴더: `agent/node_agents/final_advice_agent/`. 통합 v2에서는 기존 기능을 유지하며 원문 T 참조와 안전한 대체 작성 기능을 추가했다. 운영 노드에서 실제 `run_final_advice(state, config=...)`를 사용한다. 자세한 규칙은 [Final_Advice_Agent_설계안.md](../agents/final_advice/Final_Advice_Agent_설계안.md).

- `Result Resolver`: 현재 유효한 검수 결과 및 선행 의존 참조만 선별한다. 불량 결과를 버리고 부분 답변 또는 답변 불가 상태를 반환한다.
- `Comparison Tool`: 복수 시나리오 또는 명시 후보 비교의 경우만 실행. 같은 기준일, 평가 기간, 시작 자산, 세전/세후, 단위·출처 등을 맞춘 뒤 원본 차이를 표시한다. 기준 미확인, 일부 시나리오 누락, 실행 불가 전망은 정량 우열을 보류한다. 같은 전략 내 상품 공시금리를 비교하되 공시금리와 실제 적용금리는 다르다.
- `Advice Composer`: 실제 LLM이 요약/섹션/주의사항과 참조 키만 선택한다. 숫자, 상품 이름 및 사실은 서버 토큰으로 치환한다. `source_text.py`는 근거가 연결된 정책·상품 반환 원문을 T 참조로 구성하고, `Response Builder`는 선언된 원문과 숫자 포함 후보명만 안전하게 정규화한다. 단독 숫자 일치만으로 근거를 인정하지 않는다. 새로운 검색·금융계산·가입/저장을 실행하지 않는다.
- `Response Builder`: `final_advice`를 조립하며 validation은 pending이다. 원래 모델 초안은 Output Guard의 재구성 검사에만 사용하고 공용 State/저장 JSON에 넣지 않는다.

일반 개념 질문도 Final Advice로 답하지만 최신 상품/정책·개인 계산의 구체적 근거는 전문가 경로를 사용한다. 분석 없이 직접 답변하는 경우 숫자나 특정 후보를 임의 생성하지 않는다.

## 6. Output Guard 및 재작성

파일: `agent/guardrails/output_guard.py`. `validate_advice(state, draft, general=...)`.

현재 검수 결과에서 참조와 비교를 재해석하고 **실제 모델 초안 또는 결정론적 대체 초안을 원본 데이터로 다시 조립**한다. `advice_id`를 제외하고 생성된 상담 초안과 정본이 동일한지 확인한다. 같으면 `validation=passed`, 다르거나 현재 검수 원본이 없으면 폐기한다. LLM의 잘못된 토큰/직접 숫자·URL/함수 반환 또는 무결성 오류에 한해 오류 코드·실패 필드·종류·허용 참조 키를 전달하고 Final Advice 재작성 최대 1회. 최초/재작성 진단은 `composition_history`에 유지한다. 실패가 남으면 아래 제한 답변을 시도한다. 네트워크 실패/미확인 검수/필수 정보 부족은 자동 무한 재시도하지 않는다.

### 안전한 제한 답변 (Safe Fallback)

파일: `agent/node_agents/final_advice_agent/tools/safe_fallback.py`, 공개 실행 함수 `run_safe_fallback()`.

작성 실패 시 현재 작업의 Evidence/Reflection 통과 원본이 있는 분석 경로에서 최대 한 번만 수행한다. 기존 후보·금리·지원 조건·계산값·차트 참조로 초안을 만들고, `Output Guard`를 다시 통과한 경우에만 Renderer로 보낸다. 추가 LLM/API/DB 호출, 검수 우회, 원본 없는 일반 설명 대체, 추가 입력/승인 우회는 없다. 제한 답변은 `partial`이며 최초 오류는 보고서에 유지된다. 실패해도 반복하지 않는다. 원본이 미검수이면 기존 실패 상태를 유지한다. 공용 State 추가 키는 없고 `final_advice.sections[].source_text_refs`와 개발 `workflow_report`만 확장한다.

이 Guard는 원본 참조·수치의 결정론적 무결성 검사다. 한글로 표현된 임의 주장, 보편적인 금융 조언의 의미, 문장 단정 여부를 기계적으로 전부 입증하지는 못한다. 실제 모델 품질 평가와 운영 정책 검수는 필요하다.

## 7. Renderer와 Dashboard Builder

파일: `agent/nodes/renderer.py`, `dashboard_builder.py`. Renderer는 `validation=passed`인 답변만 처리한다. `consultation.v1` 응답 예시의 개략 구조:

```text
response
  schema_version: consultation.v1
  advice_id
  answer / summary / sections[] / warnings[]
  candidate_cards[]     # 원본 candidate_refs에서 후보·자격·출처·공식 URL 조회
  comparisons[]         # Final Advice가 만든 표의 원본 구조
  dashboard
    schema_version: dashboard.v1
    scope: consultation
    metrics[]           # 검수된 지표와 출처
    series[]            # ref, points[]: 원본 Fund schedule
    goals[]             # ref, values: 원래 목표 입력/결과
    asset_snapshots[]   # ref, values: 해당 월 원본 자산 항목
    roadmap[]           # ref, values: 원본 목표별 행
    warnings[]          # 참조 해석 실패 시 해당 표시 제외
```

후보·금리·혜택·수치·URL을 새로 생성하지 않는다. 외부 URL은 원본의 http/https만 허용한다. `value_kind`(actual/estimated/planned/assumed), `scenario_id`, `as_of`, `source_task_id/source_run_id`, `evidence_ref`를 유지한다. 대시보드는 현재 상담 결과이며 실제 사용자의 자산 실적/저장 목표를 갱신하지 않는다. 프론트 팀은 `response`의 구체 타입을 확정한 뒤 목업 데이터를 이 값으로 대체할 수 있다.

## 8. 전달 후 서비스 및 개발 규칙

`nodes/post_delivery.after_delivery`는 실제 전달 성공을 확인한 호출자에게만 스냅샷/Memory 저장 포트를 제공한다. 스냅샷이 실제 저장된 뒤 `last_advice_ref`를 반환한다. 미주입이면 `not_requested`, 실패면 `failed`이다. 로컬 CLI는 쓰기를 요청하지 않는다. 실제 로그인 서비스에서는 인증 UUID, 권한 검증, 저장 승인/버전, 멱등성 및 오류 처리를 서버가 맡는다. 추천 수락/실제 가입·신청은 자동 처리하지 않는다.

개별 노드 추가 시 (1) 함수 입력/출력 계약, (2) State 쓰기 책임, (3) 정상/실패/재사용 조건, (4) API 호출 횟수·재계획 상한, (5) 테스트를 함께 작성한다. 전문 작업을 추가하지 않는 검수/렌더링은 `nodes/` 또는 `guardrails/`, 의미 판단이 필요한 전문/종합 기능만 `node_agents/`에 둔다.

검증 명령과 실제 API 테스트 한계는 [LangGraph_Langfuse_개발안내.md](LangGraph_Langfuse_개발안내.md#6-테스트와-미완료-범위)에 명시했다.
