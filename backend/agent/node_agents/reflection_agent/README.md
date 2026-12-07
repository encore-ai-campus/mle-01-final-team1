# Reflection Agent

`run_reflection(state, model=None, config=None)`는 Evidence가 통과한 현재 작업의 Fund 순수 계산을 같은 입력으로 재현하고, Fund 작업만 대상으로 한 번의 구조화 OpenAI 의미 검수를 실시한다(검색 결과는 문맥으로만 전달, 판정은 작업별로 격리). 검수 상태는 `review_results[task_id].reflection`에 저장된다. 미확인 가입 자격은 조건부 안내이며 그 자체를 반려 사유로 삼지 않는다. 실제 검색·재계산 결과 채택·저장·추천은 하지 않는다.

독립 실행: `python -m agent.node_agents.reflection_agent.reflection_agent_main --state-file <trusted-state.json>` (backend 폴더). `--rules-only`는 개발용이며 실제 그래프는 기본 의미 검수를 사용한다.

노드 계약·재계획·테스트는 [LangGraph 노드 개발 안내](../../../../docs/architecture/LangGraph_노드_개발안내.md)를 참조한다.
