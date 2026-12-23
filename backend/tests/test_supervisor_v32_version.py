"""Versioned Profile proposal regressions: no live DB/LLM or approval write."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent.profile.profile_agent import run_profile_agent
from agent.supervisor.contracts import SupervisorContractError
from agent.supervisor.llm.adapter import parse_decision
from agent.supervisor.nodes.tools import run as run_tools
from agent.supervisor.nodes.finalize import _profile_pending_changes
from agent.supervisor.tools.ports import SupervisorPorts
from agent.supervisor.tools.profile_change_version import PREPARE_FIELDS

NET = "monthly_net_income_krw"
GROSS = "annual_gross_income_krw"
SAVE = "세후 월급 350만 원으로 저장해 줘"


def rows(fields, *, fin_version=3, basic_version=7, absent=()):
    values = {"basic_profile": {"goals": []},
              "financial_profile": {NET: 3000000, GROSS: 42000000,
                                    "monthly_living_expenses_krw": 1000000,
                                    "monthly_debt_payment_krw": 0}}
    result = {}
    for path in fields:
        domain, key = path.split(".")
        if domain in absent:
            continue
        version = fin_version if domain == "financial_profile" else basic_version
        result.setdefault(domain, {"version": version})[key] = deepcopy(values[domain].get(key))
    return result


def prepare_request(instruction=SAVE, *, temporary=False, change=True):
    return {"operation": "prepare", "instruction": instruction,
            "is_temporary": temporary, "change_requested": change}


def invoke(ports, args=None, source=None, observations=None):
    state = {"source": deepcopy(source or {}), "observations": deepcopy(observations or []),
             "decision": {"kind": "call_tool", "tool_name": "profile_agent", "tool_input": args or prepare_request()},
             "tool_calls": len(observations or [])}
    return run_tools(SimpleNamespace(ports=ports, max_tool_calls=8), state)["observations"]


def test_version_captured_before_candidate_and_no_finalize_reread():
    live = {"version": 3}
    reader = Mock(side_effect=lambda fields: rows(fields, fin_version=live["version"]))
    def agent(payload):
        assert payload["current_profile"]["financial_profile"]["version"] == 3
        # Simulate a concurrent DB update during the Agent's preparation.
        live["version"] = 4
        return run_profile_agent(payload)
    ports = SupervisorPorts(profile_agent=agent, get_profile_change_snapshot=reader)
    obs = invoke(ports)
    result = _profile_pending_changes(obs, {})["financial_profile_changes"][0]
    assert result["expected_version"] == 3
    assert result["value"] == 3500000 and result["field"] == NET
    assert result["status"] == "needs_confirmation"
    assert result["change_id"].startswith("change_")
    assert live["version"] == 4
    reader.assert_called_once_with(list(PREPARE_FIELDS))
    # Registration must compare 3, not the new 4. No DB approval is done by Supervisor.
    assert result["expected_version"] != live["version"]


def test_goal_uses_creation_time_goals_even_when_main_state_not_loaded():
    ports = SupervisorPorts(profile_agent=run_profile_agent,
                            get_profile_change_snapshot=lambda fields: rows(fields))
    obs = invoke(ports, prepare_request("비상금 1,000만 원 목표 추가해 줘"))
    change = _profile_pending_changes(obs, {})["basic_profile_changes"][0]
    assert change["expected_version"] == 7
    assert change["field"] == "goals"
    assert change["value"][0]["target_amount_krw"] == 10000000


@pytest.mark.parametrize("version", [0, -1, True, "3", None])
def test_bad_db_version_is_not_an_approval_candidate(version):
    reader = Mock(side_effect=lambda fields: rows(fields, fin_version=version))
    agent = Mock(side_effect=run_profile_agent)
    obs = invoke(SupervisorPorts(profile_agent=agent, get_profile_change_snapshot=reader))
    assert obs[-1]["result"]["error_code"] == "profile_change_snapshot_invalid"
    assert _profile_pending_changes(obs, {}) == {}
    agent.assert_not_called()


def test_no_versioned_port_cannot_use_untrusted_main_state_version():
    obs = invoke(SupervisorPorts(profile_agent=run_profile_agent),
                 source={"financial_profile": {"version": 99, NET: 3000000}})
    assert obs[-1]["result"]["error_code"] == "profile_change_snapshot_unavailable"
    assert _profile_pending_changes(obs, {}) == {}


def test_missing_row_never_assumes_version_one():
    obs = invoke(SupervisorPorts(profile_agent=run_profile_agent,
                                 get_profile_change_snapshot=lambda fields: rows(fields, absent=("financial_profile",))))
    assert obs[-1]["result"]["error_code"] == "profile_change_version_unavailable"
    assert _profile_pending_changes(obs, {}) == {}


def test_db_failure_redacts_exception_and_blocks_changes():
    obs = invoke(SupervisorPorts(profile_agent=run_profile_agent,
                                 get_profile_change_snapshot=Mock(side_effect=RuntimeError("private db password"))))
    assert obs[-1]["result"] == {"status": "failed", "error_code": "profile_change_snapshot_failed"}
    assert _profile_pending_changes(obs, {}) == {}


def test_stale_loaded_profile_rejected_before_output():
    source = {"financial_profile": {"version": 2, NET: 3000000}}
    obs = invoke(SupervisorPorts(profile_agent=run_profile_agent,
                                 get_profile_change_snapshot=lambda fields: rows(fields)), source=source)
    assert obs[-1]["result"]["error_code"] == "profile_change_version_conflict"
    assert _profile_pending_changes(obs, source) == {}
    assert source["financial_profile"]["version"] == 2


def test_forged_agent_version_rejected_before_seal():
    def agent(payload):
        result = run_profile_agent(payload)
        result["changes"][0]["expected_version"] = 999
        return result
    obs = invoke(SupervisorPorts(profile_agent=agent, get_profile_change_snapshot=lambda fields: rows(fields)))
    assert obs[-1]["result"]["error_code"] == "profile_result_invalid"
    assert _profile_pending_changes(obs, {}) == {}


def test_finalize_refuses_candidate_without_internal_baseline():
    ports = SupervisorPorts(profile_agent=run_profile_agent, get_profile_change_snapshot=lambda fields: rows(fields))
    obs = invoke(ports)
    obs[-1].pop("change_baseline")
    with pytest.raises(SupervisorContractError, match="profile_change_version_unavailable"):
        _profile_pending_changes(obs, {})


def test_finalize_refuses_mixed_domain_versions():
    reader = Mock(side_effect=lambda fields: rows(fields, fin_version=3 + reader.call_count - 1))
    ports = SupervisorPorts(profile_agent=run_profile_agent, get_profile_change_snapshot=reader)
    first = invoke(ports)
    second = invoke(ports, prepare_request("세전 연봉 4,500만 원으로 저장해 줘"), observations=first)
    with pytest.raises(SupervisorContractError, match="profile_change_version_conflict"):
        _profile_pending_changes(second, {})
    assert reader.call_count == 2


def test_duplicate_prepare_reuses_same_snapshot_and_candidate_id():
    reader = Mock(side_effect=lambda fields: rows(fields))
    ports = SupervisorPorts(profile_agent=run_profile_agent, get_profile_change_snapshot=reader)
    first = invoke(ports)
    second = invoke(ports, observations=first)
    assert first[-1] == second[-1]
    assert len(_profile_pending_changes(second, {})["financial_profile_changes"]) == 1
    assert reader.call_count == 1


@pytest.mark.parametrize("temporary", [True, False])
def test_temporary_and_one_off_do_not_query_versions(temporary):
    reader = Mock(side_effect=AssertionError("no DB version lookup for consultation"))
    obs = invoke(SupervisorPorts(profile_agent=run_profile_agent, get_profile_change_snapshot=reader),
                 prepare_request("세후 월급 350만 원으로 계산해 줘", temporary=temporary, change=False))
    assert obs[-1]["result"]["profile"]["financial_profile"][NET] == 3500000
    assert _profile_pending_changes(obs, {}) == {}
    reader.assert_not_called()


def test_model_cannot_supply_expected_version():
    args = prepare_request(); args["expected_version"] = 999
    with pytest.raises(SupervisorContractError):
        parse_decision({"kind": "call_tool", "reason": "변경 준비", "tool_name": "profile_agent", "tool_input": args})


def test_versioned_db_projection_is_one_read_per_domain_and_scoped():
    """Existing reflected Profile tables, real SQLAlchemy SELECT, no live DB."""
    import sys
    from types import ModuleType
    from unittest.mock import MagicMock, patch
    from uuid import uuid4
    from sqlalchemy import Table, Column, MetaData, Integer, Uuid, JSON
    from agent.profile import __name__ as profile_package_name
    from agent.supervisor.tools.profile_read_adapter import build_profile_change_reader

    metadata = MetaData()
    basic = Table("basic_profiles", metadata, Column("user_id", Uuid),
                  Column("version", Integer), Column("goals", JSON))
    financial = Table("financial_profiles", metadata, Column("user_id", Uuid),
                      Column("version", Integer), Column(NET, Integer))
    # Same shape as the real service: TABLES holds lazy table factories, not Table objects.
    db_module = ModuleType(profile_package_name + ".profile_db_service")
    db_module.TABLES = {"basic_profile": lambda: basic, "financial_profile": lambda: financial}
    session = MagicMock()
    context = MagicMock()
    context.__enter__.return_value = session
    db_module.SessionLocal = Mock(return_value=context)
    session.execute.return_value.mappings.return_value.one_or_none.side_effect = [
        {NET: 3000000, "version": 3}, {"goals": [], "version": 7}, None]
    import agent.profile as profile_package
    uid = uuid4()
    with patch.dict(sys.modules, {db_module.__name__: db_module}), patch.object(profile_package, "profile_db_service", db_module, create=True):
        reader = build_profile_change_reader(SimpleNamespace(), authenticated_user_id=uid)
        result = reader([f"financial_profile.{NET}", "basic_profile.goals"])
        assert result == {"financial_profile": {NET: 3000000, "version": 3},
                          "basic_profile": {"goals": [], "version": 7}}
        assert session.execute.call_count == 2
        for call, keys in zip(session.execute.call_args_list, [[NET, "version"], ["goals", "version"]]):
            stmt = call.args[0]
            assert list(stmt.selected_columns.keys()) == keys
            assert uid in stmt.compile().params.values()
            assert stmt.is_select
        assert reader([f"financial_profile.{NET}"]) == {}
        with pytest.raises(SupervisorContractError):
            reader(["financial_profile.version"])
        assert session.execute.call_count == 3
        session.commit.assert_not_called()
        session.add.assert_not_called()


def test_profile_owned_versioned_reader_takes_priority_without_fallback():
    from uuid import uuid4
    from agent.supervisor.tools.profile_read_adapter import build_profile_change_reader
    fields = [f"financial_profile.{NET}"]
    service = SimpleNamespace(get_profile_change_snapshot=Mock(return_value=rows(fields)))
    read = build_profile_change_reader(service, authenticated_user_id=uuid4())
    assert read(fields) == rows(fields)
    service.get_profile_change_snapshot.assert_called_once_with(fields)
    service.get_profile_change_snapshot.side_effect = RuntimeError("provider failure")
    with pytest.raises(RuntimeError, match="provider failure"):
        read(fields)
    with pytest.raises(TypeError):
        build_profile_change_reader(service, authenticated_user_id="unverified")


def test_authenticated_binding_legacy_profile_and_sqlite_snapshot():
    """Exercise the real Supervisor binding and existing Agent on a local test DB.

    The legacy Profile service deliberately has no versioned read method. Its
    reflected tables/session are represented by equivalent SQLAlchemy fixtures.
    """
    import sys
    from types import ModuleType
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import Table, Column, MetaData, Integer, Uuid, JSON, create_engine, event
    from sqlalchemy.orm import sessionmaker
    import agent.profile as profile_package
    from agent.supervisor.tools.integration import bind_authenticated_ports

    uid, other = uuid4(), uuid4()
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    basic = Table("basic_profiles", metadata, Column("user_id", Uuid, primary_key=True),
                  Column("version", Integer), Column("goals", JSON))
    financial = Table("financial_profiles", metadata, Column("user_id", Uuid, primary_key=True),
                      Column("version", Integer), Column(NET, Integer), Column(GROSS, Integer),
                      Column("monthly_living_expenses_krw", Integer), Column("monthly_debt_payment_krw", Integer))
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(basic.insert(), [{"user_id": uid, "version": 7, "goals": []},
                                      {"user_id": other, "version": 88, "goals": []}])
        conn.execute(financial.insert(), [
            {"user_id": uid, "version": 3, NET: 3000000, GROSS: 42000000,
             "monthly_living_expenses_krw": 1000000, "monthly_debt_payment_krw": 0},
            {"user_id": other, "version": 99, NET: 9000000, GROSS: 120000000,
             "monthly_living_expenses_krw": 7000000, "monthly_debt_payment_krw": 5000000},
        ])
    statements = []
    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)
    event.listen(engine, "before_cursor_execute", capture)
    class LegacyProfileService:
        def __init__(self, *, authenticated_user_id):
            assert authenticated_user_id == uid
        def get_profile_fields(self, fields):
            raise AssertionError("ordinary field read is unnecessary for the explicit candidate")
    db_module = ModuleType("agent.profile.profile_db_service")
    db_module.ProfileDBService = LegacyProfileService
    db_module.TABLES = {"basic_profile": lambda: basic, "financial_profile": lambda: financial}
    db_module.SessionLocal = sessionmaker(bind=engine)
    memory_module = ModuleType("agent.memory.postgres_memory_service")
    memory_module.PostgresMemoryService = lambda: SimpleNamespace()
    try:
        with patch.dict(sys.modules, {db_module.__name__: db_module, memory_module.__name__: memory_module}), \
                patch.object(profile_package, "profile_db_service", db_module, create=True):
            ports = bind_authenticated_ports(authenticated_user_id=uid)
            # A consultation must not use the versioned reader at all.
            temporary = invoke(ports, prepare_request("세후 월급 350만 원으로 계산해 줘", temporary=True, change=False))
            assert temporary[-1]["result"]["profile"]["financial_profile"][NET] == 3500000
            assert statements == []
            obs = invoke(ports)
            candidate = _profile_pending_changes(obs, {})["financial_profile_changes"][0]
            assert candidate["expected_version"] == 3
            assert candidate["value"] == 3500000
            assert len(statements) == 2 and all(s.lstrip().upper().startswith("SELECT") for s in statements)
    finally:
        engine.dispose()
