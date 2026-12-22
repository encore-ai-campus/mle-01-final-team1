# Adaptive Reflection Layer

## 역할 및 그래프

독립 LangGraph `reflection_stage`는 최초 Final Advice 직전의 제한적 검수 계층이다. Collector/Acceptance의 정상 경로 뒤, Supervisor 직접 답변 경로, 보존된 결과에 대한 기존 연결 실패 종료 경로에서 진입한다. 일반 개념 설명 및 public-rate fast path는 추가 감사/LLM을 생략한다. `complete=False` 연결 확인 그래프에는 이 노드를 등록하지 않는다.

```mermaid
flowchart TD
    S[Supervisor / Profile] --> E[Dispatcher / Specialist Agents]
    E --> C[Collector / Acceptance]
    C --> R[Reflection]
    R -->|PASS / ADVISORY| A[Final Advice]
    R -->|Confirmed REPAIR + budget| F[Existing replan_review]
    F --> E
    A --> G[Output Guard]
    G -->|existing bounded composition repair| A
    G --> O[Renderer / Output Guardrail]
```

별도의 Supervisor 재계획은 추가하지 않는다. 의도/목적 자체의 누락은 의미 검토 의견이며 그 자체로 재실행을 정당화하지 않는다. 계획의 기존 구조 오류는 원래 plan validator가 처리한다.

## 검수 알고리즘

1. 기본 활성화. 일반 설명/public-rate/답변 복구 경로 제외.
2. Production 고정 계획 경로에서 native `resolve_state`를 사용해 현재 검증 참조를 읽는다. DB 조회, Fund 도구 재실행, LLM 없음. 정상 단일 상담에도 구조적 참조 감사는 수행하되, 시나리오 종합/프롬프트 준비 및 모델 호출은 필요할 때만 수행한다.
3. 기존 resolver의 명시적인 무결성 omission 코드만 후보화한다. 미확인 사실(`FACT_NOT_VERIFIED`), 정상 partial/조건부 계산, 비교 불가능, 단순 의미 의견은 후보에서 제외한다.
4. 현재 task/run/revision/scenario에 해당하는 완료 결과와 passed acceptance를 확인한다. 해당 후보에만 기존 Collector의 `search_issues` 또는 `fund_issues`를 직접 재사용한다. 이 두 번째 구조 검증에서도 오류를 반환해야 기존 Acceptance의 `revise`로 변경 가능하다. 예외 또는 불확실성은 증명이 아니다. 별도 replay는 하지 않으며 재실행 후 Collector의 정상 replay는 유지한다.
5. 확정 오류에 대해 기존 `affected_tasks`와 `retry_capacity`로 영향 범위와 예산을 검사한다. 전체 재실행/계획 변경 금지. 기존 review retry 한도 및 기존 rejection을 확인한다. 관련 없는 실패를 새로운 복구에 포함하지 않는다. 복구가 허용되면 기존 `replan_review`로 Command를 반환한다. 고정 edge를 병행하지 않아 두 경로가 동시에 실행되지 않는다. 답변 생성 후의 복구 루프는 Reflection을 우회한다.
6. 재시도가 불가하면 확인된 문제 작업의 acceptance만 `revise`, 기존 passed 의존 작업은 `needs_check`로 처리한다. 기존 resolver의 검증된 부분 답변 정책을 재사용한다. 해당 작업 외의 원본과 검수 결과는 유지한다. 정상 부분 결과의 불확실성은 이 경로에 들어오지 않는다.
7. 객관적 오류가 없는 경우 기존 Risk Gate로 의미 검토 필요성을 판단한다. 이미 확보한 native resolved 객체를 같은 호출 내에서 `prepare_resolved_advice`로 재사용한다. 정상 단일 상담은 LLM 0회, 복합 의미 판단은 전체 상담 최대 1회. 원질문 인용, 실제 task/ref, 소유 범위, 중복, 미확인 여부를 검증한다. 모델은 새 값/후보/도구/라우팅을 생성할 수 없다. 의견은 확인된 참조보다 낮은 권위를 갖는다. 게이트는 연결 표현 외에도 단일 작업의 명시적 인용 대상과 현재 수락된 자산 전망 기간의 차이를 약한 신호로 사용한다. 숫자 구분 쉼표와 명시적인 대안 선택 표현의 불필요한 검수를 줄인다. 이러한 신호는 오류 확정 또는 복구 권한이 아니며, 한국어의 모든 복합 의도나 범위 불일치를 검출하는 형태소/의미 분석기는 아니다.

## State 계약

MainState 키는 변경하지 않는다. WorkflowState에 기존 패치와 같은 private `reflection_advisory` 한 개만 사용한다. Entry 초기화, consultation/turn/plan revision/각 task run·status·scenario 및 acceptance 식별·상태 확인, Final Advice 사용 후 clear. 원래 모델 초안과 Output Guard의 참조 검증은 유지한다. Reflection은 전처리 결과/모델 응답 전체를 공용 State에 캐시하지 않는다.

| 경우 | 업데이트 | 다음 노드 |
|---|---|---|
| PASS | advisory None, 선택적 안전 진단 | final_advice_stage |
| ADVISORY | 현재 실행에 연결된 검토 의견, 진단 | final_advice_stage |
| REPAIR 승인 | 해당 리뷰 revise/needs_check, advisory None, 진단 | replan_review |
| REPAIR 불가 | 해당 리뷰 revise/needs_check, advisory None, 진단 | final_advice_stage |
| 테스트 전용 Shadow 주입 | 진단만, 기존 리뷰 변경 없음 | final_advice_stage |

`workflow_report.reflection.decision`은 PASS/ADVISORY/REPAIR. REPAIR는 객관적 확인을 뜻하고 `integrity.status`(`retry_admitted`/`confirmed_no_retry`)로 실제 재실행 여부를 구분한다. `workflow_report.reflection_repair_attempted`는 요청 내 최대 한 번의 복구 루프를 강제하며 `reflection_repair`는 이전 복구의 안전 진단을 보존한다. 노드 기록과 LLM generation은 기존 관측 방식을 재사용한다. 개인정보/원질문/근거 원문/임의 모델 문장은 추가 진단에 저장하지 않는다. `provider_failure`는 서버 소유의 제한된 실패 코드이며, `phase_timings_ms`에는 참조 해석·무결성 감사·의미 검토에 소비한 경과 시간만 기록한다. 검수 투영은 기존 검증된 F 참조의 금융기관, 금리 옵션 수치, 기준, 공시월과 실제 값 존재 여부를 유지하며 raw text는 추가하지 않는다. 프런트의 에이전트 진행 이벤트 계약은 변경하지 않는다.

## 비용과 제한

복구가 필요한 경우에만 실제 영향을 받는 작업을 한 번 재실행한다. 기존 `ExecutionBudget`의 answer reserve와 원자적 호출 제한을 유지한다. 기존 native reference resolution은 Reflection에서 한번, Final Advice/Output Guard는 각 경계에서 독립적으로 수행한다. 복합 상담에 대해 Reflection 내부의 중복 resolution을 제거했지만, 경계 간 검증은 의도적으로 공유 캐시를 사용하지 않는다. 실제 의미 검토 성능, 정상 과잉 개입률, 추가 지연 및 전체 그래프 동작은 회귀/E2E 및 테스트용 Shadow 주입 평가로 확인해야 한다. 내부에서 일관되게 잘못된 외부 자료나 답변 생성 이후의 모든 의미적 환각을 보장하는 계층은 아니다.

## 운영 설정

Reflection은 별도의 환경변수 없이 기본 활성화된다. 기존 Supervisor planning model resolver (`model_for('planning')`)의 상속 규칙 및 기존 OpenAI 인증 키를 사용한다. 의미 검토의 기본 요청 timeout은 5초, 추가 LLM 호출은 상담당 최대 1회이며 기존 예산 제한이 우선한다. Reflection 전용 mode/model/timeout/reasoning 환경변수는 읽지 않는다. 모델 설정 또는 인증이 없으면 의미 검토만 생략하며 결정론적 감사/복구는 기존 계약에 따른다. 명시적으로 테스트용 advice model을 주입한 그래프는 실서비스 Reflection API를 자동 호출하지 않는다. 독립 오프라인 검증에는 `reflection_reviewer`를 주입할 수 있다. 기존 off/shadow 설정 객체는 오프라인 평가용으로만 유지한다.
