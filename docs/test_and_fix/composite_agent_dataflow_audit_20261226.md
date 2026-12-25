# 복합 상담 Agent 데이터 흐름 감사

- 기준 main: `f55d1306268ff8fda675c2950bc561cb420be4dc`
- 작업 브랜치: `fix/composite-agent-dataflow-audit-20261226`
- 작업 범위: Supervisor, Profile bridge, Product/Policy, Graph, Fund, Final Advice

## 핵심 발견

1. `multi_goal_planning`은 원금 전용일 때만 locked scoped 경로로 승격된다. 상품 추천을 포함한 복합 요청은 등록된 Recipe가 있어도 동일 실행 경로로 연결되지 않는다.
2. 복수 템플릿의 Profile seed 경로는 단일 템플릿 조건에 묶여 있어 복합 요청에서 이미 명시된 목표 값이 seed 되지 않을 수 있다.
3. `scope.py`의 목표 배분 경로는 존재하지 않는 `allocate_goal_schedule`을 호출하지만 실제 Fund 도구는 `allocate_goal_budget`이다. 입력 필드도 실제 Pydantic 계약과 다르다.
4. 각 목표별 Fund 작업에 목표 소유권과 해당 검색 후보만 전달하는 경계가 명시적으로 필요하다.
5. Final Advice는 결과 출처를 검증하지만, 여러 목표의 후보/계산 결과를 원래 목표로 묶는 서버 소유 바인딩이 필요하다.

## 이번 단계에서 수정한 사항

- 복수 목표 배분 계산을 실제 등록 도구 `allocate_goal_budget` 계약에 맞춤.
- 초기 자금이 0원인 경우에도 배분 작업을 실행하도록 변경.
- 초기 자금은 목표 기한 순서대로 한 번만 배정하고, 월 예산/목표 금액/기한은 원문 quote로 유지.
- 독립 작업의 완료/재시도 판정이 실제 도구명을 사용하도록 변경.
- `test_multi_goal_composite_contract.py`에 0원 초기자금, 초기자금 분배, 변조 입력 거부 회귀 테스트 추가.

## 후속 작업

- 목표별 Product/Fund 작업 manifest와 입력 projection
- 정책 조회 등 비목표 업무의 neutral scope 격리
- Final Advice goal_ref binding
- 전체 graph 실행 테스트와 CI 결과


## 6. Agent별 실제 입출력 계약 점검표

| 경계 | 실제 입력 | 실제 출력 | 다음 경계에서 지켜야 하는 값 |
|---|---|---|---|
| Supervisor Decision | `Turn(question, recent, active_context)`, Template catalog | `Route`, `Selection(template_id, quote, purpose, constraints)` | 원문 quote와 목적의 소유권, 선택한 템플릿 ID |
| Profile context resolver | `required_information`, `optional_information`, `conditional_information`, memory scopes | 검증된 fact seed, 확인 질문, scope별 입력 | 필드명만 같다고 다른 업무에 broadcast하지 않음 |
| Native compiler | Selection + verified facts | Task DAG, depends_on, search_spec, scenario metadata | 각 task의 agent/task_id/scenario_id/depends_on |
| Graph dispatcher | Task + authenticated profile + task-bound inputs + upstream outputs | AgentBinding payload | task/run/revision/scenario, own quotes, own upstream only |
| Product / Policy | AgentInput, SearchSpec, profile_view, own question/quotes | candidate/fact rows, evidence_refs, warnings, needed_fields | 후보 ID, 선택 옵션, source evidence_refs, search outcome |
| Candidate fanout | 완료된 Search 결과 + candidate selection | 후보별 terminal Fund task | source_task_id/run_id/revision/scenario/candidate_id/rate_option_id |
| Fund | AgentInput + profile_view + scoped consultation inputs + upstream candidate results | calculations, metrics, provenance, evidence_refs, warnings, needed_fields | tool name, alias, input provenance, candidate_refs, evidence_ref |
| Final Advice resolver | execution_plan + agent_results + review_results | accepted results, C/M/F/G/R refs, blocked/omissions | task/run/revision/scenario/evidence identity, goal_ref |
| Final Advice composer | verified references + objective coverage + hierarchy | final_advice, diagnostics, composition status | 선언한 참조만 출력, goal_ref/후보 소유권 유지 |

### Supervisor → Profile

- `semantic/composer.py`가 template별 요구사항을 scope로 정규화한다.
- `prepared_runtime.seed_facts`는 이미 검증된 source fact와 Profile 결과를 병합한다.
- 다중 템플릿 선택에서는 동일 필드명이 복수 scope에 존재할 수 있으므로 단일 필드명만으로 answer를 붙이지 않는다.
- 확인 질문의 답변은 question ID와 scope를 통해 원래 요청에 되돌려야 한다.

### Profile → Graph

- Graph는 AgentBinding.prepare 결과를 제한된 optional fields로 검증한다.
- upstream_results, extra_answers, revision_feedback은 adapter가 교체할 수 없다.
- `task_inputs`, `scoped_quotes`, `project_inputs`를 거쳐 Fund/Search에 전달된다.
- 특히 task 입력을 좁혀도 `user_query` 또는 `source_quotes`에 전체 질문이 남아 있으면 목표 간 혼용이 가능하므로 둘 다 확인해야 한다.

### Product / Policy → Fund

- Search 결과의 candidate는 task/run/revision/scenario와 evidence_refs로 식별된다.
- Fund의 `candidate_index`는 `task_id/run_id/candidate_id`를 후보 ref로 만든다.
- 후보가 다른 scenario, 오래된 revision, 다른 search task에서 온 경우 계산 입력으로 사용하지 않아야 한다.
- `candidate_terms`는 선택된 rate_option_id, product_type, disclosure month, 금리 basis, term, limit를 검증한다.
- 검색 결과가 partial/no_match인 상태를 혜택/상품이 존재하지 않는 확정 사실로 바꾸지 않는다.

### Fund → Final Advice

- Fund의 calculations/evidence는 metric의 계산 alias와 evidence_ref에 연결된다.
- Final Advice `_fund_calculations`와 `valid_references`는 계산 원본과 provenance를 다시 검증한다.
- 현재 roadmap 결과는 `data.roadmap[i]`와 `goal_ref`를 중심으로 보존된다.
- 후보 기반 목표 계산을 추가할 때는 동일 goal_ref가 Fund metric/goal descriptor와 최종 candidate section에 함께 남아야 한다.

## 7. 검증 상태의 구분

- **코드에서 확인:** 파일과 실제 함수의 호출 계약, 도구 등록명, task/output schema.
- **CI에서 실행:** PR workflow의 Ruff 및 Backend regression tests.
- **아직 라이브 검증하지 않음:** 실제 OpenAI 모델의 선택 안정성, 실제 Neo4j Search, DB-backed Profile/Memory, 실제 동시 복합 상담의 지연·재시도.
- **이번 P0의 범위:** 기존 독립 roadmap Fund 경로를 실제 등록된 도구 계약에 맞춘 것. 이것만으로 Product/Policy가 포함된 모든 복합 시나리오가 해결되었다고 판단하지 않는다.
