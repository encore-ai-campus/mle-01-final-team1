"""Frontend <-> backend API contract.

The React client (frontend/src) is not type-checked against FastAPI, so this test
reads the client's literal paths and response types and checks them against the
real app routes, the chat envelope and the public progress agent names.
Skipped when the frontend sources are not present (e.g. a backend-only image).
"""
from __future__ import annotations

from pathlib import Path
import json
import re

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / 'frontend' / 'src'
pytestmark = pytest.mark.skipif(not FRONTEND.is_dir(), reason='frontend sources not present')


def _sources():
    return {p: p.read_text(encoding='utf-8') for p in FRONTEND.rglob('*.ts*') if 'node_modules' not in p.parts}


def _client_paths():
    paths = set()
    for text in _sources().values():
        paths.update(re.findall(r"['`](/api/[A-Za-z0-9_/-]+)['`]", text))
        # profileRequest(path) is prefixed with /api/profile; ${...} is a path parameter.
        for path in re.findall(r"profileRequest\(\s*[`']([^`']+)[`']", text):
            paths.add('/api/profile' + re.sub(r'\$\{[^}]+\}', 'id', path))
    return paths


def _route_patterns():
    from api.main import app
    # The OpenAPI schema flattens included (nested) routers with their prefixes.
    return [re.compile('^' + re.sub(r'\{[^}]+\}', '[^/]+', path) + '$')
            for path in app.openapi()['paths'] if path.startswith('/api/')]


def test_every_frontend_api_path_has_a_backend_route():
    patterns = _route_patterns()
    paths = _client_paths()
    assert {'/api/chat', '/api/chat/stream', '/api/chat/approval', '/api/profile/me'} <= paths
    missing = sorted(p for p in paths if not any(rx.match(p) for rx in patterns))
    assert missing == []


def _type_keys(text, name):
    body = re.search(r'export type ' + name + r' = \{(.*?)\}\n', text, re.S).group(1)
    keys = {}
    for part in re.split(r'[;\n]', body):
        m = re.match(r'\s*(\w+)(\?)?:', part)
        if m:
            keys[m.group(1)] = m.group(2) is None
    return keys


def test_chat_envelope_has_every_required_client_field():
    from agent.graph.execution_policy import ExecutionBudget
    from api.chat import response_envelope

    keys = _type_keys((FRONTEND / 'api' / 'chat.ts').read_text(encoding='utf-8'), 'ChatResponse')
    envelope = response_envelope({'consultation_id': None}, ExecutionBudget.from_env())
    required = {k for k, needed in keys.items() if needed}
    assert required <= set(envelope)
    assert envelope['status'] == 'failed' and envelope['response']['answer'].strip()


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        assert key not in result, f'duplicate progress registry key: {key}'
        result[key] = value
    return result


def test_progress_agents_match_frontend_labels():
    from services.state_observability import NODE_AGENTS

    labels = json.loads((FRONTEND / 'api' / 'progressAgents.json').read_text(encoding='utf-8'),
                        object_pairs_hook=_unique_json_object)
    assert isinstance(labels, dict) and labels
    emitted = set().union(*NODE_AGENTS.values())
    labelled = set(labels)
    assert emitted == labelled, (
        f'missing frontend metadata: {sorted(emitted - labelled)}; '
        f'obsolete frontend metadata: {sorted(labelled - emitted)}'
    )
    for agent, metadata in labels.items():
        assert re.fullmatch(r'[a-z][a-z0-9_]{0,63}', agent)
        assert agent not in {'constructor', 'prototype'}
        assert isinstance(metadata, dict) and set(metadata) == {'label', 'chip'}, agent
        assert all(isinstance(value, str) and value.strip() for value in metadata.values()), agent


def test_progress_nodes_match_workflow():
    from agent.graph.workflow import build_workflow
    from services.state_observability import NODE_AGENTS

    nodes = set(build_workflow(complete=True).get_graph().nodes)
    missing = {name for name in NODE_AGENTS if name.split('.', 1)[0] not in nodes}
    assert not missing, f'progress allowlist refers to removed graph nodes: {sorted(missing)}'
