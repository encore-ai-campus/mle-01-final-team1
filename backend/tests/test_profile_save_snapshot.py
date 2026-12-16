from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import MetaData, Table, Column, Integer, String

from agent.profile import profile_db_service as module
from agent.profile.profile_db_service import ProfileDBService


INCOME = "financial_profile.monthly_net_income_krw"
ASSETS = "financial_profile.total_assets_krw"
SIDO = "basic_profile.region_sido"
SIGUNGU = "basic_profile.region_sigungu"


@pytest.fixture
def setup_db(monkeypatch):
    metadata = MetaData()

    basic = Table(
        "basic_profiles",
        metadata,
        Column("user_id", String),
        Column("version", Integer),
        Column("region_sido", String),
        Column("region_sigungu", String),
    )

    financial = Table(
        "financial_profiles",
        metadata,
        Column("user_id", String),
        Column("version", Integer),
        Column("monthly_net_income_krw", Integer),
        Column("total_assets_krw", Integer),
    )

    session = MagicMock()
    factory = MagicMock()

    factory.return_value.__enter__.return_value = session

    monkeypatch.setattr(module, "SessionLocal", factory)
    monkeypatch.setattr(
        module,
        "TABLES",
        {
            "basic_profile": lambda: basic,
            "financial_profile": lambda: financial,
        },
    )

    service = ProfileDBService(uuid4())

    return service, session, factory


def set_row(session, row):
    session.execute.return_value.mappings.return_value.one_or_none.return_value = row


# 1. Existing profile

@pytest.mark.parametrize("version", [1, 3, 10])
def test_existing_profile(setup_db, version):
    service, session, _ = setup_db

    set_row(session, {
        "version": version,
        "monthly_net_income_krw": 2500000,
    })

    result = service.get_profile_save_snapshot([INCOME])

    assert result == {
        "user_id": str(service.user_id),
        "profiles": {
            "financial_profile": {
                "monthly_net_income_krw": 2500000,
            },
        },
        "versions": {
            "financial_profile": version,
        },
    }


# 2. New user without profile row

def test_missing_profile_row(setup_db):
    service, session, _ = setup_db

    set_row(session, None)

    result = service.get_profile_save_snapshot([INCOME])

    assert result == {
        "user_id": str(service.user_id),
        "profiles": {
            "financial_profile": {
                "monthly_net_income_krw": None,
            },
        },
        "versions": {
            "financial_profile": None,
        },
    }


# 3. Existing row with NULL field

def test_existing_null_field(setup_db):
    service, session, _ = setup_db

    set_row(session, {
        "version": 4,
        "monthly_net_income_krw": None,
    })

    result = service.get_profile_save_snapshot([INCOME])

    assert result["profiles"]["financial_profile"] == {
        "monthly_net_income_krw": None,
    }

    assert result["versions"]["financial_profile"] == 4


# 4. Multiple fields in one domain

def test_multiple_fields(setup_db):
    service, session, _ = setup_db

    set_row(session, {
        "version": 2,
        "monthly_net_income_krw": 3000000,
        "total_assets_krw": 10000000,
    })

    result = service.get_profile_save_snapshot([
        INCOME, ASSETS,
    ])

    assert result["profiles"]["financial_profile"] == {
        "monthly_net_income_krw": 3000000,
        "total_assets_krw": 10000000,
    }

    assert session.execute.call_count == 1


# 5. Both profile domains

def test_both_domains(setup_db):
    service, session, _ = setup_db

    session.execute.return_value.mappings.return_value.one_or_none.side_effect = [
        {
            "version": 2,
            "region_sido": "서울특별시",
            "region_sigungu": "마포구",
        },
        {
            "version": 5,
            "monthly_net_income_krw": 3000000,
        },
    ]

    result = service.get_profile_save_snapshot([
        SIDO, SIGUNGU, INCOME,
    ])

    assert result["versions"] == {
        "basic_profile": 2,
        "financial_profile": 5,
    }

    assert result["profiles"]["basic_profile"] == {
        "region_sido": "서울특별시",
        "region_sigungu": "마포구",
    }

    assert result["profiles"]["financial_profile"] == {
        "monthly_net_income_krw": 3000000,
    }

    assert session.execute.call_count == 2


# 6. One domain missing

def test_one_domain_missing(setup_db):
    service, session, _ = setup_db

    session.execute.return_value.mappings.return_value.one_or_none.side_effect = [
        None,
        {
            "version": 3,
            "monthly_net_income_krw": 3000000,
        },
    ]

    result = service.get_profile_save_snapshot([
        SIDO, INCOME,
    ])

    assert result["versions"] == {
        "basic_profile": None,
        "financial_profile": 3,
    }

    assert result["profiles"]["basic_profile"] == {
        "region_sido": None,
    }


# 7. Invalid versions

@pytest.mark.parametrize(
    "version",
    [None, 0, -1, True, "3", 1.5],
)
def test_invalid_version(setup_db, version):
    service, session, _ = setup_db

    set_row(session, {
        "version": version,
        "monthly_net_income_krw": 3000000,
    })

    with pytest.raises(ValueError, match="Invalid profile version"):
        service.get_profile_save_snapshot([INCOME])


# 8. Database failure

def test_database_failure(setup_db):
    service, session, _ = setup_db

    session.execute.side_effect = RuntimeError(
        "Database unavailable"
    )

    with pytest.raises(RuntimeError):
        service.get_profile_save_snapshot([INCOME])


# 9. Unsupported fields

@pytest.mark.parametrize(
    "field",
    [
        "basic_profile.age",
        "basic_profile.goals",
        "basic_profile.risk_tolerance",
        "financial_profile.holdings",
        "financial_profile.liabilities",
        "financial_profile.policy_benefits",
        "financial_profile.version",
    ],
)
def test_unsupported_field(setup_db, field):
    service, session, _ = setup_db

    with pytest.raises(ValueError):
        service.get_profile_save_snapshot([field])

    session.execute.assert_not_called()


# 10. Authenticated owner filtering

def test_authenticated_owner_filter(setup_db):
    service, session, _ = setup_db

    set_row(session, None)

    service.get_profile_save_snapshot([INCOME])

    statement = session.execute.call_args.args[0]
    params = statement.compile().params

    assert "user_id" in str(statement)
    assert service.user_id in params.values()


# 11. Read-only operation

def test_read_only(setup_db):
    service, session, _ = setup_db

    set_row(session, None)

    service.get_profile_save_snapshot([INCOME])

    statement = session.execute.call_args.args[0]

    assert statement.is_select
    session.commit.assert_not_called()
    session.add.assert_not_called()
    session.flush.assert_not_called()


# 12. Empty request

def test_empty_request(setup_db):
    service, session, factory = setup_db

    assert service.get_profile_save_snapshot([]) == {
        "user_id": str(service.user_id),
        "profiles": {},
        "versions": {},
    }

    factory.assert_not_called()
    session.execute.assert_not_called()

