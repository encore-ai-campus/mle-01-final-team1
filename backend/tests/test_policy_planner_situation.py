"""The policy search planner is told to keep the user's stated situation in the query.

Offline: the transport is replaced; only the request the planner would send is read.
"""
from contextlib import contextmanager
from io import StringIO
import json
from types import SimpleNamespace

from agent.node_agents.search import planner


def sent_instructions(monkeypatch, domain):
    sent = []
    spec = {'mode': 'recommendations', 'semantic_query': '재직 청년 지원'} if domain == 'policy' else \
        {'mode': 'recommendations', 'product_types': ['savings']}
    reply = {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'build_search_plan',
             'arguments': json.dumps({'search_specs': [spec], 'supplied_profile': {}, 'clarification': ''})}]}

    @contextmanager
    def opener(req, *, timeout):
        sent.append(json.loads(req.data.decode('utf-8')))
        yield StringIO(json.dumps(reply))

    monkeypatch.setattr(planner, 'urlopen', opener)
    planner.AutoPlanner(SimpleNamespace(model='fixture', api_key='not-a-real-key', timeout=45))(domain, '청년 정책 추천')
    return sent[0]['instructions']


def test_policy_query_keeps_stated_situation_without_personal_figures(monkeypatch):
    text = sent_instructions(monkeypatch, 'policy')
    assert '사용자 상황' in text and '재직' in text
    assert '개인 수치는 넣지 않는다' in text


def test_policy_example_does_not_lean_on_one_policy_topic(monkeypatch):
    example = sent_instructions(monkeypatch, 'policy').split('형식 예시', 1)[1]
    # The format example once steered queries toward savings matching only.
    assert '매칭지원금' not in example and '자산형성' not in example
