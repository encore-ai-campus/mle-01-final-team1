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
