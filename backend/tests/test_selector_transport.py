"""selector HTTP 호출: 일시적 오류만 한 번 재시도하고, 시간 초과는 재시도하지 않는다."""
from contextlib import contextmanager
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

import agent.node_agents.search.selector as s


def _selector():
    return s.OpenAISelector('key', 'model', timeout=45)


def _fake_open(outcomes, calls):
    @contextmanager
    def fake(req, *, timeout, role, opener=None):
        calls.append(timeout)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        yield BytesIO(outcome)
    return fake


def _http(code):
    return HTTPError('https://api.openai.com/v1/responses', code, 'error', {}, None)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(s.time, 'sleep', lambda _: None)


@pytest.mark.parametrize('first', [_http(429), _http(503), URLError(ConnectionResetError())])
def test_transient_error_is_retried_once(monkeypatch, first):
    calls = []
    monkeypatch.setattr(s, 'model_open', _fake_open([first, b'{"ok": true}'], calls))
    sel = _selector()
    assert sel._send(object(), 'product') == {'ok': True}
    assert len(calls) == sel.last_calls == 2


def test_transient_error_twice_fails_with_its_code(monkeypatch):
    calls = []
    monkeypatch.setattr(s, 'model_open', _fake_open([_http(503), _http(503)], calls))
    sel = _selector()
    with pytest.raises(s.LiveReviewError, match='REVIEW_OPENAI_HTTP_503'):
        sel._send(object(), 'product')
    assert sel.last_calls == 2


@pytest.mark.parametrize('error,code', [
    (_http(400), 'REVIEW_OPENAI_HTTP_400'),
    (TimeoutError(), 'REVIEW_OPENAI_TIMEOUT'),
    (URLError(TimeoutError()), 'REVIEW_OPENAI_TIMEOUT'),
])
def test_request_errors_and_timeouts_are_not_retried(monkeypatch, error, code):
    calls = []
    monkeypatch.setattr(s, 'model_open', _fake_open([error, b'{}'], calls))
    sel = _selector()
    with pytest.raises(s.LiveReviewError, match=code):
        sel._send(object(), 'policy')
    assert sel.last_calls == 1


def test_default_timeout_is_45_seconds(monkeypatch):
    monkeypatch.setattr('dotenv.load_dotenv', lambda *a, **k: None)
    monkeypatch.delenv('SEARCH_AGENT_TIMEOUT_SECONDS', raising=False)
    monkeypatch.setenv('OPENAI_API_KEY', 'key')
    monkeypatch.setenv('SEARCH_AGENT_MODEL', 'model')
    assert s.OpenAISelector.from_env().timeout == 45


@pytest.mark.parametrize('domain, constraints, full_rules', [
    ('product', [], False), ('product', [{'kind': 'join_condition'}], True), ('policy', [], True),
])
def test_review_prompt_only_skips_inapplicable_checks(monkeypatch, domain, constraints, full_rules):
    import json

    selector = _selector()
    monkeypatch.setenv('SEARCH_AGENT_REASONING_EFFORT', 'medium')

    def reply(req, role, **kwargs):
        payload = json.loads(req.data)
        assert payload['reasoning'] == {'effort': 'medium'}
        assert (s.CONSTRAINT_RULES in payload['instructions']) == full_rules
        assert json.loads(payload['input'])['search_spec']['review_constraints'] == constraints
        decision = {'mode': 'no_match', 'selected': [], 'needed_fields': []}
        return {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'select_search_results',
                                                   'arguments': json.dumps(decision)}]}

    monkeypatch.setattr(selector, '_send', reply)
    assert selector({'domain': domain, 'hits': [], 'profile_view': {},
                     'search_spec': {'review_constraints': constraints}})['mode'] == 'no_match'
