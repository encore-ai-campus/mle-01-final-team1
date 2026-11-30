"""일반 개념 설명에만 허용되는 직접 Final Advice 경계."""


def general_route(state):
    intent=state.get('intent') or {}
    return (isinstance(intent,dict) and intent.get('operation')=='explain'
            and isinstance(intent.get('purpose'),str) and bool(intent['purpose'].strip())
            and not intent.get('analysis_mode') and not intent.get('supplied_values')
            and not intent.get('target_advice_ref') and intent.get('profile_update_status')=='not_needed'
            and not any(state.get(k) for k in ('execution_plan','scenario_state','agent_results','review_results'))
            and not any(isinstance(q,dict) and q.get('status')=='pending' for q in state.get('pending_input') or [])
            and not any(isinstance(c,dict) and c.get('status')=='needs_confirmation'
                        for k in ('basic_profile_changes','financial_profile_changes') for c in state.get(k) or []))
