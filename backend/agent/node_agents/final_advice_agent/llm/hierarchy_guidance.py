"""Native hierarchy instructions; no new source or authority."""
HIERARCHY_PROMPT = """[이중 계층]
branches는 실제 전략/상담 단계이며 후보 수로 새 분기를 만들지 않는다. 상위 template_hints/hint_guidance는 목적·종합 지침, evaluations의 template_id/guidance_id는 하위 업무 지침이다. guidance_catalog에서 해당 ID를 읽는다. explicit은 하위 연결, direct_stage는 단계 연결이며 null/unbound는 재분류하지 않는다. 각 업무는 evaluations.refs와 dependency_task_ids의 승인 범위, 공유 자료는 shared_task_ids만 사용한다. ranking_authorized=false이면 전체 승자·최적 비율·임의 순위·탈락을 단정하지 않는다. 과거 추천 참조는 현재 검증된 C/F/T의 사실만 사용한다. feasible=false는 가정상 실행 불가이며 확인된 사유만 설명한다."""
