"""A first instalment paid on the account-opening day is a start-of-month schedule.

Pure text reading; no LLM, database or network.
"""
import pytest

from agent.node_agents.fund_agent.runtime.core import Blocked
from agent.consultation.recovery import _stated_maturity_options
from agent.node_agents.fund_agent.runtime.selection import payment_timing_quotes
from agent.node_agents.fund_agent.runtime.tool_manager import quote_value


OPENING_DAY = (
    '가입한 날 바로 첫 회 납입하고 그 뒤로 매달 같은 날 넣을게요',
    '계약일에 첫 입금을 하고 매달 그 날짜에 붓습니다',
    '첫 불입은 통장 개설 당일, 이후 매월 같은 날',
    '첫 회차 납입은 계좌 개설일에 할 거예요',
    '예금 개설하는 날 말고, 적금 가입 당일에 첫 회차 40만원을 입금하고 매월 그 날에 넣을게요.',
    '가입한 날 처음 15만 원 부어 두고 다음 달부터 같은 날 자동이체할 예정입니다.',
    '첫 납입은 가입하는 날 바로 하고 나머지는 매달 같은 일자에 낼 거예요.',
    '적금 가입일에 첫 70만원을 넣고 그 뒤로도 같은 날짜에 납입하려고요.',
)

NOT_OPENING_DAY = (
    '첫 납입은 가입일 다음 달부터예요',
    '첫 입금은 계약일 이후 첫 월급날에 합니다',
    '첫 납입은 가입일이 아니에요',
    '가입일에 상담만 받고 납입은 나중에 정할게요',
    '가입일에는 넣지 않고 다음 달부터 낼게요.',
    '가입일에 첫 납입하지 않고 한 달 뒤에 시작해요.',
    '가입일에 첫 30만 원을 넣지 말고 다음 달부터 시작할게요.',
)


@pytest.mark.parametrize('text', OPENING_DAY)
def test_opening_day_first_payment_is_beginning(text):
    assert set(payment_timing_quotes(text)) == {'beginning'}


@pytest.mark.parametrize('text', NOT_OPENING_DAY)
def test_later_or_negated_first_payment_is_not_read(text):
    assert 'beginning' not in payment_timing_quotes(text)


def test_month_keywords_keep_their_reading():
    assert set(payment_timing_quotes('월말 납입')) == {'end'}
    assert set(payment_timing_quotes('매월 초 납입')) == {'beginning'}
    assert set(payment_timing_quotes('매월 초 또는 매월 말')) == {'beginning', 'end'}


def test_quoted_opening_day_timing_resolves():
    source = '월 40만 원씩 36개월, 가입한 날 바로 첫 회 납입, 이후 매달 같은 날'
    assert quote_value('가입한 날 바로 첫 회 납입', 'contribution_timing', (source,)) == 'beginning'
    with pytest.raises(Blocked):
        quote_value('가입한 날 바로 첫 회 납입', 'contribution_timing', (source + ', 아니면 월말',))


def test_quoted_clause_keeps_verb_ending():
    from agent.node_agents.fund_agent.runtime.selection import payment_timing
    assert payment_timing('가입일에 첫 80만 원을 넣고') == 'beginning'
    assert payment_timing('가입일에 첫 80만 원을 넣고 매달 말일에도') is None
    assert set(payment_timing_quotes('가입 당일 첫 납입하고 이후엔 매달 말일에 넣어요')) == {'beginning', 'end'}


def candidate_request(text):
    return {'scenario_id': None, 'objective': '배정된 적금 후보의 만기 계산', 'user_query': text}


def test_candidate_maturity_uses_opening_day_timing():
    text = '천안에 사는 29살이에요. 매월 40만 원씩 3년 모으려고 해요. 계약일에 첫 입금을 하고 매달 그 날짜에 붓습니다.'
    assert _stated_maturity_options(candidate_request(text), 'savings')['contribution_timing'] == 'beginning'


def test_candidate_maturity_conflicting_timing_stays_default():
    text = '매월 40만 원씩 3년, 계약일에 첫 입금을 하고 싶지만 월말 납입도 고민 중이에요.'
    assert 'contribution_timing' not in _stated_maturity_options(candidate_request(text), 'savings')


def test_candidate_maturity_without_timing_stays_default():
    text = '매월 40만 원씩 3년 모으려고 해요.'
    assert 'contribution_timing' not in _stated_maturity_options(candidate_request(text), 'savings')
