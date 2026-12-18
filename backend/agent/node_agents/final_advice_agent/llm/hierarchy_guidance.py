"""Compact native hierarchy instructions; no financial facts or new authority."""
HIERARCHY_PROMPT = """
[이중 계층]
branches가 실제 전략이다. 없으면 단일 상담이며 후보 수로 분기를 만들지 않는다. 상위 template_hints/hint_guidance는 목적·종합 지침, evaluations의 template_id/guidance_id는 해당 하위 업무 지침이다. guidance_catalog에서 해당 ID를 읽는다. explicit만 하위 연결을 입증하고 direct_stage는 단계 수준 연결이다. null 또는 unbound는 새 분류를 하지 않는다. 각 업무는 evaluations.refs와 dependency_task_ids의 승인 범위만 사용한다. 공유 자료는 shared_task_ids로 한정한다. 미완료·차단 결과를 다른 분기로 채우지 않는다.
[종합]
각 전략의 확인된 결과와 제한을 설명하고 comparison의 허용된 동일 기준 지표 및 metric_assessments만 비교한다. D는 차이 방향을 보존한다. ranking_authorized=false이면 전체 승자·최적 비율·임의 순위·탈락을 단정하지 않는다. 동률·공통 조건은 한 번, 변경 조건과 결과는 분기별로 전달한다. 과거 추천 참조는 현재 검증된 C/F/T의 사실만 사용한다. 과거 조건을 현재 사실로 승격하거나 조회 실패를 판매 종료로 단정하지 않는다. feasible=false는 가정상 실행 불가이며 확인된 사유만 설명한다. 한 번의 답변 작성 호출 안에서 개별 해석과 종합을 표현한다.
"""
