from api import input_confirmation


QUESTION = (
    '\uc2e4\uc81c \uc6d4 \uc2e4\uc218\ub839\uc561\uc774 300\ub9cc \uc6d0\uc73c\ub85c \uc62c\ub790\uace0, '
    '\uc774\uc81c \ub9e4\ub2ec 60\ub9cc \uc6d0\uc529 \uc800\ucd95\ud560 \uc218 \uc788\uc5b4.'
)


def test_capacity_shorthand_is_a_profile_candidate_in_confirmation():
    confirmation = input_confirmation.build_input_confirmation(QUESTION, 'profile-update')

    assert confirmation['fields']['reported_monthly_savings_capacity_krw'] == 600_000
    assert 'monthly_contribution_krw' not in confirmation['fields']
    assert {
        item['field'] for item in confirmation['profile_candidates']
    } == {'monthly_net_income_krw', 'reported_monthly_savings_capacity_krw'}


def test_profile_only_intent_is_detected_without_reclassifying_consultation_values():
    detector = getattr(input_confirmation, 'is_profile_update_only', None)
    assert callable(detector)
    assert detector(QUESTION) is True
    assert detector(
        '\uc774\ubc88 \uc801\uae08\uc5d0\ub294 \uc6d4 60\ub9cc \uc6d0\uc744 \ub123\uace0 \uc2f6\uc5b4.'
    ) is False
    assert detector(
        '\uac00\uc815\uc73c\ub85c \ub9e4\ub2ec 60\ub9cc \uc6d0\uc529 \uc800\ucd95\ud560 \uc218 \uc788\ub2e4\uace0 \ud574\ubcf4\uc790.'
    ) is False
    assert detector(
        '\uce5c\uad6c\ub294 \ub9e4\ub2ec 60\ub9cc \uc6d0\uc529 \uc800\ucd95\ud560 \uc218 \uc788\uc5b4.'
    ) is False


def test_capacity_and_specific_payment_are_kept_as_separate_fields():
    confirmation = input_confirmation.build_input_confirmation(
        '\uc6d4 \uc800\ucd95 \uac00\ub2a5\uc561\uc740 60\ub9cc \uc6d0\uc774\uace0 '
        '\uc774\ubc88 \uc801\uae08\uc5d0\ub294 \uc6d4 30\ub9cc \uc6d0\uc744 \ub123\uace0 \uc2f6\uc5b4.',
        'separate-fields',
    )

    assert confirmation['fields']['reported_monthly_savings_capacity_krw'] == 600_000
    assert confirmation['fields']['monthly_contribution_krw'] == 300_000
    assert {
        item['field'] for item in confirmation['profile_candidates']
    } == {'reported_monthly_savings_capacity_krw'}
    assert {
        item['field'] for item in confirmation['consultation_only']
    } == {'monthly_contribution_krw'}


def _confirmation():
    return input_confirmation.build_input_confirmation(QUESTION, 'profile-update')


def test_profile_only_request_auto_enters_confirmation_without_supervisor(monkeypatch):
    import api.chat as chat_module

    monkeypatch.setattr(chat_module, 'bind_authenticated_ports', lambda **_: None)
    monkeypatch.setattr(
        chat_module,
        'prepare_consultation_confirmation',
        lambda *args, **kwargs: {
            'confirmation': _confirmation(),
            'pending_input': [],
        },
    )
    monkeypatch.setattr(
        chat_module,
        'invoke_consultation',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError('profile-only input must not start a consultation')
        ),
    )
    chat_module.sessions._sessions.clear()

    response = chat_module.chat(
        chat_module.ChatRequest(message=QUESTION),
        current_user={'user_id': '00000000-0000-0000-0000-000000000001'},
    )

    assert response['status'] == 'waiting_for_user'
    assert response['execution']['route'] == 'supervisor_intake'
    assert {
        item['field'] for item in response['response']['input_confirmation']['profile_candidates']
    } == {'monthly_net_income_krw', 'reported_monthly_savings_capacity_krw'}


def test_profile_only_confirm_saves_both_fields_and_does_not_start_consultation(monkeypatch):
    import api.chat as chat_module

    saved = []
    monkeypatch.setattr(chat_module, 'bind_authenticated_ports', lambda **_: None)
    monkeypatch.setattr(
        chat_module,
        'prepare_consultation_confirmation',
        lambda *args, **kwargs: {
            'confirmation': _confirmation(),
            'pending_input': [],
        },
    )
    monkeypatch.setattr(
        chat_module,
        'save_confirmed_profile_fields',
        lambda data, **kwargs: saved.append(data) or {
            'status': 'approved',
            'fields': [item['field'] for item in data['profile_candidates']],
        },
    )
    monkeypatch.setattr(
        chat_module,
        'invoke_consultation',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError('profile-only confirmation must not start a consultation')
        ),
    )
    chat_module.sessions._sessions.clear()
    user = {'user_id': '00000000-0000-0000-0000-000000000002'}

    first = chat_module.chat(chat_module.ChatRequest(message=QUESTION), current_user=user)
    second = chat_module.chat(
        chat_module.ChatRequest(
            message='확인',
            consultation_id=first['consultation_id'],
            confirmation_action='confirm',
        ),
        current_user=user,
    )

    assert second['status'] == 'completed'
    assert second['response']['profile_saved'] is True
    assert {
        item['field'] for item in saved[0]['profile_candidates']
    } == {'monthly_net_income_krw', 'reported_monthly_savings_capacity_krw'}


def test_profile_only_consult_only_does_not_save_or_start_consultation(monkeypatch):
    import api.chat as chat_module

    saved = []
    monkeypatch.setattr(chat_module, 'bind_authenticated_ports', lambda **_: None)
    monkeypatch.setattr(
        chat_module,
        'prepare_consultation_confirmation',
        lambda *args, **kwargs: {
            'confirmation': _confirmation(),
            'pending_input': [],
        },
    )
    monkeypatch.setattr(
        chat_module,
        'save_confirmed_profile_fields',
        lambda data, **kwargs: saved.append(data) or {'status': 'approved'},
    )
    monkeypatch.setattr(
        chat_module,
        'invoke_consultation',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError('profile-only consult_only must not start a consultation')
        ),
    )
    chat_module.sessions._sessions.clear()
    user = {'user_id': '00000000-0000-0000-0000-000000000003'}

    first = chat_module.chat(chat_module.ChatRequest(message=QUESTION), current_user=user)
    second = chat_module.chat(
        chat_module.ChatRequest(
            message='상담만 진행',
            consultation_id=first['consultation_id'],
            confirmation_action='consult_only',
        ),
        current_user=user,
    )

    assert second['status'] == 'completed'
    assert second['response']['profile_saved'] is False
    assert saved == []


def test_confirmation_contains_current_value_for_each_profile_candidate():
    from agent.profile.profile_agent import run_profile_agent
    from agent.supervisor.tools.ports import SupervisorPorts
    from api.consultation_intake import prepare_consultation_confirmation

    result = prepare_consultation_confirmation(
        QUESTION,
        turn_id='current-values',
        ports=SupervisorPorts(
            profile_agent=run_profile_agent,
            get_profile_fields=lambda paths: {
                'financial_profile': {
                    'monthly_net_income_krw': 2_800_000,
                    'reported_monthly_savings_capacity_krw': 500_000,
                },
            },
        ),
    )

    expected = {
        item['field']: item.get('expected_value')
        for item in result['confirmation']['profile_candidates']
    }
    assert expected == {
        'monthly_net_income_krw': 2_800_000,
        'reported_monthly_savings_capacity_krw': 500_000,
    }
