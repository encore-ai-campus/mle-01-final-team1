"""Replay selector outputs and database rows through the real graph."""
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agent.graph.workflow import build_workflow
from agent.memory.memory_record_policy import MEMORY_ORIGIN
from agent.supervisor.engine.semantic_contracts import SUMMARY_ROUTE
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.testing.regression.test_structured_decision import extraction, invoke, selection, span
from agent.supervisor.testing.regression.test_template_runtime import no_llm
from api.consultation_followup_final import prepare_turn
from api.consultation_sessions import ConsultationSessions
from agent.supervisor.services.integration import bind_mvp_ports


@pytest.mark.parametrize('case, expected', [
    ('latest', '여행 자금'), ('topic', '여행 자금'), ('no_match', '찾지 못'),
    ('access_denied', '접근할 수 없'), ('failed', '조회하지 못'),
    ('optout', '조회하지 않았'), ('wrong_type', '찾지 못'), ('unauthenticated', '접근할 수 없'),
])
def test_read_only_summary(case, expected):
    question = {'topic': '유럽 여행 상담의 목적을 다시 알려줘',
                'optout': '기억 사용 금지 이전 상담을 요약해줘'}.get(case, '지난번에 왜 저축 상담을 받았지?')
    route, _, _ = invoke(question, selection(route=SUMMARY_ROUTE),
                         extraction({}, reference=span(0, 1) if case == 'topic' else span(),
                                    memory_opt_out=span(0, 2) if case == 'optout' else span()))
    owner = uuid4()
    search = Mock()
    service = Mock(search_consultation_memories=search)
    mode = 'hybrid' if case == 'topic' else 'metadata'
    item = {'memory_type': 'recommendation' if case == 'wrong_type' else 'consultation_summary',
            'memory_id': str(uuid4()), 'content': '상담 목적: 여행 자금\n상담 결과: 월별 적립',
            'metadata': {'origin': MEMORY_ORIGIN}, 'source_ref': 'advice_1', 'similarity_score': 0.95}
    status = case if case in ('access_denied', 'no_match') else 'found'
    search.return_value = {'retrieval_status': status, 'search_mode': mode,
                           'retrieved': [item] if status == 'found' else []}
    if case == 'failed':
        search.side_effect = RuntimeError('private db details')
    with ConsultationSessions().checkout('summary') as session:
        state, _ = prepare_turn(session, question)
        ports = bind_mvp_ports(memory_service=service,
                               authenticated_user_id=str(owner) if case != 'unauthenticated' else '')
        graph = build_workflow(supervisor_factory=lambda: Supervisor(
            no_llm, ports, adaptive=True, semantic_selector=lambda *_: route,
            semantic_enabled=True, strict_runtime=True), agents={}, complete=True, advice_model=no_llm)
        result = graph.invoke(state)
        from api.consultation_followup_final import commit_turn
        session.active = {'template_ids': ['saving_recommendation']}
        session.continuation = {'optional_partial_followup': True}
        session.partial_answers = {'q': {'term_months': 18}}
        commit_turn(session, question, result, result['workflow_report']['response'])
        assert session.active == {'template_ids': ['saving_recommendation']}
        assert session.continuation == {'optional_partial_followup': True}
        assert session.partial_answers == {'q': {'term_months': 18}}
        assert not session.messages
    from agent.supervisor.services.summary_recall import is_summary_response
    assert is_summary_response(result)
    envelope = result['workflow_report']
    assert envelope['status'] == 'completed'
    assert expected in envelope['response']['answer']
    assert not result.get('pending_input') and not result['final_advice']
    assert not result.get('memory_candidates') and not result.get('execution_plan')
    if case in ('optout', 'unauthenticated'):
        search.assert_not_called()
    else:
        search.assert_called_once()
        assert search.call_args.kwargs['authenticated_user_id'] == str(owner)
        request = search.call_args.args[0]
        assert request['memory_types'] == ['consultation_summary']
        assert request['search_mode'] == mode
        if case == 'topic':
            assert request['query'] == '유럽 여행'


def test_summary_postgres_isolation(tmp_path):
    """Optional local PostgreSQL with pgvector. No credentials or live embeddings."""
    from pathlib import Path
    from types import SimpleNamespace

    import psycopg
    from psycopg.types.json import Jsonb
    from agent.memory.memory_embedding import DIMENSIONS, EMBEDDING_MODEL
    from agent.memory.postgres_memory_search import search_consultation_memories

    pgserver = pytest.importorskip('pgserver')
    import subprocess
    import socket
    binaries = Path(pgserver.__file__).parent / 'pginstall/bin'
    data = tmp_path / 'pgdata'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    password = uuid4().hex
    password_file = tmp_path / 'password'
    password_file.touch(mode=0o600)
    password_file.write_text(password)
    subprocess.run([binaries / 'initdb', '-D', data, '-U', 'postgres', '--encoding=UTF8',
                    '--no-locale', '--auth=scram-sha-256', f'--pwfile={password_file}'], check=True)
    password_file.unlink()
    ctl = [binaries / 'pg_ctl', '-D', data, '-w']
    subprocess.run([*ctl, '-o', f"-h 127.0.0.1 -p {port} -k ''", '-l', tmp_path / 'pg.log', 'start'], check=True)
    owner, other = uuid4(), uuid4()
    travel = [1.0] + [0.0] * (DIMENSIONS - 1)
    house = list(reversed(travel))
    try:
        uri = f'postgresql://postgres:{password}@127.0.0.1:{port}/postgres'
        with psycopg.connect(uri, autocommit=True) as db:
            db.execute('CREATE SCHEMA extensions')
            db.execute('''CREATE TABLE memories (memory_id uuid PRIMARY KEY, user_id uuid,
                content text, memory_type text, source_ref text, target_ref text,
                metadata jsonb, created_at timestamptz DEFAULT now())''')
            db.execute((Path(__file__).parents[1] / 'migrations/001_extend_memories.sql').read_text())
            for day, (user, title, vector) in enumerate([
                (owner, '유럽 여행', travel), (owner, '주거비', house), (other, '타인 기록', travel)
            ], 1):
                metadata = Jsonb(dict(origin=MEMORY_ORIGIN, event_at=f'2026-12-0{day}T12:00:00Z',
                                      embedding_model=EMBEDDING_MODEL, embedding_dimensions=DIMENSIONS))
                db.execute('''INSERT INTO memories (memory_id,user_id,content,memory_type,source_ref,
                    metadata,consultation_id,event_id,embedding)
                    VALUES (%s,%s,%s,'consultation_summary','advice',%s,%s,%s,%s::extensions.vector)''',
                           (uuid4(), user, title, metadata, str(uuid4()), str(uuid4()), str(vector)))
        def search(request, *, authenticated_user_id, embedding_service):
            return search_consultation_memories(
                {'conninfo': uri}, request, authenticated_user_id=authenticated_user_id,
                embedding_service=embedding)

        embedding = Mock()
        embedding.embed.return_value = dict(
            status='completed', model=EMBEDDING_MODEL, dimensions=DIMENSIONS, embedding=travel)
        service = SimpleNamespace(search_consultation_memories=search)
        for user, latest, topic in [(owner, '주거비', '유럽 여행'), (other, '타인 기록', '타인 기록'),
                                    (uuid4(), None, None)]:
            ports = bind_mvp_ports(memory_service=service, authenticated_user_id=str(user))
            for query, expected in [('', latest), ('유럽 여행', topic)]:
                result = ports.recall_summary(query)
                assert result['retrieval_status'] == ('found' if expected else 'no_match')
                assert [row['content'] for row in result['retrieved_memories']][:1] == ([expected] if expected else [])
    finally:
        subprocess.run([*ctl, 'stop'], check=True)


@pytest.mark.parametrize('legacy_route, summary', [('clarify', True), ('resolve_reference', True), ('clarify', False)])
def test_local_control_pass_keeps_legacy_primary_contract(legacy_route, summary):
    from agent.supervisor.engine.decision.selector import OpenAIDecision
    from agent.supervisor.engine.semantic_contracts import Turn
    from agent.supervisor.planning.semantic.catalog import from_native
    from agent.supervisor.testing.regression.test_local_selection import MODEL

    selector = OpenAIDecision(model='fixture', key='test', mode='structured', selection_model=MODEL)
    selector._request = Mock(side_effect=[
        selection(route=legacy_route), extraction({}, reference=span(), summary_only=summary)])
    route = selector(Turn('s', 't', '이전 상담 목적이 뭐였지?' if summary else '그거 말이야'), from_native())
    assert route.kind == (SUMMARY_ROUTE if summary else legacy_route)
    assert selector._request.call_count == 2


@pytest.mark.parametrize('mode', ['integrated', 'split'])
def test_summary_in_legacy_selector_modes(mode):
    from agent.supervisor.engine.decision.selector import OpenAIDecision
    from agent.supervisor.engine.semantic_contracts import Turn
    from agent.supervisor.planning.semantic.catalog import from_native
    from agent.supervisor.testing.regression.test_staged_decision import first, Transport

    transport = Transport({**first(), 'route': SUMMARY_ROUTE, 'reference': '여행'})
    selector = OpenAIDecision(model='fixture', key='test', mode=mode, opener=transport)
    route = selector(Turn('s', 't', '지난 여행 상담을 요약해줘'), from_native())
    assert route.kind == SUMMARY_ROUTE and route.reference == '여행'
    assert len(transport.calls) == 1
