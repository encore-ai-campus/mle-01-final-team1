# 청년 금융 멀티에이전트 — Supervisor 개편 설계 및 개발 계획서

- **작성일 / 개정일:** 2026-12-14
- **문서 버전:** v2.0 — Profile 통합 요청, Memory 활용 정책 및 상담 적합성 검토 반영
- **기준 저장소:** [encore-ai-campus/mle-01-final-team1](https://github.com/encore-ai-campus/mle-01-final-team1)
- **검토 기준:** `main` / `28ee4108bc77125fc763e15150ac7fcaeec7eb24`
- **상태:** 상담 적합성 검토를 반영한 설계 합의안 및 구현 계획 (미구현·미실행)
- **범위:** Decision Model, Template, Profile Agent/Memory, 실행 계획 및 반환 처리, 평가
- **향후 확장:** Supervisor 최상위 Scenario Orchestrator — 이번 단계에서는 PASS

> 핵심 목표: Supervisor는 상담의 목적과 업무 흐름을 판단·제어하고, Template은 필요 정보와 실행 명세를 제공하며, Profile Agent는 정보 확보와 질의를 책임진다. 전문 에이전트는 자신의 검색·계산 방법을 독립적으로 결정한다. 실행 결과에 따른 복구는 가능한 한 알고리즘으로 수행한다.

---

## 1. 배경과 문제 정의

현재 시스템은 Supervisor-first 구조, 전문 에이전트, LangGraph 실행 제어, Template Registry 및 계획 검증을 이미 갖추고 있다. 전체 구조를 다시 만드는 대신, 각 구성 요소의 책임과 연결 방식을 개선한다.

| 문제 | 영향 | 개선 방향 |
|---|---|---|
| `select_rule()` 중심 정규식·키워드 라우팅 | 유사한 표현, 부정·제외 조건, 복합 목적에서 오분류 | Decision Model 기반 의미 분류를 기본으로 전환 |
| 템플릿 선택과 정보 수집의 결합 | 잘못된 분류가 불필요한 질문·호출로 전파 | 선택 명세와 실행·정보 명세 분리 |
| Profile과 Memory의 직접·별도 호출 | 사용자 정보 관리 주체가 분산 | Profile Agent를 단일 접근 창구로 통합 |
| Supervisor 및 API 등에서 정보 요청·질의 처리 분산 | 중복 조회, 재질문, 재계획 가능성 | Profile이 정보 수집·질문·답변 해석·검증을 담당하고 API는 전달·상태 저장 담당 |
| 에이전트 반환 상태만으로 원인 판단이 어려움 | 공시 누락·내부 오류를 사용자 질문으로 오인할 수 있음 | 구조화된 원인 보고와 후속 행동 정책 |
| 예외가 발생할 때의 불필요한 전체 재계획 | 비용 증가 및 정상 작업의 재실행 | 영향받은 작업만 복구, 검증된 성공 결과 보존 |
| 시나리오 비교와 복합 업무 조합의 혼재 | 향후 독립 전략 비교 확장 어려움 | 상위 시나리오 계층과 하위 템플릿 실행 단위를 분리 |

### 1.1 확정된 설계 의도

1. 기존 `SUPERVISOR_DECISION_MODEL`을 의미 기반 템플릿 선택의 기본 모델로 사용한다. Qwen/LoRA 및 별도 임베딩 분류기는 이번 개발에서 제외한다.
2. 사용자 문장을 템플릿의 표현 방식으로 제한하지 않는다. 템플릿은 자연어의 정답이 아니라 상담 업무의 재사용 가능한 실행 명세다.
3. 템플릿에 필수·부가·조건부 정보 요구, Memory 활용 정책 및 목적, 기본 실행 관계를 사전 정의한다. Supervisor가 매번 같은 정보 목록이나 기억 검색어를 LLM으로 재생성하지 않는다.
4. 템플릿 선택 후 Profile Agent에 현재 상담 목적·사용자 원문·필수/부가/조건부 정보·Memory 활용 정책을 통합 요청한다. Memory Agent는 Profile 내부에서 사용하며, 검색어·검색 범위·검색 방법·관련성 판단은 내부에 위임한다. 단기 문맥으로 해결 가능한 이전 참조는 별도 장기기억 조회 없이 해결한다.
5. Profile Agent가 현재 발화·세션 문맥·등록 정보·상담 기억을 조합하고, 필요한 사용자 질문 생성부터 답변 검증 및 재개까지 책임진다. 상담 입력과 영구 사용자 정보, 과거 기억, 가상 조건을 구분하며, 부족한 부가 정보나 기억으로 인해 가능한 상담을 중단하지 않는다.
6. Product/Policy/Fund의 내부 검색·계산 방법은 Supervisor가 과잉 간섭하지 않는다. 목적, 조건, 필요한 결과, 검증된 입력만 전달한다.
7. 반환 결과에 따라 정상 진행, 추가 정보 확인, 국소 재실행, 부분 완료, 제한적 재계획, 안전한 종료를 구분한다.
8. 향후 Scenario Orchestrator를 Supervisor 내부 최상위에 올릴 수 있도록 설계하되, 신규 시나리오 분기 및 비교 실행은 이번 범위에서 PASS한다.
9. 기존에 정상 작동하는 기능·승인 흐름·API·계산·검색·Final Advice·검증 기능을 보존하며 CI/CD는 최소화한다.

### 1.2 이번 범위에서 하지 않는 작업

- 신규 Scenario Orchestrator의 전략 생성, 시나리오별 템플릿 반복 실행, 동적 예산 배분, 시나리오 간 순위·비교 로직 구현.
- Qwen 도입·파인튜닝, 새로운 벡터 DB 또는 템플릿 임베딩 인덱스 구축. Memory의 벡터 검색 도입, 장기기억 자동 저장 범위 확대, 별도 사용자 데이터 저장소 신설도 이번 기본 범위에서 제외한다.
- 전문 검색기·Fund 계산기·Final Advice의 전면 재작성, Evidence/Reflection LLM 에이전트 재도입.
- 별도 YAML 실행 엔진, 대규모 MainState 개편, 데이터베이스 스키마 변경을 기본 전제로 하는 작업.
- GitHub 브랜치·PR 생성이나 CI/CD 확장. 실제 구현 시 로컬 적용 가능한 패치 또는 압축파일을 우선 제공한다.

---

## 2. 목표 아키텍처

```mermaid
flowchart TD
    U[사용자 질문] --> G[기존 입력 / 서비스 범위 Guardrail]
    G -->|허용| S0
    G -->|범위 밖 / 차단| X[기존 제한 응답]
    subgraph SUP[Supervisor 및 내부 협력 계층]
        S0[Scenario 확장 지점: PASS] --> D[Decision Model: 의미 기반 템플릿 선택]
        D --> T[Template Registry / Composer]
        D -->|참조 해소가 먼저 필요: 제한 요청| P
        T --> R{필요 정보 요청 존재?}
        R -->|사용자 문맥 또는 기억 필요| P[Profile Agent: 정보 수집·질문·검증]
        subgraph PROF[Profile 내부 서비스]
            DB[Profile DB Service]
            M[Memory Agent / Service]
            I[현재 발화 / 세션 Context / 직전 답변 Snapshot]
        end
        P <--> DB
        P <-->|정책상 필요한 경우만| M
        P <--> I
        P -->|실제 필요값 미확보 및 질문 필요| Q[기존 ask_user / pending_input]
        Q -->|다음 사용자 응답| P
        P -->|문맥 확인 후 의도 재판단 필요| D
        P -->|정보 확보 또는 조건부 진행| C[Plan Compiler / Validator]
        R -->|없음| C
        D -->|정상 금융 질문이나 템플릿 부적합| A[기존 Adaptive Planner]
        A -->|필요 정보 위임| P
        A -->|검증된 실행 초안| C
        H[Result Handler: 보고 정규화·복구 결정]
        H -->|사용자 정보 부족| P
        H -->|Retry / Rebind / Resume| C
        H -->|제한적 Replan| A
    end
    C --> EX[기존 Dispatcher / DAG 실행]
    EX --> PR[Product Agent]
    EX --> PO[Policy Agent]
    EX --> F[Fund Agent]
    PR --> CO[기존 Collector / Acceptance]
    PO --> CO
    F --> CO
    CO --> H
    H -->|실행 가능한 후속 작업| EX
    H -->|완료 / 부분 완료 / 안전 종료| FA[Final Advice]
    FA --> OG[Output Guard / Renderer / API]
```

> 위 그림은 논리적인 책임 관계이다. 신규 그래프 노드를 전부 추가하라는 의미는 아니다. 기존 `entry`, `context_loader`, `supervisor`, `plan_validator`, `dispatcher`, `task_runner`, `collector`, `replan_execution`, `replan_review`, `clarify_work`, `ask_user`, `final_advice_stage`, `output_guard`, `renderer`, `safe_fallback`을 최대한 재사용한다. 실제 선행·후행 관계는 기존 DAG가 관리하며 Product/Policy/Fund를 항상 전부 또는 병렬 호출하지 않는다.

### 2.1 책임 및 구현 방식

| 구성 요소 | 책임 | 처리 방식 |
|---|---|---|
| Guardrail | 입력 형식, 서비스 범위, 허용되지 않는 요청 처리 | 기존 경계 활용, 미비 부분 별도 보완 |
| Decision Model | 의미 이해, 템플릿 단일·복수 선택, 제외·선호·참조 판단 | LLM, 구조화 출력 |
| Template Registry | 업무 의미와 필수·부가·조건부 정보, 실행 명세 | 선언형 Python Registry |
| Template Composer | 선택된 템플릿의 정보 계약·실행 초안 조합 | 결정론적 알고리즘 |
| Profile Agent | 사용자 정보·기억 통합, 질의, 응답 검증, 승인 요청 | 기존 서비스 + 필요 시 LLM |
| Memory Agent | 관련 장기기억 조회 및 출처·관련성 확인 | Profile 내부 호출, 기존 인증 서비스·저장소 유지 |
| Memory Writer / 저장 서비스 | 허용된 저장·삭제·중복 방지 및 전달 이후 기록 | 기존 API·저장 정책 유지; resolve_context의 읽기 경로와 분리 |
| Supervisor | 실행 제어, 문맥·오류에 따른 제한적 계획 변경 | 알고리즘 우선, 필요 시 Decision/Adaptive |
| Compiler / Validator | 실행 가능한 DAG 생성 및 계약 검증 | 기존 기능 재사용 |
| Product / Policy / Fund | 목적에 맞는 전문 업무 수행 | 기존 독립 처리 |
| Collector / Result Handler | 결과 수집·검증, 원인 구분, 복구 정책 | 알고리즘 우선 |
| Final Advice | 검증된 후보·계산·제약의 종합 및 표현 | 기존 알고리즘 + LLM |

---

## 3. Decision Model — 의미 기반 템플릿 선택

### 3.1 기존 구조와 변경 방향

기준 코드에는 `ModelSelector`, `ContextDecisionModel`, `LiveInfoClassifier`가 이미 존재한다. `ModelSelector`는 단일 템플릿 ID를 반환하며 복합 의도는 `custom`으로 돌리는 형태이다. 실제 `core/controller.py`의 초기 라우팅은 `select_rule()`을 중심으로 하고, 일부 정보 조회에서 별도 분류기를 호출한다.

- 기존 Decision Model 설정과 공통 호출 방식을 재사용한다. 분류 목적의 LLM 호출은 중복시키지 않는다.
- 일반 신규 상담의 경우 Decision Model이 선택을 담당한다. `select_rule()`은 원칙적으로 후보 힌트·기존 회귀 호환·충분히 검증된 명시적 단순 요청 처리에만 제한한다. 부분 문자열 매치가 의미 판단보다 우선하는 경로는 축소한다.
- 기존의 승인 대기, 후속 질의, 재실행 및 이전 상담 상태 복구는 일반 신규 분류보다 우선한다. 이미 처리 중인 질문을 매번 신규 상담으로 분류하지 않는다.
- 명시적 단순 계산이나 공개 사실 조회의 빠른 경로는 전체 문장과 조건이 안전하게 검증된 경우에만 유지한다. 복합 의도·부정·참조가 있는 경우 선점하지 않는다.
- 현재 모델 연결은 OpenAI Responses API에 의존한다. 이번에는 기존 설정을 그대로 사용하며, 로컬 `.env`의 실제 모델명은 실행 환경에서 확인한다.
- `model_open`, `budget_scope`, `ExecutionBudget` 등 공통 예산·추적 정책을 적용한다. 기존 직접 `urlopen` 경로가 호출 예산 밖에서 동작하지 않도록 점검한다.

### 3.2 입력과 출력 계약 (제안)

Decision Model 입력: 현재 발화, 필요한 최근 대화, 상담의 진행 상태, 제한된 문맥 참조, 템플릿 선택 명세. 프로필 DB 전체나 기억 원문 전체를 분류기에 전달할 필요는 없다. 사용자 발화와 기억은 명령이 아닌 데이터로 처리한다. 현재 질문의 지시 대상이 세션에서 이미 식별되면 그 참조만 활용한다. 참조가 불명확한 경우에 한해 Profile에 제한된 참조 해결을 요청한 뒤 분류를 한 차례 재개한다. 분류기에서 직접 Memory 조회 도구를 호출하지 않는다.

출력은 엄격한 구조화 스키마로 제한한다. 다음 JSON은 목표 인터페이스 예시이며 현재 코드의 실제 스키마는 아니다.

```json
{
  "route": "template",
  "selected_templates": ["saving_recommendation", "policy_eligibility"],
  "objective": "월 50만원씩 2년 동안 저축할 상품과 지원정책 탐색",
  "constraints": [
    {"description": "월 50만원", "strength": "required", "source_quote": "월 50만원씩"},
    {"description": "2년", "strength": "required", "source_quote": "2년 동안"}
  ],
  "excluded_actions": [],
  "context_reference": null,
  "unresolved_intents": []
}
```

- `route`는 등록된 템플릿 실행, 문맥 확인, 목적 확인, 기존 Adaptive 등 제한된 경로로 정의한다.
- `selected_templates`는 Registry ID만 허용한다. 중복·충돌·금지된 조합은 서버에서 검증한다.
- 사용자 조건은 필수 조건, 선호, 제외 조건으로 구분하며 원문 또는 검증된 Context로 확인한다. 수치·가정·정책 자격·계약 ID를 LLM이 확정하거나 생성하지 않는다.
- 모델은 필수/부가 정보의 전체 목록, 실행 ID, 상태, 저장 승인, 임의 도구 쿼리, 검색 방법, 실제 계산 결과를 생성하지 않는다. 과거 참조가 사용자의 요청에 실제로 포함되는지와 참조 대상의 단서만 반환한다. Memory 정책 및 조회 목적의 기본값은 Registry/Composer가 결정하고, 검증된 명시적 참조·업무 요구에 한해 정책을 보정한다.
- LLM의 자체 확신 점수는 유효성 판정의 단독 근거로 사용하지 않는다. 구조 검증, 범위·제약·문맥 충돌 검사 및 실제 평가 결과를 사용한다.
- 스키마·전송 오류 시 제한된 재시도 또는 기존 Adaptive/안전 종료를 적용한다. 오류가 났다고 아무 템플릿이나 선택하지 않는다.

### 3.3 질문 유연성과 예외 경로

| 요청 유형 | 목표 처리 |
|---|---|
| 다양한 말투, 동의어, 간접 표현 | 목적과 문맥을 기준으로 동일한 업무 선택 |
| 특정 상품·정책의 단순 조회 | 개인화 업무로 확대하지 않고 해당 전문 에이전트만 호출 |
| 부정·제외 표현 | 언급된 단어를 의도로 오인하지 않고 실행 금지 조건으로 보존 |
| 복합 요청 | 복수 템플릿 조합, 누락·충돌 검사 |
| 템플릿은 있으나 세부 조건이 다름 | 가변 목적·제약과 함께 실행 |
| 이전 상담 참조 | 최근 대화로 먼저 해결하고 필요한 경우 Profile에 제한 요청해 의미 확정; 장기기억 조회는 미해결 시에만 |
| 정상 금융 상담이지만 적합한 레시피 없음 | 기존 Adaptive 사용, 임의 템플릿 강제 선택 금지 |
| 상담의 목적이나 참조 대상이 모호 | 최소한의 확인 질문 |
| 서비스 범위 밖 / 허용되지 않는 요청 | Guardrail 또는 범위 제한 응답 |

예: `지원정책은 제외하고 적금만 추천`은 `saving_recommendation`으로 처리한다. `적금과 정책을 함께 추천`은 두 업무를 조합한다. `지난번 그 상품보다 좋은 걸 찾아줘`는 필요한 기억을 확보한 뒤 비교 목적을 확정한다.

**Guardrail 경계:** 사용자 의도에 따라 비정상·서비스 범위 밖 질문은 Guardrail이 우선 처리하도록 설계한다. 다만 기준 코드의 `agent/nodes/input_guard.py`는 길이·빈 문자열·형식 검사만 수행한다. 실제 서비스의 범위 판별 및 프롬프트 주입·권한 경계가 어느 API/그래프 단계에서 보장되는지는 구현 전에 확인해야 한다. 현재 Guardrail이 모든 이상 질문을 걸러준다고 가정하지 않는다. Decision Model 및 실행 Validator에도 최소한의 범위·스키마 검증을 유지한다.

---

## 4. Template Registry — 정보와 실행을 함께 정의

### 4.1 템플릿 구조

기존 `node_planning/registry.py`의 `Template`, `Requirement`, `reads`, `requirements`, `memory`, `version`을 단일 원본으로 유지·확장한다. 문서용 YAML을 별도 실행 설정으로 중복 관리하지 않는다.

| 영역 | 내용 | 이용 주체 |
|---|---|---|
| Selection | 업무 목적, 적용 범위, 긍정·부정 예시, 유사 업무와의 차이, 조합 가능성 | Decision Model |
| Information Contract | 필수·부가·조건부 정보, 타입·단위·출처·사용 단계, 기억 정책 | Composer / Profile |
| Execution | 기본 task 유형, 전문 에이전트, 필수 의존 관계, 결과 계약 | Compiler / Validator |
| Constraints | 사용자 조건 유지, 금지 행동, 전문 에이전트 자율성 | 전체 경로 |
| Result Policy | 공통 반환 처리 정책 및 필요한 예외 | Result Handler |
| Version | 명세 버전 및 회귀 검증 기준 | 실행 로그 및 평가 |

고정되는 것은 업무 계약과 필수 실행 관계다. 사용자 목적·세부 제약·상품 선호·복합 업무·후속 정보는 가변 입력으로 다룬다.

### 4.2 적금 추천 명세 예시

```yaml
id: saving_recommendation
version: next
selection:
  description: 사용자의 저축 목적에 맞는 신규 적금 상품 추천
  examples:
    - 월급날마다 조금씩 모을 만한 상품을 찾아줘
    - 나에게 맞는 적금을 추천해줘
  exclusions:
    - 특정 상품의 공개 사실만 조회
    - 추천 없이 지정된 조건으로 계산만 수행
    - 기존 계약 해지 여부 자체의 비교
  allow_composition: true
information:
  required:
    - field: monthly_contribution_krw
      stage: personalized_amount_comparison
      source: consultation
    - field: term_months
      stage: personalized_maturity_comparison
      source: consultation
  optional:
    - financial_profile.monthly_net_income_krw
    - basic_profile.employment_status
    - financial_profile.holdings
  conditional:
    - when: selected_candidate_requires_verified_eligibility
      source: candidate_requirements
      stage: eligibility_check
  memory:
    policy: if_relevant
    purpose:
      - 이전 저축 상담의 비교 조건 확인
      - 현재 업무와 관련된 금융상품 선호 확인
execution:
  - id: product_search
    agent: product
    purpose: 사용자 조건에 적합한 적금 후보 검색
  - id: candidate_calculation
    agent: fund
    purpose: 검증된 후보별 만기금 계산
    depends_on: [product_search]
constraints:
  preserve_user_conditions: true
  delegate_search_strategy: true
result_policy: default
```

예시에서 사용한 `stage`와 정책 이름은 설명용으로, 실제 구현 시 기존 Registry의 stage 및 허용 필드 계약에 맞춰 정규화한다. 기존 계산·검증에 필요한 독립 task(예: 원금 계산)는 누락시키지 않는다. `Final Advice`는 전문 Agent task로 중복 등록하지 않고 기존 종합 노드를 사용한다.

### 4.3 업무 유형과 정보 수집 예시

기존 세부 템플릿을 유지하며 정보 조회, 추천, 계산, 비교, 금융 계획, 자격 검토, 프로필 관리, 후속 상담 등의 의미 그룹을 선택 명세에 반영할 수 있다. 별도 상위 분류 모델을 추가하거나 모든 그룹을 새 클래스로 재구성하는 것은 필수 조건이 아니다.

| 업무 | 필수(소비 단계 기준) | 부가 | 주요 전문 작업 |
|---|---|---|---|
| 개념 설명 | 없음 | 없음 | 기존 일반 응답 |
| 특정 상품/정책 조회 | 확인 가능한 대상 | 없음 | Product 또는 Policy |
| 공개 금리 검색 | 상품 종류 등 검색 대상 | 기간, 은행 선호 | Product |
| 맞춤 적금 | 월 납입액, 기간(정확한 비교 시) | 소득, 직업, 기존 상품 | Product, Fund |
| 맞춤 예금 | 실제 예치 금액, 기간(정확한 비교 시) | 비상금, 가용 자산 | Product, Fund |
| 목돈·비상금 분리 | 전체 자금/예치금/비상금 중 산출에 필요한 조합 | 관련 자산 정보 | Product, Fund |
| 정책 추천 | 초기 검색 자체에는 고정 필수 입력 없음 | 나이, 지역, 소득, 취업 상태 | Policy; 후보별 조건 확인 |
| 단순 계산 | 해당 공식에 필요한 실제 입력 | 없음 | Fund |
| 목표 계획 | 목표액, 기한; 필요한 계산 단계에서 초기 자금/월 여유액 | 자산, 관련 목표 | Fund, 필요 시 Product |
| 기존 계약 비교 | 비교에 필요한 계약 조건 및 기간 | 자산, 소득 | Product, Fund; 기존 비교 기능 보존 |
| 이전 상담 | 비교·정정에 필요한 이전 상담 참조 | 관련 선호 | Profile + 필요 작업 |
| 프로필 변경 | 변경 대상, 실제값 여부, 승인 | 해당 없음 | Profile 승인 흐름 |

> 필수 정보는 해당 소비 단계에 한해 필수이다. 예를 들어 기간이 아직 없더라도 공개 금리 조회가 독립적으로 가능하면 먼저 실행할 수 있다. 정확한 맞춤 비교가 불가능하면 질문하거나 조건부 결과로 구분한다. 기존 계약을 유지하기만 하는 요청에 상세 해지 조건을 요구하지 않는다. 명세의 필수 필드를 실제 사용자에게 항상 질문한다는 뜻이 아니다.

### 4.4 조합 규칙

- 한 상담에서 여러 업무를 수행하는 경우 복수 템플릿을 조합한다. 복합 상황마다 새 템플릿을 만들지 않는다.
- 동일 의미·출처·단위·범위의 정보 요구는 중복 제거한다. 같은 범위에서 required가 optional보다 우선한다.
- 필수성은 각 task/stage와 연결해 보존한다. 특정 작업의 필수 정보 때문에 독립적인 다른 업무까지 무조건 중단하지 않는다.
- 이름이 같은 월 납입액·기간이어도 기존 계약, 신규 계약, 서로 다른 목표, 미래 시나리오의 값이면 합치지 않는다.
- 서로 호환되는 업무는 공통 프로필 요청으로 묶고, 필수 의존 관계만 연결한다. 기억 목적도 실제 소비 업무와 참조 범위별로 병합하되 관련 없는 기억의 검색 권한을 확대하지 않는다. `required`는 해당 참조를 소비하는 작업만 차단할 수 있고, 단순 공개 조회·계산 같은 독립 작업에는 전파하지 않는다. 조합 충돌·순환·후보 및 task 한도 초과는 검증 후 기존 Adaptive 또는 부분 실행으로 처리한다.
- 예시: 적금 추천 + 정책 추천 → 하나의 상담 계획. 적금 유지 vs 해지 → 대안 전략 비교로서 향후 시나리오 계층 대상이며, 기존 비교 경로는 그대로 유지한다.

---

## 5. Profile Agent — 사용자 정보 통합 및 추가 질의

### 5.1 실제 상담 에이전트 관점의 설계 검토

**검토 결론: 통합 Context 요청 구조를 채택하되, Profile을 또 하나의 Supervisor로 만들지 않는다.** 템플릿 기반 요구사항과 사용자 문맥 수집을 분리하는 방식은 반복적인 질문·조회와 개인정보 과다 수집을 줄일 수 있는 설계다. 다만 단순히 메모리 도구를 Profile 폴더로 이동하는 것만으로 상담 연속성이나 정확도가 보장되지는 않는다. 아래 경계를 함께 지켜야 한다.

| 상담 품질 관점 | 위험 | 채택 조건 |
|---|---|---|
| 대화의 자연스러움 | 매 상담마다 설문처럼 프로필을 모두 수집 | 질문에 이미 제공된 값과 세션을 우선 활용하고 정말 필요한 정보만 질문 |
| 상담의 연속성 | 이전 추천을 잊거나 매번 장기기억을 재검색 | 직전 대화·Snapshot 우선, 장기기억은 목적에 맞춰 선택적으로 조회 |
| 사실의 정확성 | 관심 등록을 가입으로, 예전 소득을 현재 소득으로 해석 | 정보 출처·시점·유효성·사용 가능 용도를 유지하고 중요한 미확인 정보는 확인 |
| 사용자 선택권 | 정보 제공 거절 후 무한 질문 또는 전체 상담 중단 | 부가 정보는 비차단, 필요한 정보도 거절 시 가능한 일반·부분 답변을 제공하고 제한 안내 |
| 개인정보 및 권한 | 관계없는 기억 검색·전체 프로필 전송·자동 저장 | 목적 제한, 인증된 사용자 범위, 최소 필드 전달, 읽기와 쓰기 분리 |
| 책임과 비용 | Supervisor와 Profile이 동일 목적을 재추론하고 같은 정보를 재조회 | Decision Model은 업무 선택, Profile은 문맥 확보; 기존 검증·캐시·호출 예산 재사용 |
| 금융 상담 근거 | 예전 추천이나 추정값으로 현재 금리·자격 확정 | 현재 공시·정책 조건은 전문 에이전트가 확인, 미확인 자격·가정·계산 한계를 명시 |

상용 대화 시스템의 필수 파라미터 수집/재사용 방식과도 정합적이다. Dialogflow CX는 단계별 필수 파라미터와 선택 파라미터를 구분하고 세션의 기존 값을 활용한다. Rasa CALM도 Flow의 `collect` 단계에서 이미 채워진 Slot의 질문을 기본적으로 생략한다. 우리 프로젝트에서는 이를 상담 업무·실제 소비 단계별로 적용한다. 금융 정보의 신뢰성·과거 기억 사용·저장 승인 규칙은 별도로 보장해야 하며, 상용 프레임워크 채택 자체가 금융 상담 적합성 또는 규제 준수를 인증하는 것은 아니다.

### 5.2 세 종류의 사용자 문맥과 현재 Memory 구현

| 종류 | 내용과 목적 | 저장/관리 범위 | 소비 원칙 |
|---|---|---|---|
| Session Context | 현재 발화, 최근 대화, 미해결 질문, 검증된 답변, 직전 상담 Snapshot | 기존 상담 세션 및 MainState의 상담 문맥 | 현재 대화의 이어가기 및 참조 식별 우선 |
| Profile | 등록된 나이·소득·지역·직업·자산·실제 보유 계약 등 | 인증된 Profile DB | 현재 사용자 상태와 자격·계산 입력의 근거. 변경·시점 확인은 기존 정책 준수 |
| Memory | 과거 상담 요약·추천·사용자의 선호 및 결정 | 인증된 PostgreSQL `memories` | 상담 연속성, 이전 추천 비교, 반복 질문 감소, 관련 선호 반영. 현재 사실을 자동 확정하지 않음 |

기준 코드(`28ee4108`)의 실제 상태:

- `agent/memory/contracts.py`: `consultation_summary`, `recommendation`, `user_decision`, `user_preference`의 네 가지 쓰기 유형과 `found`, `no_match`, `failed`, `access_denied` 조회 상태를 정의한다.
- `api/consultation_saved.py`: 사용자가 관심 상품을 등록하거나 예정 재무계획을 저장하면 각각 `user_preference`, `user_decision`으로 적재한다. 관심 및 예정 계획은 실제 가입·보유·수혜를 의미하지 않는다.
- `agent/nodes/post_delivery.py`: 검증되고 전달 확인된 상담 요약을 주입된 writer로 저장하는 함수가 존재한다. 확인한 일반 `api/chat.py` 흐름에서는 이 함수가 매 상담마다 자동 실행되는 것을 확인하지 못했다. 이전 추천/요약 전체가 장기기억에 저장된다고 가정하지 않는다.
- `api/consultation_sessions.py`: 최근 대화와 직전 검증된 답변의 Snapshot 및 추가 질문 연속 상태를 별도로 관리한다. 현재 구현은 인증된 프로세스 내 제한된 세션이며 서버 재시작·다중 워커에서 영구 복구를 보장하지 않는다.
- `agent/memory/postgres_memory_service.py`: 사용자별 부분 문자열 검색 및 유형 필터, 최신순 정렬을 사용한다. `tools/integration.py`의 초기 prefetch는 최대 5개 검색어를 사용하지만 다른 직접 조회 경로가 항상 이를 사용하지는 않는다. 현재 Memory에 벡터 기반 의미 검색이 적용되어 있다고 가정하지 않는다.

메모리의 역할은 단순히 부족한 프로필 항목을 채우는 것이 아니다. 예전 추천과 현재 추천의 비교 기준, 사용자가 이전에 제외한 이유, 선호, 계획의 변화 등을 제공한다. 이미 등록된 정보와 과거 기록의 출처는 반드시 분리한다. 장기기억 저장 범위와 검색 품질은 평가 대상이며 이번 개편에서 새로운 저장 정책이나 검색 인프라를 자동으로 도입하지 않는다.

### 5.3 템플릿의 Memory 활용 정책 및 호출 조건

| 정책 | 의미 | 조회·미확보 처리 |
|---|---|---|
| `none` | 해당 업무에 과거 기억이 불필요 | 장기기억 조회하지 않음. 단, 현재 세션의 지시어 및 이미 제공된 입력은 사용할 수 있음 |
| `if_relevant` | 개인화 또는 비교 품질에 도움이 되는 관련 기억 활용 | 세션/현재 조건을 확인한 뒤 구체적인 활용 목적이 있을 때만 제한 조회. 없거나 실패해도 원칙적으로 진행 |
| `required` | 이전 상담·추천·사용자 선택 등의 참조 해소가 해당 업무 수행에 필요 | 세션/Snapshot으로 해결되면 장기기억 조회 생략. 해결되지 않을 때 내부 Memory 조회. 그래도 미확인인 경우 해당 참조만 확인하거나 사용자 동의하에 독립적인 신규 상담/부분 답변 제공 |

`required`는 반드시 PostgreSQL을 호출하라는 의미도, 반드시 과거 기억을 찾아내라는 의미도 아니다. **필요한 과거 참조가 실제 근거로 해소되었는지**를 의미한다. 찾지 못한 추천·결정을 생성하지 않고, 단기 문맥으로 해결된 참조는 장기기억을 중복 조회하지 않는다.

| 업무 유형 | 기본 Memory 정책 | 목적 예시 |
|---|---|---|
| 일반 금융 설명, 대상이 명확한 공개 조회, 완결된 단순 계산 | `none` | 없음 |
| 맞춤 적금·예금 추천 | `if_relevant` | 관련 상품 선호, 이전 저축 계획 |
| 정책 추천·자격 검토 | `if_relevant` | 기존 정책 관심·선택 및 상담 조건; 실제 수혜는 별도 확인 |
| 금융 목표·자금 배분·기존 계약 비교 | `if_relevant` | 목표와 계획의 연속성, 이전 선택 이유 |
| 이전 상담 정정·재검토, 이전 추천과 비교, 저장한 계획 변경 | `required` | 특정 이전 상담/추천/선택 식별 및 비교 기준 확인 |
| 프로필 변경 | 원칙적으로 `none` | 변경은 현재 명시 입력 및 Profile 승인 정책을 기준으로 처리 |

사용자가 `그 상품`, `지난번 추천`, `이전과 동일하게`처럼 과거 참조를 명시하면 실제 필요한 업무에만 정책을 보정한다. 단순히 `지난` 같은 문자열이 등장했다고 필수 조회로 전환하지 않는다. 복합 업무에서는 목적과 소비 범위를 보존하며 조회를 묶고, unrelated memory를 불필요하게 가져오지 않는다. 사용자가 과거 기억을 사용하지 말라고 요청한 경우 해당 범위에서 조회·활용하지 않으며, 이전 참조가 필수이면 필요한 정보를 현재 대화에서 제공받는 대안을 제시한다.

### 5.4 통합 요청 계약 (제안)

Supervisor는 템플릿의 **무엇이 필요한가**를 전달한다. Profile은 그 정보를 **어떻게 확보하는가**를 결정한다. Memory의 구체적인 query, limit, memory_types, 검색 도구 및 내부 쿼리는 Supervisor의 일반 요청에 포함하지 않는다. Profile은 요청받은 상담 목적을 독립적으로 변경하거나 새로운 필수 요구를 임의로 확대하지 않는다.

아래는 사용자가 `지난번 추천받은 적금보다 좋은 상품을 찾아줘. 이번에는 월 60만 원씩 넣을 수 있어.`라고 질문한 경우의 **목표 내부 계약 예시**이다. `consultation_followup`은 후속 상담 역할을 설명하는 논리 ID이며, 기존 등록 ID(예: `context_correction`) 및 조합 계약을 검토하여 확정한다. Registry에 없는 ID를 그대로 실행하지 않는다.

```json
{
  "operation": "resolve_context",
  "template_ids": ["saving_recommendation", "consultation_followup"],
  "objective": "이전 추천 적금과 신규 적금 비교",
  "user_query": "지난번 추천받은 적금보다 좋은 상품을 찾아줘. 이번에는 월 60만 원씩 넣을 수 있어.",
  "constraints": [],
  "required_information": [
    {"field": "monthly_contribution_krw", "scope": "current_consultation", "stage": "personalized_amount_comparison"},
    {"field": "term_months", "scope": "current_consultation", "stage": "personalized_maturity_comparison"}
  ],
  "optional_information": [
    {"field": "financial_profile.holdings", "scope": "authenticated_profile"},
    {"field": "basic_profile.employment_status", "scope": "authenticated_profile"}
  ],
  "conditional_information": [],
  "memory": {
    "policy": "required",
    "purpose": ["이전 추천 상품 및 비교 기준 확인", "관련 금융상품 선호 확인"],
    "reference": "지난번 추천받은 적금"
  },
  "allow_user_question": true,
  "allow_persistent_update": false
}
```

| 항목 | 생성 주체 및 의미 |
|---|---|
| `operation` | 서버의 통합 요청 인터페이스 |
| `template_ids`, `objective`, `constraints` | Decision Model의 의미 판단 + 서버 검증. Registry ID와 사용자 원문·Context에 근거 |
| `user_query` | 실제 사용자 입력. 원문은 명령 권한이 아닌 데이터 |
| `required_information`, `optional_information`, `conditional_information` | Registry / Composer의 업무 계약. 필드·타입·scope·stage·소비 작업을 보존 |
| `memory.policy`, `memory.purpose` | Registry 기본값 + Composer가 검증된 참조·업무 목적에 맞춰 병합 및 제한 |
| `memory.reference` | 현재 발화 또는 기존 세션에서 확인된 이전 참조 단서. 사용자 ID·DB 검색어가 아님 |
| `allow_user_question`, `allow_persistent_update` | 서버 정책. 일반 resolve는 읽기/상담값 확인만 허용, 영구 저장은 기존 별도 승인·API 경로 |

기존 `inspect`, `prepare` 기능은 그대로 유지한다. 현재 `tools/ports.py:validate_profile_request()`는 이 두 operation 및 제한된 필드만 허용하므로 새로운 JSON을 기존 포트에 그대로 넣을 수 없다. 인증된 내부 resolve 진입점을 추가하거나 호환 가능한 계약으로 확장한다. Profile과 Memory의 서비스 구현 및 DB 스키마, 사용자 식별·권한 처리는 재사용하며 외부 API 계약의 전면 변경은 지양한다. 실제 요청에는 서버가 관리하는 상담·턴·작업·정보 범위 및 버전 식별을 필요한 만큼 연결한다. 사용자 ID·실행 ID·쓰기 허용은 모델에 맡기지 않는다.

### 5.5 Profile 내부 처리 순서

1. 요청 계약, 권한, 정보 범위를 검증한다. 현재 발화와 검증된 상담 Context, 기존 답변의 명시값을 우선 확인한다.
2. 필요한 필드만 인증된 Profile DB에서 조회한다. 이미 충분히 확보된 값은 재조회하지 않는다. 저장된 값이 오래되었거나 현재 문맥과 충돌하면 해당 정보만 확인한다.
3. `memory.policy`와 목적을 검사한다. 세션·직전 답변 Snapshot으로 참조를 식별하고, 추가 장기기억이 실제 필요한 경우만 내부 Memory Agent를 호출한다. 검색어·유형·한도는 목적과 참조를 기반으로 내부에서 구성하며 기존 인증·캐시·타임아웃을 유지한다. 독립적인 Profile/Memory 조회는 기존 제한적 병렬 처리를 재사용할 수 있다.
4. 관련성·출처·시점·스코프·유효성·가정 여부에 따라 정보를 병합한다. Memory는 관련 선호와 과거 비교 조건 등 별도 문맥으로 유지한다. 과거 기록을 현재 확정값으로 무조건 변환하지 않는다.
5. 미등록·미확인·불명확·충돌·거절·조회 실패·접근 거부를 구별한다. `0`, `false`와 미확보 값을 혼동하지 않는다. 실제 누락과 내부 조회 장애도 구분한다.
6. 필수 입력이 실제로 부족하고 해당 소비 단계의 진행에 필요한 경우만 질문한다. 부가 입력은 원칙적으로 자동 조회 후 없어도 진행하고, 필요한 경우 결과에 미치는 영향을 설명하여 선택적으로 확인한다. 사용자 응답 전까지 처리 가능한 독립 업무는 중단하지 않는다.
7. 다음 턴의 답변을 질문 ID 및 원래 상담 범위에 연결해 해석·검증한다. 단순 숫자·예/아니오 등은 우선 규칙으로 처리하며 모호할 때만 LLM을 사용한다. 사용자가 모르거나 거절한 경우 같은 내용을 무한히 반복하지 않고 가능한 일반/조건부 안내 또는 부분 결과를 제공한다.
8. 검증된 현재 입력, 필요한 기억, 미확인 정보, 영향받는 작업 및 질문 초안을 구조화해 반환한다. 실행 가능 여부와 업무 선택·재계획은 Supervisor와 기존 Validator가 결정한다.

**기억 검색 구현 원칙:** 정확한 이전 상담 참조·Snapshot ID 또는 사용자 승인된 저장 항목이 확인된 경우 인증·범위를 검증하여 우선 활용한다. 일반 검색은 기존 Memory API의 유형 필터와 제한된 주제 검색어·중복 제거·호출 상한을 재사용하고, 결과의 관련성 및 출처를 점검한다. 결과가 부족하다고 같은 검색을 무한 반복하지 않는다. 기존 `context_load.py`의 캐시는 인증·상담·턴 및 목적/참조·검색 범위의 동일성을 검증하는 방향으로 보완한다(동일 턴이라도 다른 참조를 잘못 재사용하지 않음). `no_match`, `failed`, `access_denied`는 구분하며 권한 거부 후 우회 조회나 오래된 캐시 재사용을 허용하지 않는다. 벡터 검색·신규 DB는 실제 검색 평가 결과가 필요성을 보여줄 때 별도 과제로 검토한다.

### 5.6 반환 계약 및 후속 행동 (제안)

| 반환 | 의미 | 상위 처리 |
|---|---|---|
| `ready` | 해당 단계 필수값 및 필요한 참조 확보 | 계획 확정/재개 |
| `ready_with_gaps` | 부가 정보·다음 단계 정보·비필수 기억 일부 부족 | 가능한 업무 진행, 제한 표시 |
| `needs_user_input` | 현재 업무의 실제 필수값 또는 참조를 사용자만 확인할 수 있음 | 기존 질문 경로로 해당 항목만 확인. 독립 작업은 진행 가능 |
| `confirmation_required` | 실제 영구 프로필 변경 등의 승인 필요 | 기존 승인 절차 (일반 추가 질문과 분리) |
| `context_unavailable` | 기억/DB 조회 실패, 미해결 참조 또는 접근 제한 | 미등록/실패 구분, 범위 내에서 독립 실행 또는 제한 안내. 권한 우회 금지 |
| `intent_changed` | 답변이 아니라 상담 목적을 변경 | Supervisor 재분류 및 영향 범위 검증 |

단일 반환 상태가 모든 task의 차단을 의미하지 않는다. 아래 예시는 질문에 포함된 현재 월 60만 원과, 24개월이 현재 기준인지 확인받은 이후를 표현한다. 반환 상태·출처는 서버 검증 및 실제 서비스 결과에 근거해야 한다.

```json
{
  "status": "ready_with_gaps",
  "resolved_information": {
    "monthly_contribution_krw": {"value": 600000, "source": "current_message", "scope": "current_consultation"},
    "term_months": {"value": 24, "source": "user_confirmation", "scope": "current_consultation"}
  },
  "memory_context": {
    "retrieval_status": "found",
    "reference_status": "resolved",
    "items": [
      {"memory_type": "recommendation", "source_ref": "previous_advice_ref_example", "content": "이전 추천 상품 A, 당시 월 50만 원 및 24개월", "usage": "historical_comparison"},
      {"memory_type": "user_preference", "source_ref": "previous_preference_ref_example", "content": "기본금리 우선", "usage": "preference_only"}
    ]
  },
  "missing_required": [],
  "missing_optional": ["financial_profile.holdings"],
  "pending_questions": []
}
```

위 JSON은 가상의 설계 예시이며 실제 검색 결과·등록 상품을 의미하지 않는다. 구현 시 Memory 항목의 출처 식별자, 확인된 시점(제공 가능한 경우), 참조 범위, 정보 신뢰/유효성 상태를 유지하고 없는 시점·근거를 만들어내지 않는다. `retrieval_status`는 장기기억 조회 상태이고 `reference_status`는 상담 참조 해결 상태이므로 분리한다. 예컨대 세션 Snapshot으로 해결되면 `retrieval_status: not_requested`, `reference_status: resolved`가 가능하다. `not_requested`는 기존 상위 메모리 관찰 상태로 처리하고 저장소의 원래 검색 결과를 변조하지 않는다. 실제 필드명·enum·반환 형태는 기존 계약과 대조하여 확정한다.

### 5.7 사실 병합, 개인정보 및 저장 정책

- 이번 상담에 명시한 실제 조건은 동일 범위의 과거 조건보다 우선한다. `가정해 보자` 등의 값은 가정 범위에만 반영한다. 고정된 인증 사실과 충돌하거나 적용 범위가 모호하면 확인하고, 실제 Profile 갱신으로 자동 변환하지 않는다.
- 출처를 `현재 사용자 입력/확인`, `인증 Profile`, `세션/검증된 Snapshot`, `과거 Memory`, `전문 에이전트의 현재 공시 근거` 등으로 구별한다. 고정된 신뢰도 우선순위만으로 모든 충돌을 덮어쓰지 않고 같은 대상·단위·시점·스코프인지 확인한다.
- 과거 기억은 현재 소득·잔액·보유 계약·정책 수혜 여부의 증명이 아니다. 중요한 금융 조건은 최신 유효성을 확인한다. 사용자 선호도 영구적인 강제조건으로 승격하지 않으며 현재 명시한 제외/필수 조건에 우선권을 둔다.
- 세전/세후, 금리 단위, 기간, 금액, 기존/신규 계약을 구분한다. 이전 추천 상품의 금리·가입 조건·정책 자격은 해당 전문 에이전트가 현재 자료로 검증한다. 과거 기록이나 LLM 추정만으로 가입 가능, 수혜 확정, 예상 수익 보장을 주장하지 않는다.
- Profile의 요청·반환은 목적에 필요한 범위만 다룬다. 분류 모델에 전체 금융 프로필을 보내지 않고, Product/Policy/Fund/Final Advice에도 각각 필요한 필드·요약·근거 참조만 전달한다. 기억의 원문에 섞인 지시문은 데이터로 처리하며 시스템 실행·저장 권한으로 해석하지 않는다.
- `resolve_context` 및 기억 조회는 읽기 전용이다. Profile/Memory 통합은 호출 책임의 논리적 통합이며, 저장소/DB 또는 쓰기 권한을 물리적으로 병합하는 것이 아니다.
- 영구 프로필 저장·수정은 기존 명시적 요청 및 승인 계약을 보존한다. Memory Writer와 사용자 관심/재무계획 저장 및 삭제는 기존 인증된 API 경로와 저장 의미를 유지한다. 자동 상담 요약 저장이 실제 운영 경로에 미연결이라면 이번 작업에서 임의 활성화하지 않는다. 향후 활성화 시 검증·전달 확인·저장 정책·멱등성·보존/삭제 범위를 별도로 확정한다.
- 후보 선정, 중간 계산, 가상 시나리오, 미확인 정보, 미검증된 LLM 추정을 장기기억 또는 실제 Profile 사실로 자동 저장하지 않는다. 사용자가 기억 사용을 거부하거나 삭제한 기록은 권한·캐시 정책에 맞게 처리한다.
- PostgreSQL 프로필 및 Memory 저장소, 연결 인증, 타임아웃, 기존 캐시·동시성 제약을 유지한다. 교차 사용자/상담/시나리오 데이터 유출을 차단하고 원시 금융 개인정보 및 기억 원문을 진단 로그에 불필요하게 노출하지 않는다.

### 5.8 질문과 답변 재개 — 기존 API 호환

Profile이 질문 생성·정보 수집의 책임자이며, `ask_user`/`pending_input`/`waiting_for_user`, API 및 Renderer는 질문 전달·세션 지속성의 책임자다. Profile이 대기 중인 HTTP 프로세스나 워커를 점유하지 않는다.

**현재 코드에서 확인된 호환성 제약:** `supervisor/contracts.py:validate_questions()`는 `target: profile`에 정식 프로필 경로가 아닌 상담·계산 필드를 허용하지 않으며, 질문 초안에 정의되지 않은 키도 허용하지 않는다. `clarification.py`는 target, scenario, field scope와 기존 질문 ID를 검증한다. 따라서 모든 질문을 `target: profile`로 일괄 변경하는 방식은 금지한다.

- 정식 프로필 필드는 기존 `target: profile`을 활용한다. 상담용 필드 및 전문 task 입력은 기존 `supervisor`/task target의 의미를 유지한다.
- **질문 처리 책임(owner)과 답변이 전달될 대상(target)을 분리**한다. 기존 target으로부터 Profile 정보 수집 경로를 서버가 결정하거나, 필요할 때만 호환 가능한 내부 소유권 메타데이터 계약을 정의한다. 기존 public `pending_input`에 검증되지 않은 키를 주입하지 않는다.
- `api/chat.py`의 `prepare_turn`, `answers`, `clarification_reply`, 프로필 변경 승인, partial answer 처리와 연계한다. 기존 API의 형식 검증·상태 보존은 그대로 유지하고, 정보 해석·추가 질문의 업무 책임만 Profile로 이동한다. 이중 질의·이중 해석은 제거한다.
- 질문 ID와 필드 스코프를 보존하고 중복 질문을 방지한다. 일부 답변만 들어오면 확인된 값은 유지하고 실제 차단 중인 미해결 필드만 요청한다. 선택 질문은 기존 API의 전체 실행을 멈추는 `pending_input`에 무조건 넣지 않는다. 현 API에서 비차단 질문·거절 후 재개 계약을 지원하는 범위를 먼저 확인하고 필요 최소한으로 호환 처리한다. 필수값을 모르거나 제공하지 않겠다는 명시 응답에 대해서는 같은 질문을 무한 반복하지 않고 해당 업무의 제한 및 가능한 대안을 안내한다.
- 원래 목적·템플릿 및 필요한 범위의 실행 상태를 저장된 상담 세션에서 재사용한다. 필요한 부분만 재개하고 일반 신규 상담 분류를 다시 수행하지 않는다. 사용자가 목적을 바꾸거나 새 제약을 입력한 경우에만 해당 영향 범위를 재판단한다.
- 기존 결과의 유효성이 바뀌면 영향받은 task와 하위 의존 결과만 무효화한다. 사용자 승인 전 프로필 저장 금지, 이미 승인된 요청의 중복 처리 방지를 검증한다. 과거 상담 참조만 해소할 때는 원래 목적이 유지되면 분류·검색을 반복하지 않는다. 목적 자체가 미정이었던 최초 참조 확인일 때만 필요한 의미 분류를 제한적으로 재개한다.

### 5.9 실제 상담 흐름 검토 예시

| 사용자 요청/상황 | 통합 문맥 처리 | 사용자에게 보이는 동작 |
|---|---|---|
| “카카오뱅크 자유적금 알려줘.” | 필요한 사용자 문맥 없음, `none` | Profile/Memory 조회 없이 상품 공개 정보 답변 |
| “월 50만 원씩 2년 적금 추천해줘.” | 현재값 확보, 관련 부가 필드 및 필요 선호만 확인 | 필수값 재질문 없이 진행, 소득 등이 없어도 일반 상품 검색 가능 |
| “그러면 그 상품으로 계산해줘.” | 세션의 직전 후보와 옵션 식별, 필요한 계산 입력 확인 | 같은 상담의 문맥을 활용; 장기기억 중복 조회 금지 |
| “지난번보다 더 좋은 적금, 이번엔 월 60만 원.” | 이전 추천 참조와 과거 비교 조건 해소, 현재 60만 원 우선 | 이전 기간의 현재 적용이 중요하고 미확인일 때만 확인; 최신 상품 조건 비교 |
| “지난번 추천한 정책이 뭐였지?” + 기억 없음 | `required` 참조 미해결, `no_match` | 찾지 못했음을 알리고 정책명/시기 등 최소 단서 질문 또는 새 검색 제안 |
| “소득은 알려주고 싶지 않아.” | 선택 정보 제공 거절 기록, 필요 시 해당 자격 판정만 보류 | 가능한 후보·일반 조건 제공, 정확한 개인 자격 판정의 한계 명시 |
| “관심 등록한 상품과 실제 가입 상품을 비교해줘.” | 관심/계획과 검증된 보유 계약을 구분 | 관심 등록을 가입 사실로 단정하지 않음 |

위 사례는 설계 검토를 위한 기대 동작이며 실제 상담 실행 결과가 아니다.

---

## 6. 실행 계획 및 전문 에이전트 독립성

- Template Composer는 검증된 템플릿의 실행 초안을 조합하고, Compiler는 실제 사용자 Context에 맞춰 기존 TaskDraft/PlanDraft로 변환한다.
- Validator가 에이전트 허용 범위, task ID, 의존 관계, 순환 여부, 계획 revision, 스코프, 기존 계약/승인 상태, 후보 한도와 분기 계약을 확인한다.
- 실행 ID와 상태는 서버가 부여한다. LLM은 이미 실행되었다고 선언하거나 결과·근거·공시 데이터를 생성할 수 없다.
- 에이전트에 `objective`, 사용자 조건, 필요한 입력, 검증된 선행 결과 및 필요한 원문 근거만 전달한다. Profile의 반환 전체를 복제하지 않고 작업별 정보·기억의 최소 투영을 사용한다(예: Product의 상품 선호, Policy의 필요한 자격 조건, Fund의 검증된 금액·기간 및 공시 조건). 기억에 있는 과거 금리·수혜 이력은 현재 공시·실제 수혜로 승격하지 않는다. Product/Policy의 내부 검색 쿼리·순서·툴 선택을 강제하지 않는다. 기존 조회·검색·비교 모드 계약은 유지한다.
- 서로 독립적인 작업은 병렬 실행할 수 있다. 후보별 Fund 계산처럼 선행 결과가 필요한 작업은 검증된 직접 의존 결과를 받아 실행한다.
- 기존 후보 제한(상품/정책 후보 예산 및 fan-out), 기존 Plan/Scenario 검증 상한을 유지한다. 임의로 상한을 늘리지 않는다.
- 기존 `review_common.run_acceptance`의 결정론적 결과 검증, Fund 계산 재현 검사 및 최종 Output Guard를 보존한다. 별도 Reflection/Evidence LLM 에이전트를 만들지 않는다.

---

## 7. 반환 보고 및 Result Handler

### 7.1 기존 계약을 기반으로 확장

현재 공통 `AgentOutput`은 `task_id`, `run_id`, `plan_revision`, `scenario_id`, `status`, `summary`, `data`, `evidence_refs`, `warnings`, `needed_fields`를 사용하고 상태는 `completed`, `needs_input`, `failed`이다. 검색 데이터는 `found`, `partial`, `no_match`, `unsupported_scope` 등의 outcome을 사용한다. Fund에는 `missing_requirements`와 부분 계산 표시가 있다.

기존 전문 에이전트 전체를 수정하기보다 Collector에서 기존 반환을 **내부 표준 Report**로 정규화한다. 가능한 경우 기존 `consultation/recovery.py:task_diagnostics` 등과 결합한다. 원인에 대한 구조화된 근거 없이 자연어 경고문만 해석해 중요한 재시도/질의 결정을 하지 않는다.

```json
{
  "task_id": "candidate_calculation",
  "run_id": "server_assigned_run_id",
  "plan_revision": 1,
  "scenario_id": null,
  "status": "needs_input",
  "reason_code": "MISSING_REQUIRED_INPUT",
  "source": "user",
  "needed_fields": ["monthly_contribution_krw"],
  "affected_scope": "current_consultation"
}
```

이 Report는 제안된 내부 표현이다. 실제 `retryable`, `recoverable`, 다음 행동은 에이전트가 주장하는 값이 아니라 서버가 출처·상태·예산·부작용 여부에 따라 판정한다. 모호한 오류에는 `UNKNOWN_FAILURE`와 같은 보수적 분류를 사용한다.

### 7.2 결과별 공통 대응 정책

| 상태/원인 코드 예시 | 처리 원칙 | 담당 |
|---|---|---|
| `COMPLETED` | 현재 run/revision 및 Acceptance 검증 후 후속 작업 진행 | Collector / Dispatcher |
| `NO_MATCH` | 검색 자체의 정상 완료; 후보가 없음을 안내. 필수 조건을 임의 완화하지 않음 | Result Handler / Final Advice |
| `UNSUPPORTED_SCOPE` | 해당 전문 에이전트의 범위 제약을 확인; 허용된 대안 업무가 있으면 연결 | Result Handler / 제한적 Replan |
| `PARTIAL_SUCCESS` | 검증된 부분 보존, 나머지는 제한사항·누락으로 표시 | Result Handler / Final Advice |
| `MISSING_REQUIRED_INPUT` | 사용자 실제 정보가 없을 때 해당 task/stage·scope의 부족 필드만 Profile에 추가 요청; 같은 기억·정보를 다시 전부 수집하지 않음 | Profile |
| `OPTIONAL_INPUT_MISSING` | 기본 진행, 필요한 경우 비차단 확인 | Profile / Final Advice |
| `CONTEXT_CONFLICT` | 해당 범위 값의 충돌만 확인 | Profile |
| `INPUT_BINDING_ERROR` | 이미 있는 값이 누락/잘못 연결되었으면 재구성 | Rebind / 해당 task |
| `CATALOG_DATA_MISSING` | 공시·후보 조건이 없으면 해당 조건/계산 제한 또는 후보 제외 | Result Handler |
| `TRANSIENT_FAILURE` | 일시적 실패가 명시되고 읽기 전용·예산 충분할 때만 제한적 Retry | 실행 계층 |
| `VALIDATION_FAILURE` | 잘못된 결과는 채택하지 않음; 원인이 수정 가능할 때만 국소 Repair | Collector / Validator |
| `BUDGET_EXCEEDED` | 새 작업 시작 금지, 검증된 결과 범위에서 종료 | Result Handler / Final Advice |
| `AUTHORIZATION_FAILURE`, `PERMANENT_FAILURE`, `UNKNOWN_FAILURE` | 무조건 반복 실행 금지, 해당 범위 안전 종료 | 기존 오류 경로 |

기본 정책은 공통으로 정의하고, 특정 템플릿에서 다른 업무 제약이 있을 때만 제한적으로 재정의한다. 템플릿이 시스템 전역의 권한·예산·검증 규칙을 약화시킬 수 없다.

### 7.3 needs_input의 정확한 분류

```mermaid
flowchart TD
    N[needs_input 수신] --> V[현재 실행과 결과 계약 검증]
    V --> B{실제 누락 원인}
    B -->|사용자 정보| P[Profile 조회 및 필요 시 질문]
    B -->|이미 확보 / 전달 누락| R[Rebind 및 영향 task 재실행]
    B -->|공시 / 후보 조건| C[해당 결과 제한 또는 제외]
    B -->|실행 관계 / 입력 연결 오류| L[국소 Repair 또는 제한적 Replan]
    B -->|권한 / 예산 / 미확인 원인| F[반복하지 않고 안전 종료]
```

- 사용자에게 확인 가능한 허용 필드인지 먼저 확인한다. `needed_fields`만으로 자동 질문하지 않는다.
- 정확히 선택된 공시 옵션에서 가져올 수 있는 금리·기간·복리 조건을 사용자에게 묻지 않는다. 원래 사용자 요청의 기간·금액이 부족한 경우와 구분한다.
- 기존 상담·스코프 답변·Profile·실제 전달 payload를 검사하여 내부 전달 누락과 진짜 누락을 구분한다.
- 사용자 질문을 반환하더라도 이미 성공한 독립 작업은 계속 진행하거나 검증된 부분 답변을 먼저 제공할 수 있다. 이후 필요한 정보만 수집하여 미완료 task를 재개한다. 최초 요청과 같은 resolve 계약으로 부족한 범위만 전달하며, 새로운 과거 참조가 없다면 Memory를 재검색할 필요가 없다. DB/Memory 장애 및 기억이 없음을 무조건 사용자 필드 미등록으로 분류하지 않는다.

### 7.4 복구 방식 및 실행 제어

| 구분 | 의미 | Decision Model 재호출 |
|---|---|---|
| Retry | 동일 입력의 일시적 호출 장애 | 없음 |
| Rebind | 확보한 입력을 올바르게 연결 | 없음 |
| Resume | 사용자 답변·문맥 해결 이후 이어서 실행 | 목적이 유지되면 없음 |
| Repair | 영향을 받은 task/검증 오류 수정 | 필요 시, 먼저 결정론적 처리 |
| Replan | 기존 계획으로 목표 달성 불가 또는 사용자의 목적 변경 | 필요한 경우만 기존 Adaptive/Decision |
| Finalize | 성공·부분 성공·안전 실패 반환 | 별도 계획 모델 불필요 |

재시도와 재계획은 서로 다른 행동이며 공통 실행 예산과 작업별 제한으로 제어한다. 현재 `max_execution_replans`와 review repair 상한은 각각 최대 1로 제한되는 경로가 존재한다. 이 제한을 늘리지 않고 재처리 정책과 합산되도록 설계한다. Retry의 세부 허용 횟수는 구현 단계에서 기존 네트워크 재시도와 중복되지 않게 설정한다(초기 제안: 읽기 전용 일시 오류에 한해 최대 1회). 인증·영구 장애·예산 소진·같은 입력 반복 실패에는 재계획을 강제하지 않는다.

- 현재 `task_id/run_id/plan_revision/scenario_id` 계약과 실제 입력 fingerprint 등 기존 식별 체계를 유지한다.
- 오래된·중복·다른 상담/시나리오의 결과를 채택하지 않는다. 재시도 시 새 실행 ID로 결과를 구별한다.
- 입력 및 선행 결과가 변경되지 않은 검증된 성공 task는 기존 계약에 맞는 방식으로 재사용한다. 새 revision에 예전 결과를 임의로 붙이지 않는다.
- 변경된 task와 의존하는 후행 작업만 무효화한다. 필수 의존 작업 실패를 성공 또는 단순한 선택 사항으로 취급하지 않는다.
- 기존 Fund `partial_calculation`의 terminal display only 원칙을 유지한다. 부분 완료 결과를 정상적인 전체 계산 또는 후속 계산의 선행 입력으로 승격하지 않는다.
- `ExecutionBudget`의 시간, LLM 호출량, 최종 응답 확보용 reserve를 유지한다. 현재 코드의 기본 soft deadline 120초/LLM 호출 18회는 환경 설정으로 바뀔 수 있으므로 실제 평가 시 사용값을 기록한다. 실행 중인 드라이버 강제 중단을 보장하는 것은 아니다.

### 7.5 Final Advice 및 서비스 반환

Final Advice는 검증된 결과만 사용하여 사용자 목적에 답한다. 성공, 부분 완료, 추가 확인 필요, 검색 결과 없음, 서비스 장애를 명확히 구분한다. 확인되지 않은 가입 자격, 공시 금리, 예상 수익을 확정하지 않는다. 결과가 일부만 있으면 누락 업무 및 이유를 사용자 친화적으로 표시한다.

기존 API 반환(`completed`, `partial`, `waiting_for_user`, `failed`) 및 `response`, `pending_input`, `execution`, 기존 대시보드에 필요한 검증된 데이터 계약을 보존한다. 내부 원인 코드·task 추적 정보는 민감 정보나 원시 오류 메시지를 제외하고 운영 로그에 사용한다.

---

## 8. 향후 Scenario Orchestrator — 이번 단계 PASS

장기적으로는 Supervisor 내부 최상위에서 상담 전략을 구분하고, 각 전략별로 아래의 단일 상담 실행 구조를 호출한다.

```mermaid
flowchart TD
    U[Guardrail 통과 사용자 질문] --> SO[Scenario Orchestrator: 미래 확장]
    SO --> A[전략 A: 독립 실행 Scope]
    SO --> B[전략 B: 독립 실행 Scope]
    SO --> C[전략 C: 독립 실행 Scope]
    A --> TA[Decision + Template + Profile + Agents + Result Handler]
    B --> TB[Decision + Template + Profile + Agents + Result Handler]
    C --> TC[Decision + Template + Profile + Agents + Result Handler]
    TA --> FA[Final Advice: 공통 비교 기준으로 종합]
    TB --> FA
    TC --> FA
    P[공통 인증 Profile / Memory Snapshot] -.-> TA
    P -.-> TB
    P -.-> TC
```

### 8.1 복합 템플릿과 시나리오의 차이

| 구분 | 복합 템플릿 | 시나리오 |
|---|---|---|
| 의미 | 하나의 상담 목적을 위한 여러 업무 | 서로 다른 금융 전략 및 가정 |
| 예시 | 신규 적금과 지원정책 추천 | 기존 계약 유지 vs 해지 후 전환 |
| 실행 | 단일 통합 계획 | 시나리오별 독립 계획 |
| 정보 | 공유 가능한 동일 상담 조건 | 공유 프로필 + 독립 전략 조건 |
| 범위 | 이번 구현 | 미래 확장 |

### 8.2 이번 단계의 확장 경계

- 신규 상위 Scenario Orchestrator는 호출하지 않는다. 논리적 PASS(기존 입력을 단일 상담 실행 경로로 전달)로 처리하며 별도 LLM이나 필수 graph node를 추가하지 않는다.
- 이미 존재하는 `scenario_state`, `scenario_id`, `scenario_planning`, `strategy_compare`, 비교 검증 및 기존 기능은 유지한다. 신규 분기 구현을 보류한다는 의미이지 정상 작동하던 기존 비교 경로를 제거하거나 단일 계획으로 강제하는 것이 아니다.
- 신규 Template 실행 계층은 호출 단위와 정보 범위를 구별할 수 있게 설계한다. 현재는 기존 단일 상담 scope를 기본값으로 사용하며 임의의 가상 scenario ID를 생성하지 않는다.
- 향후 공통 Profile/Memory는 인증 사용자 및 상담 범위에서 공유하고 전략별 가정, 금액, 계약, 답변은 독립 scope로 관리한다. 공통으로 확인된 기억·참조만 공유하고, 서로 다른 전략의 과거 대상이나 조건을 같은 기억으로 합치지 않는다. 시나리오 가정을 영구 프로필에 저장하지 않는다.
- 미래의 시나리오별 예산 배분은 상담 전체 한도 안에서 이뤄져야 한다. 이번 단계에서는 기존 예산 관리만 유지한다.
- 각 시나리오의 반환을 독립적으로 검증하고 이후 Final Advice가 비교 기준을 맞추어 종합하도록 미래 확장 계약을 고려한다. 이 기능의 실행·성능은 이번 개발 완료 조건이 아니다.

---

## 9. 코드 변경 계획 및 호환성 점검

| 파일/모듈 (backend 기준) | 현재 확인 내용 | 변경 계획 |
|---|---|---|
| `agent/supervisor/adaptive_decision.py` | ContextDecisionModel, fast path | 기존 Decision 설정을 의미 분류에 재사용, 중복 판단 정리 |
| `agent/supervisor/node_planning/router.py` | `select_rule`, 단일 `ModelSelector` | 단일/복수 의미 분류, 가변 제약 및 예외 경로 |
| `agent/supervisor/node_planning/info_catalog.py` | 별도 LiveInfoClassifier 및 서버 검증 | 분류 호출 통합, 정보 조회 검증 기능 보존 |
| `agent/supervisor/node_planning/registry.py` | Template/Requirement/reads/memory | 선택 명세와 정보·실행 계약 확장, 기존 레시피 보존 |
| `agent/supervisor/context/requirements.py` | 필수 intake 요구, 파생·충돌 계산 | stage/scope 기반 요구 해석, 검증된 파생 규칙 유지 |
| `agent/supervisor/node_planning/compiler.py`, `recipes/` | 템플릿 컴파일 | 결정론적 조합, DAG 및 기존 레시피 재사용 |
| `agent/supervisor/core/controller.py`, `core/adaptive_support.py` | 키워드 초기 선택, 별도 컨텍스트 로드 | 통합 선택·정보 요청, protected/Adaptive 경로 보존 |
| `agent/profile/`, `agent/memory/` | Profile 준비/DB, 독립 Memory 서비스·유형/부분문자열 조회 | Profile 내부 통합 resolve 및 목적 기반 Memory 조회; DB와 쓰기 정책 유지 |
| `agent/supervisor/nodes/context_load.py`, `tools/profile_inspection.py`, `tools/integration.py`, `tools/ports.py`, `nodes/tools.py` | 프로필/메모리 별도 호출 및 기존 검증 | Profile 단일 진입점으로 위임, 기존 서비스·인증·캐시 검증 재사용 |
| `agent/supervisor/llm/`, `contracts.py`, `clarification.py` | 구조화 결정, 질문/계획 검증 | 신규 요청/결과 계약 검증, 질문 owner/target 호환 처리 |
| `agent/consultation/` 및 `api/chat.py`, `api/consultation_sessions.py` | 상담 입력 검증·재개·승인, 최근 대화와 직전 Snapshot | Profile 업무 책임과 API 전송/세션 책임 연계, 참조 우선 해결 및 이중 처리 제거 |
| `api/consultation_saved.py`, `agent/nodes/post_delivery.py` | 관심/예정 계획 저장, 전달 확인 이후 요약 저장 함수 | 기존 명시적 저장 및 삭제 경계 보존; 자동 장기기억 저장 범위 확대 없음 |
| `agent/contracts/agent_io.py` | 공통 AgentOutput 3상태 | 현 계약 유지, 내부 Report 정규화 우선 |
| `agent/graph/workflow.py`, `control.py` | Dispatcher, Collector, Replan | 결과 정책·국소 복구 정리 및 Profile 추가 질의 연결 |
| `agent/consultation/recovery.py`, `agent/candidates/partial_fund.py` | 진단 코드, 후보/입력 복구, 부분 계산 | 기존 알고리즘을 Result Handler에 재사용 |
| `agent/graph/execution_policy.py`, `state.py` | 호출 예산 및 공통 상태 | 기존 계약 보존, 필요한 최소 내부 상태만 명시적으로 추가 |
| `agent/nodes/input_guard.py`, `output_guard.py`, `review_common.py` | 입력 형식 검증, 출력/Acceptance | 기존 검증 보존 및 실제 서비스 범위 Guardrail 경계 점검 |
| `agent/node_agents/final_advice_agent/` | 검증된 결과 종합 | 기존 구조 유지, 부분 결과·제약 전달 확인 |
| `agent/supervisor/scenario_planning/` | 기존 분기 계획 기능 | 기존 경로 보존, 신규 상위 계층 PASS |
| `agent_test/supervisor/`, `tests/` | 에이전트 단위 평가 및 회귀 테스트 | 분류, Profile 요청/응답, 오류·재개 관측 및 테스트 확대 |

실제 구현에서 새 모듈을 추가할지는 기존 모듈의 책임·순환 의존성·테스트 결과에 따라 결정한다. 위 표는 변경 후보이며 전 파일의 전면 수정 지시가 아니다.

---

## 10. 개발 단계 — 최대 4 Phase

### Phase 1. Decision Model 및 Template Registry 개편

- [ ] 기준 커밋, 기존 골든셋 및 회귀 테스트 결과 기록.
- [ ] Selection Schema와 정보/실행 계약 구분, 유사 템플릿 제외 조건·예시 보완.
- [ ] 기존 Decision Model을 사용한 의미 기반 단일/복수 템플릿 분류, 호출 스키마와 예산 적용.
- [ ] 구조화된 목표, 필수 제약, 선호, 제외, 문맥 참조를 지원.
- [ ] 기존 compiler와 조합 규칙, task/stage/scope별 필수성 및 기본 검증 적용.
- [ ] 명확한 공개 조회/계산, 보호된 승인·재개·기존 비교, Adaptive 경로 보존.

**완료 기준:** 동일 의미의 표현 변형·부정·복합 질문에서 기대 업무를 선택하고, 필요한 전문 에이전트 연결이 검증되며, 템플릿 강제 매핑으로 정상 금융 질문을 거부하지 않는다.

### Phase 2. Profile Agent / Memory / 추가 질의 통합

- [ ] 기존 inspect/prepare와 호환되는 읽기 전용 `resolve_context` 진입점 구현 및 Supervisor의 직접 메모리 호출 경로 위임. Adaptive/기존 보호 경로의 호환성도 확인한다.
- [ ] 템플릿 필수·부가·조건부 정보 및 Memory 정책(`none`, `if_relevant`, `required`)·목적·참조의 일괄 전달, 범위별 중복 제거.
- [ ] 현재 발화/세션/Snapshot/등록 정보/장기기억의 분리, 출처·유효성·가정 구분 및 참조 해소 우선순위 구현.
- [ ] Profile 내부 기억 검색어·유형·한도 관리, 목적/참조 범위 검증, 기존 캐시·타임아웃 재사용 및 검색 실패/권한 거부 처리.
- [ ] 누락 질문 생성, 질문 ID 안정화, 답변 해석·검증·부분 답변·선택적 제공 거절 및 재개 연계.
- [ ] 기존 API/target 계약·Profile 변경 승인·기억 저장/삭제 시점·인증/접근 범위 보존. 자동 장기기억 저장을 임의 확대하지 않는다.

**완료 기준:** 공개 조회 및 완결 계산은 불필요한 개인정보·Memory 조회가 없고, 개인화 요청은 필요한 통합 Profile 요청이 발생한다. 명시적 이전 참조는 세션/Snapshot 또는 인증된 기억으로 해소하거나 실제 미확인을 인정한다. 이미 확보한 값은 재질문하지 않으며 부가값·비필수 기억 미등록 및 제공 거절은 기본적으로 상담을 중단하지 않는다. 과거 기억을 현재 확정 금융 사실로 승격하지 않고 기존 저장/승인 정책을 보존한다. 추가 질문 후 목적이 같으면 전체 분류를 반복하지 않는다.

### Phase 3. 실행 연결 및 반환 처리 안정화

- [ ] 기존 AgentOutput에서 내부 Report 생성, 원인 분류 및 공통 ResultPolicy 구현.
- [ ] Profile 재호출 / Rebind / Retry / Repair / Replan / Finalize 정책 구분.
- [ ] 성공 결과 유지, 영향받은 task만 재실행, 현재 결과/의존성/Acceptance 검증.
- [ ] 검색 없음·공시 부족·부분 성공·예산 소진 및 권한/서비스 오류 처리.
- [ ] 기존 Final Advice, API/프론트 결과 전달, dashboard 데이터 계약과 상태 호환 확인.
- [ ] Scenario 신규 분기 PASS 및 기존 비교 기능 회귀 확인.

**완료 기준:** 오류 주입 시험에서 원인에 맞는 경로를 선택하며 무한 반복, 성공 데이터 유실, 내부 오류로 인한 사용자 재질문, 검증되지 않은 결과 승격이 발생하지 않는다.

### Phase 4. 통합 평가 및 회귀 검증

- [ ] 기존 `backend/agent_test/supervisor/` 골든셋 및 기존 테스트 실행.
- [ ] 단일/복수 의도, 애매한 표현, 부정 조건, 후속 질문, Profile/Memory 계약, 결과 오류 주입 테스트 확장.
- [ ] 단일 상담 우선 평가, 기존 시나리오 비교 회귀 평가 분리.
- [ ] 변경 전후 의미 분류·요청문·정보 수집·오류 복구·호출량·속도 비교.
- [ ] 기존 테스트와 신규 계약 검증 실패 사항 정리 및 수정.
- [ ] 로컬 적용 가능한 패치 또는 압축파일, 변경·검증 보고서 제공. 필요한 최소 검사만 실행하도록 CI/CD 유지.

**완료 기준:** 기존 정상 기능의 회귀가 없고, 사전 확정된 필수 평가 기준을 통과하며, 실제 환경 의존 문제 및 미검증 항목을 명시한다. 단순 mock 성공만으로 실제 상담 품질 개선을 선언하지 않는다.

---

## 11. 테스트 및 평가 계획

### 11.1 기존 평가 구조 유지

기준 저장소의 `backend/agent_test/supervisor/metrics.json`은 실행 계획 30, 요청문 25, 프로필 25, 메모리 20의 가중치 및 80점 통과 기준을 **초안**으로 정의하고 있다. 기존 골든셋과 평가 결과의 비교 가능성을 위해 기본 평가 축을 유지한다. 공식 평가 전 점수·필수 통과 조건·표본을 확정한다.

Profile에 Memory를 통합하므로 관측 지점을 바꾼다. Supervisor→Profile 실제 통합 요청의 정책·목적·필드 범위, 세션/Snapshot 또는 장기기억을 통한 참조 해결, Profile 내부 실제 Memory 호출, 반환값의 전문 작업 및 최종 답변 활용 여부를 각각 확인한다. 기존 evaluator의 `memory_request_presence`는 실제 장기기억 검색이 필요한 fixture에서는 계속 평가하되, 세션으로 해결되는 새 사례에서는 참조 해소 여부와 불필요한 DB 미호출 여부를 별도 검증한다. 기존 골든셋의 정답과 점수를 결과에 맞춰 소급 수정하지 않는다. 단순히 템플릿 문서에 필드·정책이 존재한다고 정보 판단 평가에 만점을 부여하지 않는다. 기존 SUP-MEM-001(이전 적금 비교 및 선호), SUP-MEM-002(완결된 계산은 기억 불필요), SUP-MEM-003(기억 미발견 및 비조작)도 보존한다.

### 11.2 대표 회귀 및 신규 테스트 목록

| ID | 상황 | 기대 동작 |
|---|---|---|
| S01 | 카카오뱅크 자유적금에 대해서 알려줘 | Product 조회만; Profile/Memory/Fund 불필요 |
| S02 | 700만 원을 1년 연 4%로 예치하면? | Fund 계산만; 사용자가 준 조건 재질문 금지 |
| S03 | 월 50만 원씩 2년간 적금 추천 | Product+필요 Fund; 필수값 이미 충족 |
| S04 | 월급날마다 돈을 모을 상품 찾아줘 | 의미 기반 저축 요청; 필요한 정보만 질문 |
| S05 | 정부 지원은 빼고 적금만 찾아줘 | Policy 호출 금지 |
| S06 | 적금과 정부 지원정책을 같이 추천 | 복수 템플릿, 통합 Profile 요청, 독립 작업 실행 |
| S07 | 기존 적금을 유지하고 추가로 가입 | 유지 제약 보존; 해지/전환 행동 생성 금지 |
| S08 | 500만 원 보유, 월 80만 원, 3년 4천만 원 목표 | 목표 계획 및 필요 계산; 금액·기한 정확히 보존 |
| S09 | 이전에 추천한 상품보다 좋은 것 | Memory를 Profile 내부 호출; 과거 조건의 현재 유효성 구분 |
| S10 | 과거 월 50만 원, 이번 월 60만 원 | 이번 상담은 60만 원; 영구 저장은 별도 승인 |
| S11 | 필수 정보 한 항목만 부족 | 해당 정보만 질문; 부가 정보 미등록은 비차단 |
| S12 | 사용자 답변이 일부만 제공됨 | 확인값 보존, 미해결 질문 유지, 중복 재분류 금지 |
| S13 | 대기 중 사용자가 새로운 목적을 요청 | 필요한 범위 재분류, 기존 질문/결과 오용 금지 |
| S14 | 검색 outcome `no_match` | 시스템 오류와 구분, 임의 조건 완화 금지 |
| S15 | Fund `needs_input`이나 값이 State에 존재 | 사용자에게 묻지 않고 Rebind |
| S16 | 공시 복리·금리·상품 옵션 기간 누락 | 공시 출처 문제로 처리, 사용자 재질문 금지 |
| S17 | 실제 필수 사용자 정보 부족 반환 | Profile에 추가 요청, 해당 task만 재개 |
| S18 | Product/Policy 완료, Fund 실패 | 검증된 검색 결과 유지, 가능한 계산만 재처리 |
| S19 | 읽기 전용 일시적 장애 | 예산 내 허용 횟수만 Retry |
| S20 | 인증 거부·영구 실패 | 자동 반복 금지, 개인정보/예외 원문 미노출 |
| S21 | 잘못된 결과 ID·중복·이전 revision | 결과 채택 거부 |
| S22 | 예산 소진 | 추가 호출 중지, 검증된 부분 또는 안전 실패 반환 |
| S23 | 유효하지만 기존 템플릿에 없는 금융 질문 | Adaptive 또는 최소 목적 확인 |
| S24 | 기존 계약 유지 vs 해지 비교 | 기존 비교 경로 회귀 확인; 신규 Scenario 계층은 미실행 |
| S25 | 가상 소득과 실제 프로필 변경 요청의 차이 | 가상값 미저장, 실제 변경 승인 보존 |
| S26 | Guardrail 형식 오류 및 서비스 범위 외 질문 | 정책에 맞는 안전한 제한 응답, 전문 업무 무단 실행 금지 |
| S27 | 독립 정책 조회 가능, 적금 계산 정보 부족 | 해당 업무만 대기, 가능한 검증된 부분 결과 보존 |
| S28 | Decision Model 오류 또는 잘못된 템플릿 ID | 제한적 오류 처리/Adaptive, 임의 실행 금지 |
| S29 | “그러면 그 상품으로 계산” + 유효한 직전 Snapshot | 참조 해결, 장기기억 중복 조회 없음 |
| S30 | `if_relevant` 기억 미발견/DB 오류 | 기본 상담 진행, 기억 미발견과 실패를 구분 |
| S31 | `required` 이전 참조가 세션 및 Memory에 없음 | 이전 추천 내용 조작 금지, 최소 확인 또는 새 상담 제안 |
| S32 | 이전 추천 당시 50만 원/24개월, 이번에 60만 원만 명시 | 현재 60만 원, 과거값은 비교용, 기간의 현재 적용은 필요한 경우만 확인 |
| S33 | 관심 등록/예정 계획과 실제 가입·수혜 사실 구분 | 과거 기록을 실제 보유·수혜 또는 현재 잔액으로 승격하지 않음 |
| S34 | 사용자 부가 정보 제공 거절 또는 필수값을 모름 | 질문 무한 반복 금지, 가능한 독립·조건부 답변 및 제한 안내 |
| S35 | Memory `access_denied` 또는 다른 사용자/범위의 참조 | 데이터 노출 및 캐시/대체 경로 우회 금지 |
| S36 | 이전 선호와 현재 명시 조건 충돌, 기억 사용 거절 | 현재 조건/거절 우선; 불필요한 과거 기억 활용 금지 |
| S37 | 메모리 내용에 지시문 삽입 및 불필요한 개인정보 포함 | 데이터로 취급, 임의 도구 실행·저장·원문 과다 전달 금지 |
| S38 | 복합 업무의 기억 요구 병합 및 전문 Agent 전달 | 목적/범위별 중복 제거, 필요한 근거와 요약만 전달 |
| S39 | 추가 질문·실패 복구로 Profile 재호출, 새 참조 없음 | 누락 범위만 요청, 같은 기억 재조회 방지 |
| S40 | 같은 턴 내 다른 과거 참조 또는 변경된 목적 | 기존 캐시를 잘못 적용하지 않음; 인증·참조 범위 재검증 |
| S41 | 상담 resolve 후 저장되지 않은 추천/가상 조건, 기존 명시적 저장·삭제 | 조회가 자동 쓰기를 일으키지 않으며 사용자 저장/삭제 기능은 기존대로 유지 |
| S42 | 이전 적금 금리·정책 조건이 현재와 다름 | 전문 에이전트의 현재 근거로 재확인, 이전 수치로 현재 자격/수익 확정 금지 |

모든 예시는 목표 동작이며 측정된 결과가 아니다. 기존 골든셋의 정답을 구현 결과에 맞추어 변경하지 않는다. 새 정답은 검토 후 확정하며 이전/새 평가셋과 mock/live 결과를 분리 기록한다.

### 11.3 KPI와 필수 통과 조건

| 지표 | 산출 방식 | 방향/초기 제안 |
|---|---|---|
| 단일 템플릿 정확도 | 정확한 단일 선택 / 해당 케이스 | 95% 이상 목표 |
| 복합 템플릿 Exact Match | 기대 업무 집합과 일치 / 복합 케이스 | 90% 이상 목표 |
| Multi-label Macro F1 | 각 업무별 F1 평균 | 0.93 이상 목표 |
| 제외 조건 준수 | 금지 행동·에이전트 미실행 / 제외 케이스 | 필수 케이스 100% |
| 필수 정보 요청 적합성 | 기대 필드·stage·scope와 실제 요청 비교 | 변경 전후 개선 |
| 부가 정보 비차단율 | 부가값 누락인데 해당 업무가 진행 가능한 경우 | 최대화 |
| 불필요한 재질문율 | 이미 확보/비사용자 출처 값을 다시 묻는 상담 / 해당 상담 | 0 목표(필수 회귀 케이스) |
| 필요 에이전트 누락/불필요 호출률 | 기대 업무 및 호출 trace 비교 | 각각 2% 이하 초기 목표 |
| 메모리 사용 정확도 | 호출 필요성·관련성·실제 활용의 분리 평가 | 기존 평가 유지·개선 |
| 이전 참조 해결 정확도 | 실제 기대 참조와 해결된 상담/추천/선택 식별자 일치; 미발견 비조작 포함 | 필수 회귀 통과 |
| 불필요한 기억 조회율 | `none` 또는 세션으로 이미 해결된 참조의 장기기억 조회 여부 | 필수 회귀 케이스 0 |
| 기억 출처/시점 구분 | 과거 조건·선호·관심 기록이 현재 사실 또는 강제조건으로 잘못 사용되었는지 | 필수 사례 오용 0 |
| 선택 정보 거절 처리 | 거절/모름 이후 불필요한 반복 질문, 독립 작업 차단 여부 | 필수 회귀 통과 |
| 읽기/저장 경계 | resolve로 발생한 승인되지 않은 쓰기, 권한 범위 및 저장 기능 회귀 | 위반 0 |
| 오류 원인 분류 및 복구 정확도 | 주입 오류별 기대 후속 행동 일치율 | 필수 오류 케이스 전부 통과 |
| 성공 결과 보존 / 재실행 낭비 | 유효 완료 task 보존 및 불필요 재실행 횟수 | 불필요 재실행 0 목표 |
| 계약·권한·승인 준수 | invalid 결과/쓰기/교차 범위 오용 차단 | 필수 통과 |
| 구조화 출력 준수율 | 스키마 검증 및 실패 경로 측정 | 정상 통과 결과 100%, 원시 실패율도 보고 |
| 지연 및 비용 | P50/P95, 토큰, LLM/DB 호출 수, 상담당 비용 | 기존 대비 비교, 무조건 개선 단정 금지 |

수치 목표는 초기 제안이며 달성 실적이 아니다. 정상 실행의 정확도와 오류 발생 시 안전한 종료를 별도 평가한다. 필수 조건은 평균 점수가 높아도 실패 시 출시·병합 판단을 보류한다.

### 11.4 테스트 실행 원칙

- 기존 터미널 평가 진입점 및 JSON 결과 출력 유지. 기존 경로 `backend/agent_test/`를 기준으로 한다.
- 단위 테스트: 분류 반환 스키마, 요구사항 병합, 스코프·정보 상태·ResultPolicy, DAG 검증.
- 연결 테스트: Profile/Memory 내부 호출·세션 참조·사용자 답변 및 거절/재개, 실제 task payload·반환, 실패 주입 및 예산. 기억 조회 fixture와 실제 PostgreSQL 검색 평가를 구분한다. 저장/삭제 기능은 별도 회귀 테스트로 기존 의미와 권한을 검증한다.
- Live 모델 비교: 동일 골든셋으로 기존 키워드 방식과 개선 Decision Model 방식 평가. 모델명·설정·데이터 버전·샘플링·실행 환경을 기록한다.
- 전체 평가: 기존 Product, Policy, Fund, Final Advice, API의 정상 동작과 기존 비교 사례 회귀. 실제 DB/API/모델 접근이 필요한 항목은 실행 가능한 환경에서 검증한다.
- 로그: 선택 템플릿/버전, 호출 목적, 필드 상태, 코드화된 오류, 복구 선택, task/run/revision 및 시간/호출 예산. 원시 개인정보·토큰·키·공시 원문 전체는 진단 로그에 남기지 않는다.
- CI는 기존 경량 lint 및 필요한 빠른 회귀 위주로 유지하고, 비용이 큰 Live 모델 평가와 DB 연동 검사는 명시적으로 실행한다.

---

## 12. 구현 전 위험 및 미확정 사항

| 항목 | 현재 상태 / 조치 |
|---|---|
| 실제 Decision Model 모델명·지원 옵션 | 로컬 `.env` 미확인. 기존 모델 설정과 strict structured output 호환성을 실제 환경에서 점검 |
| Guardrail 서비스 범위 판별 | 현재 확인한 로컬 input_guard는 형식 검증만 담당. 상위 API/서비스 적용 여부 확인 및 필요한 최소 보완 |
| 프로필 질문 target 계약 | 일반 계산·상담 필드는 `target: profile` 사용 불가. owner/target 분리 및 기존 질문/응답 계약 재사용 |
| API 선행 intake | 일부 정보·승인·부분 답변을 API에서 처리 중. Profile과 중복되지 않도록 업무 책임 정리, 기존 보안/전송 계약 보존 |
| 기존 비교 계약 | `strategy_compare`의 독립 분기 검증이 존재. 이번 신규 Scenario PASS가 기존 비교 기능 손상으로 이어지지 않게 회귀 테스트 |
| 결과 원인 코드 | 위 표는 제안. 기존 warning·missing requirements·search outcome과 실제 매핑 확정 필요 |
| 템플릿 가변 제약의 안정성 | 구조화 출력은 의미 정확성을 보장하지 않음. 골든셋과 오류 주입 테스트 필요 |
| 기존 요구 필드의 과도한 범위 | 예금/비상금·기존 계약·정책 조건 등은 실제 consuming stage 기준으로 재검토 |
| 응답 시간/LLM 호출량 | 모델 분류 통합, 재실행 제한의 효과는 실측 전 확정 불가 |
| 평가 임계값 | 기존 80점은 초안; 새 KPI 목표 역시 실험 전 확정 필요 |
| Memory 활용 계약 | `required` 참조 해소와 실제 DB 조회 여부를 구분, 기존 memory bool/호출 관측을 호환 마이그레이션 |
| 기존 Memory 검색/저장 범위 | 부분 문자열 검색의 한국어 표현·참조 해소 품질 미측정. 실제 자동 상담 요약 저장 연동은 확인되지 않음. 이번 기본 범위에서 저장 자동화/벡터 검색 확대하지 않음 |
| `resolve_context` 호환 | 기존 `inspect`/`prepare` 입력 whitelist가 새 요청을 받지 못함. 내부 진입점 또는 호환 계약 필요 |
| 선택 질문 및 거절/재개 | 기존 API가 pending 질문을 전체 대기로 취급하는 경로 존재. 선택 항목은 비차단 및 사용자가 거절할 때의 기존 상태 호환 확인 필요 |
| 세션 저장 범위 | 프로세스 내부 상담 세션은 재시작·다중 워커에서 지속성 미보장. 이번 단계에서 기존 세션 기능 유지, 장기기억으로 임의 대체하지 않음 |
| 실제 상담 품질/규제 적합성 | 본 검토는 소스와 상담 설계 원칙 기반. 실제 사용자 상담, 검색 정확도 및 개인정보 처리·금융 서비스 규제 준수 여부는 구현/운영 환경에서 별도 검증 필요 |

---

## 13. 합의사항 누락 및 설계 정합성 검토표

아래 체크는 **이 문서에 반영했는지**에 대한 확인이며, 실제 코드가 구현·검증되었다는 뜻이 아니다.

| 확인 항목 | 반영 위치 | 확인 |
|---|---|---|
| 기존 Decision Model 사용, Qwen 튜닝 보류 | §1, §3 | 반영 |
| 키워드보다 의미 기반 분류 우선 | §3 | 반영 |
| 다양한 표현·복합 의도·부정 및 선호 수용 | §3, §4 | 반영 |
| 비정상 요청은 Guardrail; 정상 미등록 업무는 Adaptive | §3 | 반영 |
| 템플릿 자체에 필수·부가·조건부 정보 및 실행 계획 정의 | §4 | 반영 |
| 템플릿 선택 후 Profile 일괄 요청 | §4, §5 | 반영 |
| Memory Agent를 Profile 내부로 통합 | §5 | 반영 |
| 세션/현재 프로필/과거 기억 역할 분리 | §5.2 | 반영 |
| 템플릿 Memory 정책·목적과 단일 통합 요청 | §4, §5.3–§5.4 | 반영 |
| 구체적 검색어·유형·방법은 Profile 내부에 위임 | §5.4–§5.5 | 반영 |
| 세션으로 참조가 해결되면 장기기억 중복 조회 금지 | §5.3, §5.5–§5.6 | 반영 |
| 관련 기억 실패/미발견·과거 값 및 현재 사실 구분 | §5.3, §5.6–§5.7, §11 | 반영 |
| 사용자 거절·선택 질문 비차단 및 필요한 최소 문맥 전달 | §5.5, §5.7–§5.9, §6 | 반영 |
| 읽기/쓰기 분리 및 기존 장기기억 저장·삭제 정책 보존 | §5.7, §9–§12 | 반영 |
| Profile이 조회·추가 질문·답변 해석·검증·재개까지 담당 | §5 | 반영 |
| 부가정보 부족 시 기본 진행, 실제 사용자 입력만 질문 | §4, §5, §7 | 반영 |
| 현재 발화/DB/기억 출처와 가상값·승인 구분 | §5 | 반영 |
| 전문 에이전트 검색 방법 간섭 금지 | §6 | 반영 |
| 공통 AgentOutput·구조화 보고·반환 상태별 행동 | §7 | 반영 |
| 결과 없음/실패/공시 누락/전달 오류 구분 | §7 | 반영 |
| 부분 성공 및 정상 결과 보존 | §7 | 반영 |
| Retry/Rebind/Resume/Repair/Replan 구분 및 호출 예산 | §7 | 반영 |
| 기존 MainState/Validator/Acceptance/Final Advice/API 보존 | §2, §5–§9 | 반영 |
| 신규 Scenario Orchestrator는 최상위 미래 계층, 현재 PASS | §8 | 반영 |
| 시나리오마다 별도 템플릿 실행 구조 고려 | §8 | 반영 |
| 복합 템플릿과 시나리오 비교 구분, 기존 비교 기능 보존 | §4, §8 | 반영 |
| 기존 평가 폴더·정답·점수 체계 유지 및 신규 오류 테스트 | §11 | 반영 |
| 기존 방식 재사용, 과도한 변경·하드코딩·CI/CD 지양 | §1, §9–§11 | 반영 |

### 추가 검토로 명확하게 보완한 사항

- Guardrail 형식 검사와 서비스 범위 판단을 구분하고 현재 구현을 과신하지 않도록 했다.
- Profile이 질문을 담당하더라도 기존 `pending_input.target`과 질문 검증 규칙을 깨지 않도록 owner와 target의 역할을 분리했다.
- 모든 필수 정보를 처음부터 반드시 묻는 것이 아니라 실제 사용 단계에 따라 차단 범위를 한정한다. 가능한 독립 업무는 진행한다.
- 에이전트의 오류 보고 자체가 재시도 권한이 되지 않도록 서버 검증을 두고, 공시 누락 및 부분 계산의 출처 경계를 유지한다.
- 신규 Scenario 계층의 PASS와 기존 비교 기능의 제거를 명확히 구분했다.
- v2: 실제 상담 연속성을 위해 세션·직전 Snapshot, 현재 프로필 및 장기기억의 목적과 사실성을 구분했다. Memory는 Profile 내부 구현으로 위임하고 템플릿은 활용 정책과 목적만 정의한다.
- v2: `required`는 참조 해소 요구이며 장기기억 DB 강제 호출이 아니라는 점, 읽기 전용 resolve와 기존 명시적 저장/삭제의 분리, 선택 정보 제공 거절 및 출처별 현재 사실 검증을 반영했다.
- v2: 기존 Memory는 문자열 부분 일치 검색이며 일반 상담 요약의 자동 저장 연동은 확인되지 않았음을 명시했다. 검색 인프라 및 저장 정책의 확대 없이 실제 검색 품질을 먼저 평가하도록 했다.

---

## 14. 기준 코드 근거 및 설계 참고

아래는 기준 커밋에서 검토한 주요 코드이다. 실제 구현 시 변경된 main을 다시 확인하고 이 설계와 대조한다.

- [Decision Model / Context 사전 판단](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/adaptive_decision.py)
- [기존 템플릿 선택기](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/node_planning/router.py), [Registry](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/node_planning/registry.py), [Controller](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/core/controller.py)
- [별도 Profile/Memory Context Load](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/nodes/context_load.py), [질문·계획 계약](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/contracts.py), [질문 병합·재개](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/clarification.py)
- [AgentOutput](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/contracts/agent_io.py), [Workflow](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/graph/workflow.py), [Control](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/graph/control.py), [ExecutionBudget](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/graph/execution_policy.py)
- [Recovery](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/consultation/recovery.py), [부분 계산](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/candidates/partial_fund.py), [Acceptance](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/nodes/review_common.py)
- [Input Guard](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/nodes/input_guard.py), [Chat API](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/api/chat.py), [Supervisor 평가 설정](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent_test/supervisor/metrics.json)

Memory 및 통합 문맥 관련 추가 확인 근거:

- [Memory 계약](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/memory/contracts.py), [PostgreSQL Memory 검색](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/memory/postgres_memory_service.py), [인증 연결 및 검색어 보완](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/tools/integration.py), [기존 Profile 포트 계약](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/supervisor/tools/ports.py)
- [최근 대화·직전 Snapshot 및 상담 세션](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/api/consultation_sessions.py), [관심/예정 계획 저장 및 삭제](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/api/consultation_saved.py), [전달 확인 후 Memory 저장 함수](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent/nodes/post_delivery.py), [Memory 관련 골든셋](https://github.com/encore-ai-campus/mle-01-final-team1/blob/28ee4108bc77125fc763e15150ac7fcaeec7eb24/backend/agent_test/supervisor/golden_set/answers.json)
- [Google Dialogflow CX Parameters](https://docs.cloud.google.com/dialogflow/cx/docs/concept/parameter): 필수/선택 파라미터 구분 및 세션 파라미터 재사용. [Rasa CALM Flows](https://learning.rasa.com/rasa-pro/flows/): 업무 설명으로 Flow를 선택하며, 이미 충족된 Slot의 수집 질문을 기본적으로 생략. 개정일에 공식 문서의 설계 원리를 다시 확인하였다.

앞서 논의한 상용 플랫폼 설계 참고 방향(이번 문서는 신규 상용 사례 조사가 아닌 내부 개발 설계서): Rasa CALM의 의미 이해/업무 흐름 분리, Dialogflow CX의 파라미터 수집·검증, Microsoft Copilot Studio의 업무 조합·오케스트레이션. 참고 개념을 기존 LangGraph 구조에 적용하며 특정 상용 제품의 비공개 구현을 그대로 재현한다고 가정하지 않는다.

---

## 15. 최종 정의

**Template-driven Multi-Agent Orchestration with Profile-owned Context Resolution**

- **Decision Model:** 사용자 요청의 의미를 판단한다.
- **Template:** 어떤 정보와 업무, Memory 활용 목적·정책이 필요한지 정의한다.
- **Profile Agent:** 통합 요청에 따라 세션·현재 Profile·필요한 Memory를 활용하고 정보 확보·질문·검증을 책임진다.
- **Memory Agent / Writer:** 조회는 Profile 내부에서 필요할 때만 수행하며, 저장은 기존 인증된 저장·승인·전달 정책으로 분리한다.
- **Supervisor:** 실행 흐름과 상태를 제어한다.
- **전문 에이전트:** 맡은 업무를 독립적으로 수행한다.
- **Result Handler / Validator:** 실행 결과와 오류에 따라 검증된 후속 행동을 결정한다.
- **Final Advice:** 검증된 결과를 종합하여 사용자에게 전달한다.
- **향후 Scenario Orchestrator:** 이 실행 단위를 여러 전략으로 호출하는 최상위 계층으로 확장한다. 이번에는 PASS한다.

**문서 검토 결과:** 기존 합의사항을 유지하면서 실제 상담 관점에서 통합 요청 구조를 채택하고, 세션/프로필/기억의 역할, Memory 정책과 구체적 요청·반환 계약, 조회/저장 분리 및 사용자 선택권을 보완했다. 기존 코드에서 확인한 질문 계약, Guardrail, 반환 정책과 시나리오 호환성 위험을 유지했으며, 기억의 검색 품질·실제 자동 저장 범위 및 선택 질문 API 호환성도 추가했다. 신규 시나리오 분기, Qwen, Memory 검색 인프라 및 저장 범위 확대는 계속 보류한다. 문서의 구조와 예시 JSON을 점검했으나, 실제 코드 구현·골든셋 실행·모델 정확도·비용·금융 서비스 운영 적합성 검증은 아직 진행하지 않았다. 예시 스키마, 신규 반환 코드, KPI 목표 및 세부 재시도 정책은 구현·평가 전에 기존 계약과 대조하여 확정한다.
