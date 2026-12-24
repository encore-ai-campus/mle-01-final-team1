from uuid import uuid4

import pytest

from agent.profile.profile_db_service import ProfileReadSession
from agent.supervisor.services.profile_read_adapter import build_profile_reader


INCOME = "financial_profile.monthly_net_income_krw"
DEBT = "financial_profile.monthly_debt_payment_krw"
HOLDINGS = "financial_profile.holdings"
LIABILITIES = "financial_profile.liabilities"


class FakeProfileDB:
    def __init__(self):
        self.user_id = uuid4()
        self.profile_calls = []
        self.save_calls = []
        self.contract_calls = []
        self.fail_profile = False

    def begin_read_session(self):
        return ProfileReadSession(self)

    def get_profile_fields(self, fields):
        self.profile_calls.append(list(fields))
        if self.fail_profile:
            raise RuntimeError("db unavailable")
        values = {
            INCOME: 3_000_000,
            DEBT: 0,
        }
        result = {}
        for field in fields:
            domain, name = field.split(".", 1)
            result.setdefault(domain, {})[name] = values.get(field)
        return result

    def get_profile_save_snapshot(self, fields):
        self.save_calls.append(list(fields))
        result = {"user_id": str(self.user_id), "profiles": {}, "versions": {}}
        for field in fields:
            domain, name = field.split(".", 1)
            result["profiles"].setdefault(domain, {})[name] = 3_000_000 if field == INCOME else 0
            result["versions"][domain] = 4
        return result

    def get_contract_snapshot(self, fields=None, as_of=None):
        fields = list(fields or [HOLDINGS, LIABILITIES])
        self.contract_calls.append(fields)
        values = {"holdings": [], "liabilities": [], "policy_benefits": []}
        return {
            "status": "ok",
            "baseline_ref": "baseline-1",
            "profile": {"financial_profile": {
                field.split(".", 1)[1]: values[field.split(".", 1)[1]]
                for field in fields
            }},
            "field_status": {field: "available" for field in fields},
        }


def test_regular_reads_are_cached_per_field_and_missing_reads_are_not_errors():
    service = FakeProfileDB()
    session = service.begin_read_session()

    assert session.get_profile_fields([INCOME]) == {
        "financial_profile": {"monthly_net_income_krw": 3_000_000}
    }
    assert session.get_profile_fields([INCOME, DEBT]) == {
        "financial_profile": {
            "monthly_net_income_krw": 3_000_000,
            "monthly_debt_payment_krw": 0,
        }
    }

    assert service.profile_calls == [[INCOME], [DEBT]]


def test_save_snapshot_hydrates_later_profile_read_and_invalidate_refreshes():
    service = FakeProfileDB()
    session = service.begin_read_session()

    snapshot = session.get_profile_save_snapshot([INCOME])
    assert snapshot["versions"] == {"financial_profile": 4}
    assert session.get_profile_fields([INCOME])["financial_profile"]["monthly_net_income_krw"] == 3_000_000
    assert service.save_calls == [[INCOME]]
    assert service.profile_calls == []

    session.invalidate()
    session.get_profile_fields([INCOME])
    assert service.profile_calls == [[INCOME]]


def test_contract_snapshot_reuses_only_a_covering_snapshot():
    service = FakeProfileDB()
    session = service.begin_read_session()

    session.get_contract_snapshot([HOLDINGS, LIABILITIES])
    session.get_contract_snapshot([HOLDINGS, LIABILITIES])
    session.get_contract_snapshot([HOLDINGS])
    session.get_contract_snapshot([HOLDINGS])

    assert service.contract_calls == [[HOLDINGS, LIABILITIES], [HOLDINGS]]

    session.get_contract_snapshot([HOLDINGS, "financial_profile.policy_benefits"])
    assert service.contract_calls == [
        [HOLDINGS, LIABILITIES],
        [HOLDINGS],
        [HOLDINGS, "financial_profile.policy_benefits"],
    ]


def test_failed_profile_read_is_not_cached():
    service = FakeProfileDB()
    session = service.begin_read_session()
    service.fail_profile = True

    with pytest.raises(RuntimeError):
        session.get_profile_fields([INCOME])
    with pytest.raises(RuntimeError):
        session.get_profile_fields([INCOME])

    assert service.profile_calls == [[INCOME], [INCOME]]


def test_supervisor_profile_reader_reuses_request_session():
    service = FakeProfileDB()
    reader = build_profile_reader(service)

    first = reader([INCOME])
    second = reader([INCOME])

    assert first == second
    assert service.profile_calls == [[INCOME]]


def test_sessions_do_not_share_user_values():
    service = FakeProfileDB()
    first = service.begin_read_session()
    second = service.begin_read_session()

    first.get_profile_fields([INCOME])
    second.get_profile_fields([INCOME])

    assert service.profile_calls == [[INCOME], [INCOME]]
