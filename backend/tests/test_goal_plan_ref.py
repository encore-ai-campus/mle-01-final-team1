from agent.supervisor.tools.profile_fields import validate_profile


def test_goal_accepts_saved_consultation_plan_reference():
    validate_profile('basic_profile', {'goals': [{
        'goal_id': 'goal_1',
        'goal_type': '주거 마련',
        'target_amount_krw': 15_000_000,
        'current_amount_krw': 0,
        'target_date': None,
        'target_date_precision': None,
        'priority': 1,
        'status': 'active',
        'consultation_plan_ref': '11111111-1111-4111-8111-111111111111',
    }]})
