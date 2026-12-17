# Supervisor 2단계 Decision 및 이중포장 설계 초안

**상태: 검토용 설계 명세. 런타임 교체본 아님.**

기준 소스: `supervisor_adaptive_replacement.zip`. `templates.json`과 `scenarios.json`은 기존 Python 레지스트리의 ID, 요구사항, 전략 분기, 고정 업무, 옵션 허용표를 추출해 목표 실행 명세와 함께 정리한 것이다. 운영 코드에서 레지스트리를 이 JSON으로 중복 관리하지 않는다. 구현 단계에서는 기존 `planning/tasks/registry.py`, `planning/tasks/recipes/`, `planning/scenarios/registry.py`, `planning/scenarios/composition.py`를 단일 권위로 유지한다. `acceptance_cases.json`은 신규 검수 사례이며 기존 115건의 골든셋을 바꾸지 않는다.

## 1. 설계 확정 원칙

- 기존 공개 ID 47개 유지. 그중 전략 비교 ID 12개, 비전략 ID 35개(일반 실행·제어·조합 포함)로 역할을 분리한다. 시나리오 레지스트리의 16개는 전략 비교 12개와 로드맵 2개, 상호보완 2개다. 후자 4개는 35개에도 포함되므로 47+16으로 계산하지 않는다.
- Supervisor가 상위 시나리오와 하위 템플릿을 확정한다. Final Advice는 동일한 범위와 결과 식별자를 이용해 개별 결과를 정리한 뒤 시나리오 종합을 수행한다. PASS에서 별도 경제적 비교 분기를 만들지 않는다. 다중 독립 업무는 논리 그룹으로 보존한다.
- Decision 이후 모든 연결, 요구사항 조립, 활성화, 전달문 생성은 결정론적으로 처리한다. Profile, Product, Policy, Fund, Final Advice 자체의 LLM은 별개다.
- 새 상담뿐 아니라 연속 상담, 승인/확인 답변, 재시도, 예외까지 사용자 한 턴 기준 Supervisor LLM 호출 시도 최대 2회. 기존에 남은 Planner·Reason 우회 호출도 제거 또는 결정론적 제어 경로로 이관해야 이 제약이 실제 충족된다. 실패·재호출·LLM 도구 호출도 예산에 포함한다. 최대치 이후에는 확인/보류/지원 한계 안내. 계약 오류 자체를 자유로운 계획 생성의 근거로 사용하지 않는다.

## 2. 두 단계의 출력 책임

### 최초 호출

서버가 제공한 현재 질문, 현재 활성 상담의 안전한 요약, 시나리오 선택 카탈로그 및 일반 템플릿 선택 카탈로그를 이용한다. 결과는 다음 내부 의미 구조를 갖는다(기존 외부 Route/State에 그대로 새 필드를 추가한다는 뜻은 아님).

```json
{
  "scenario": "PASS",
  "general_selections": [{"template_id": "saving_recommendation", "quote": "적금 추천해줘", "purpose": "신규 저축", "constraints": []}],
  "continuity": {"kind": "new", "quote": "", "scenario_id": ""},
  "extension_requests": [],
  "excluded_agents": [],
  "reference": ""
}
```

시나리오가 PASS면 이 호출에서 일반 템플릿(필요시 복수)을 선정하고 종료한다. 전략 시나리오면 시나리오 ID와 명시적 추가 요청의 근거를 선택한다. 고정 업무는 서버가 펼친다. 두 번째 호출은 아직 매핑되지 않은 명시적 추가 요청이 있을 때만 한다. 시나리오만 명시적으로 선택됐는데 추가 요청이 없으면 1회로 종료한다. 확실한 기존 fast path는 0회 허용하되 복합 조건 및 문맥을 누락시키지 않아야 한다.

### 필요 시 두 번째 호출

첫 번째 결과로 확정한 시나리오와 실제 branch ID, 허용 가능한 일반 템플릿의 의미 설명, 아직 해소되지 않은 요청 원문만 입력한다. 예:

```json
{
  "extensions": [
    {"branch_id": "keep", "template_id": "policy_search", "quote": "유지하는 경우에는 정부 지원 정책도 찾아줘", "purpose": "유지 분기의 보조 정책 조회", "constraints": []}
  ]
}
```

- 시나리오 변경, 고정 업무 변경, 업무 ID 생성, Agent 지정, 의존 관계 변경, 사용자 금액 추정, 근거 없는 분기 추가 금지.
- 원문 인용, 허용 template ID, 실제 branch ID, 목적/제외 조건 검증. 추가 템플릿은 기존 `OPTIONS`가 허용하는 것만 운영에 반영하며, 확대 규칙은 계약 검증이 완료된 뒤 승격한다.
- 기존 `context.resolve.v1` 요청은 확정된 의미 구조에서 서버가 생성한다. 부가 정보 존재 여부는 Decision 2차의 호출 조건이 아니다. Profile 반환 이후에는 LLM 재판단이 없다.

## 3. 시나리오와 템플릿의 내부 명세

`scenarios.json`의 `target_fixed_groups`는 고정 업무 또는 내부 논리 그룹이다. `work_unit_id`는 내부 컴파일 단위이고 공개 일반 템플릿 ID와 구분된다. 기존 CORE 9개의 task ID, branch ID, 조건, DAG를 유지한다. `current_selectable_options`는 첨부본의 실제 허용표이며 `target_extension_examples`는 승격 전의 제안이다.

`templates.json`은 모든 47개 ID를 다룬다. `existing_contract`는 현재 소스의 요구 필드, optional Profile read scope, memory 정책, 의미 범위다. `proposed_execution`은 목표 실행계획의 설명용 명세다. `native_requirements`와 실제 semantic 요구사항의 stage 차이, 전세대출/예금 복합 요청에 따른 요구 변형을 보존한다. 금액, 기간, 상품명, 검색 대상, 세금/이자 가정은 실제 사용자 근거와 승인된 데이터만 결합한다. `inputs`는 업무가 소비할 수 있는 관련 정보이며 반드시 모두 요구한다는 의미가 아니다.

### 정보 기반 활성화

1. 최초 Decision 확정 후 논리 업무와 고정/조건부 의존성, Profile 요구사항을 조립한다.
2. 인증 프로필 동일 필드는 한 번 요청하고 소비 범위를 연결한다. 상담 조건은 목표/계약/분기별로 분리한다.
3. 기존 Profile 반환값 중 scope, field, 출처, 값 타입, 유효성이 확인된 항목만 사용한다. `0`, `False`를 누락으로 판정하지 않는다. 거부, 실패, 모호성, 접근 거부, 충돌을 각각 구분한다.
4. 관련 부가 정보가 있으면 전달문/필터만 강화한다. 추가 업무는 등록된 조건과 사용자의 상담 목적이 모두 충족될 때만 활성화한다. 부가 정보가 없으면 기본 경로로 진행한다. 필요 정보가 부족하면 소비 업무를 보류한다. 기존 ask_user/plan_validator 계약으로 동시 부분 실행을 표현할 수 없으면 보류하고 먼저 확인한다.
5. 필수 선행 업무 실패는 해당 의존 업무를 차단한다. 비필수 보조 조회는 비교 계산의 필수 선행으로 추가하지 않는다. 조건부 업무가 비활성화될 때의 간선 제거는 등록된 조건부 간선만 허용한다. 필수 결과를 생략한 채 계산을 발행하지 않는다.
6. 실행계획의 업무 ID, Agent, branch ID, DAG, 숫자, 출처를 서버에서 바인딩한다. 전달문은 레시피 + 해당 범위의 사용자 목적/제외 조건 + 검증된 관련 정보로 생성한다. 전문 Agent 내부 검색 방법·계산 도구 선택은 위임한다.
7. 기존 Validator/Dispatcher가 권위를 유지한다. 제어/확인 상태를 가짜 전문 Agent로 추가하지 않는다.

### 가변 일반 템플릿 확장 등급

| 후보 등급 | 실행 승격 조건 |
|---|---|
| 지정 공개 사실 | 정확한 원문 대상, 동일/독립 범위, 기존 옵션 허용표, 공유 사실 계약 |
| 공개 후보 탐색 | 명시 요청, 분기별 목적, 기존 후보 예산, 결과 그룹 전달 검증 |
| 개인 자격·정책 추천 | 인증 정보 사용 승인, 분기 정보 분리, 개인 자격 단정 금지 |
| 금액·계산·결과 연계 | 검증된 업무별 typed 입력, source task/run/revision, 선행 결과 검증, Final Advice 범위 검증 |
| 제어·전략 템플릿 | 가변 옵션으로 금지. 목적 변경은 Decision 단계에서만 처리 |

지원되지 않는 옵션을 조용히 삭제하지 않는다. 명시 요청을 보류 사유로 보존하고 지원 범위를 안내한다. 시나리오 내부 시나리오를 무제한 중첩하지 않는다.

## 4. 연속 상담

기존 `context/continuity/relation.py`의 `new`, `continue`, `revise`, `extend`, `select_scenario`, `clarify`를 유지한다. 현재 `active_consultation_v1`은 최대 템플릿 4개, 분기 3개, 필드 24개이며 이전 계획/결과를 복구하는 저장소가 아니다. 이 경계를 유지한 채 다음을 구현한다.

| 관계 | 처리 규칙 |
|---|---|
| new | 이전 상담 금융 조건을 자동 승계하지 않음 |
| continue | 검증된 기존 조언/결과 참조 가능할 때만 활용; 불명확하면 확인 |
| revise | 동일 템플릿의 명시 변경 필드만 Profile에 전달; 그 필드를 소비하는 업무 및 후행 업무 재검증/재실행 |
| extend | 기존 선택을 보존하고 요청된 업무만 추가; 이전 결과는 검증된 참조 계약이 있을 때만 재사용 |
| select_scenario | 실제 이전 분기 ID 확인 후 해당 분기 중심 처리. 선택이 가입/해지/저장 동의는 아님 |
| clarify | 상담/대상/숫자/분기 불명확성 확인; 추가 LLM 예산 소진 시에도 확인 가능 |

범위 키는 내부적으로 `(consultation_id, logical_group, template_instance, field)`처럼 분리한다. 같은 템플릿 ID가 다른 목표에 반복될 때도 같은 값으로 합치지 않는다. 기존 `Selection.scope`가 `template:<id>`이므로 이 확장은 상위 State와 Profile adapter/Dispatcher가 표현할 수 있는지를 먼저 확인해야 한다. 현재 스냅샷은 적금 추천/예금 배분의 제한된 사실 승계만 지원하며 분기별 숫자 자동 승계 및 전체 결과 재사용은 신규 구현 사항이다. 이전 revision의 결과를 현재 결과로 위조하거나 run ID만 바꾸지 않는다. 재사용은 native 계약의 허용 경로 및 출처/최신성/범위/유효성 검증 이후만 허용한다.

## 5. 이중포장 및 Final Advice 호환

기존 `supervisor.advice_flow.v1` 유지. 전략 비교는 실제 branch ID별 작업/공유 공개 사실을 먼저 정리하고 검증된 개별 조언을 생성한 뒤 `advice_synthesis`로 종합한다. 기존 schema는 전략 분기별 stage를 제공하며 각 일반 템플릿마다 별도 stage를 보장하지 않는다. 하위 템플릿의 개별 업무 매핑은 기존 `branch_work_manifest` 및 task ID를 이용해 검증하고, 필요한 경우 Final Advice 내부에서 확장한다. 새로운 상위 Graph 노드를 무조건 추가하지 않는다.

PASS는 `single` 흐름을 유지한다. 독립 목적은 논리적으로 분리하여 조언하고, 비교형이 아닌 상호보완/로드맵에는 경쟁 순위를 만들지 않는다. 비교 시점, 총 투입금, 세금/이자 가정, 예산을 맞춘다. 미완료/비교 불가능 분기가 있으면 명시하고 전체 우열 판단을 금지한다.

## 6. 운영 승격을 차단하는 현재 계약

- `goal_debt_allocation`, `goal_funding_comparison`은 현재 `guidance_only`이다. 분기별 예산·양의 부족액 전달·자금 중복 금지 계약 없이 활성화하면 안 된다.
- `locked_runtime.py`는 다중 수치 scope, 혼합 계산, 일부 기존 계약 시나리오의 typed binding이 불충분할 때 실행을 차단한다. 단순히 오류 코드/검증을 제거하지 않는다.
- 기존 상위 Dispatcher는 cross-scenario private dependency를 허용하지 않는다. 시나리오 공통 작업은 검증된 공개 사실 조건을 충족해야 한다. 독립 목표별 수치/선행 결과의 typed binding이 필요한 경우는 최소 외부 계약 확장이 필요할 수 있다.
- 보호된 승인·재실행·과거 상담 경로에 기존 Planner가 남아 있다. 이 설계의 전체 0~2회 제한을 만족시키려면 해당 경로를 명시적 제어 경로로 전환하고 기존 승인/검증 회귀 테스트를 통과해야 한다.
- Profile 요청·반환 외부 schema, 전체 LangGraph 노드 구조, AgentInput/AgentOutput, Final Advice 계약은 가능한 한 유지한다. 기존 계약만으로 표현할 수 없는 기능은 승인 전까지 명시 보류한다.

## 7. 적용 순서 및 검수

1. 기존 47개 의미/ID와 16개 시나리오 정의를 유지한 채 이 명세의 분류 역할, 고정/가변 업무 및 scope 규칙 검수.
2. Decision 1차 PASS 동시 선택과 시나리오 조건부 2차를 구현. 두 호출 시도 예산을 한 턴 전체로 공유하고, 예외 및 fast path 계측을 포함한다.
3. 기존 레시피/컴파일러를 재사용해 전달문·조건부 DAG 작성. Profile 반환은 통제된 fixture로 테스트하며 실제 Profile 품질과 분리한다.
4. 기존 연속 상담 검증 및 protected routes를 알고리즘으로 이전. 다중 목표/계약/분기 typed binding 지원은 별도 호환성 검증 후 승격.
5. 평가: 기존 골든셋을 유지하며 PASS 템플릿 선정, 시나리오 선정, 추가 템플릿과 분기 선택을 분리 집계. 실제 Decision 시도 분모 및 계약 오류를 표시한다. 전달문/의도·조건·의존 관계만 검증하고 Profile 반환 품질은 별도 평가. 알고리즘/호출 제한은 순수 단위 테스트로 검사하고 CI에 라이브 호출을 강제하지 않는다.

### 명세 파일

- `templates.json`: 47개 기존 ID, 의미, 예시, 현행 Profile 요구사항, 기본/조건부 업무 명세.
- `scenarios.json`: 16개 기존 시나리오 정의, 실제 전략 분기·고정 업무, 기존 가변 허용표, 목표 확장 정책.
- `acceptance_cases.json`: 29개 검수용 예상 사례. 기존 골든셋이 아니며 실제 합격 결과가 아니다.
- `verify_design.py`: 명세 ID·분기·업무 DAG·호출 한도 구조 검증. 실제 backend 회귀·운영 LLM 테스트는 별도.

이 패키지는 설계 검토용이다. 현재 첨부 ZIP의 Python 코드와 상위 backend는 수정하지 않았다.
