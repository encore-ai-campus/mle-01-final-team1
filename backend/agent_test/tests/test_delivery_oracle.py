from io import BytesIO
from agent_test.e2e.graph_checks import confirmed_term_delivered, comparison_delivered, superseded_monthly_claims
from agent_test.e2e.usage import UsageAudit


def test_period_is_not_reopened():
    assert confirmed_term_delivered('요청한 24개월 기준으로 상품 가입 가능 여부를 확인하세요.', 24)
    assert not confirmed_term_delivered('24개월 상품이지만 기간이 미정인 지금은', 24)
    assert not confirmed_term_delivered('24개월입니다. 그 기간을 선택할 수 있는지 먼저 정하신 뒤', 24)
    assert not confirmed_term_delivered('124개월 납입합니다.', 24)


def test_difference_must_link_both_strategies_and_have_correct_sign():
    cells = [{'scenario_id': sid, 'metric': {'scenario_id': sid, 'name': 'assets', 'unit': 'KRW', 'value': v}}
             for sid, v in [('a', 120), ('b', 100)]]
    delta = {'from_scenario_id': 'a', 'to_scenario_id': 'b', 'value': -20}
    row = {'name': 'assets', 'unit': 'KRW', 'cells': cells, 'differences': [delta]}
    table = {'kind': 'scenario', 'status': 'comparable_metrics', 'rows': [row]}
    response = {'comparisons': [table]}
    assert comparison_delivered(response, 'assets', {'a', 'b'})
    delta['value'] = 20
    assert not comparison_delivered(response, 'assets', {'a', 'b'})
    table['rows'] = []
    assert not comparison_delivered(response, 'assets', {'a', 'b'})


def test_missing_usage_is_not_zero():
    audit = UsageAudit()
    raw = b'{"usage":{"input_tokens":5,"output_tokens":7}}'
    stream = audit.observe('decision', BytesIO(raw))
    assert stream.read() == raw
    assert stream.read() == b''
    assert audit.report(1)['total_tokens'] == 12
    audit.observe('fund', BytesIO(b'{}')).read()
    assert audit.report(2)['total_tokens'] is None
    assert audit.report(2)['tokens_by_role'] == {'decision': 12}


def test_generation_usage_tracks_output_and_reasoning_separately():
    audit = UsageAudit()
    data = b'{"usage":{"total_tokens":25,"output_tokens":9,"output_tokens_details":{"reasoning_tokens":4}}}'
    audit.observe('product_selector', BytesIO(data)).read()
    report = audit.report(1)
    assert report['observed_output_tokens_by_role'] == {'product_selector': 9}
    assert report['observed_reasoning_tokens_by_role'] == {'product_selector': 4}
    assert report['total_tokens'] == 25


def test_superseded_monthly_claim_distinguishes_history_and_current_budget():
    assert superseded_monthly_claims("월 30만원 예산으로 추천합니다. 원금은 480만원입니다.", [300000]) == [300000]
    assert superseded_monthly_claims("매달 300,000원 납입으로 계획합니다.", [300000]) == [300000]
    assert not superseded_monthly_claims("이전 월 30만원에서 월 20만원으로 변경했습니다.", [300000])
    assert not superseded_monthly_claims("월 20만원 기준으로 계산한 이자는 30만원입니다.", [300000])
    assert superseded_monthly_claims("이전 월 30만원에서 변경했습니다. 현재 월 30만원 예산입니다.", [300000]) == [300000]


def test_task_evidence_is_not_borrowed_from_a_sibling_or_prior_turn():
    from agent_test.e2e.graph_checks import source_issues

    scope = 'template:saving_recommendation'
    request = {'latest_user_message': '적금 20만원, 예금 30만원', 'turn_id': 'now',
               'objectives': [{'scope': scope, 'quote': '적금 20만원'}]}
    row = {'scope': scope, 'field': 'monthly_contribution_krw', 'source': 'current_message',
           'quote': '20만원', 'value': 200000, 'source_ref': 'now'}
    wire = {'request': request, 'response': {'resolved_information': [row]}}
    assert not source_issues([wire])
    row['source_ref'] = 'old'
    assert source_issues([wire])
    row.update(source_ref='now', quote='30만원', value=300000)
    assert source_issues([wire])
