
import argparse
import os
from datetime import date, datetime, timezone

from sqlalchemy import MetaData, Table, insert, select

from services.auth_service import hash_password
from services.database import engine
from agent.supervisor.tools.profile_fields import validate_profile


# E2E evaluation baseline: 2026-11-30
# These are synthetic users, not real customers.
CASES = [
    {
        "code": "q1",
        "birth_date": "2000-01-01",
        "basic": {"employment_status": "employed"},
        "financial": {"monthly_net_income_krw": 2500000},
    },
    {
        "code": "q2",
        # DOB is a placeholder required by users schema.
        "birth_date": "2000-01-01",
        "basic": {},
        "financial": {
            "total_assets_krw": 10000000,
            "available_assets_krw": 10000000,
        },
    },
    {
        "code": "q3",
        "birth_date": "1999-01-01",
        "basic": {"employment_status": "employed"},
        # 2.8M KRW is not known to be gross or net.
        "financial": {},
    },
    {
        "code": "q4",
        "birth_date": "1999-01-01",
        "basic": {
            "region_sido": "전라남도",
            "region_sigungu": "영암군",
        },
        "financial": {},
    },
    {
        "code": "q5q6",
        "birth_date": "1999-01-01",
        "basic": {
            "region_sido": "충청남도",
            "region_sigungu": "아산시",
            "employment_status": "employed",
        },
        # Monthly average remuneration is not necessarily net pay.
        "financial": {},
    },
    {
        "code": "q7",
        "birth_date": "2000-01-01",
        "basic": {
            "region_sido": "서울특별시",
            "region_sigungu": "성동구",
            "employment_status": "employed",
            "goals": [
                {
                    "goal_id": "e2e_q7_travel",
                    "goal_type": "travel",
                    "target_amount_krw": 3000000,
                    "target_date": "2027-11-30",
                    "target_date_precision": "day",
                    "status": "active",
                },
                {
                    "goal_id": "e2e_q7_independence",
                    "goal_type": "independence",
                    "target_amount_krw": 20000000,
                    "target_date": "2028-11-30",
                    "target_date_precision": "day",
                    "status": "active",
                },
            ],
        },
        "financial": {
            "monthly_net_income_krw": 2700000,
            "total_assets_krw": 0,
        },
    },
    {
        "code": "q8",
        "birth_date": "1998-01-01",
        "basic": {
            "region_sido": "서울특별시",
            "region_sigungu": "동작구",
            "employment_status": "employed",
        },
        "financial": {
            "monthly_net_income_krw": 2900000,
            "holdings": [
                {
                    "holding_id": "e2e_q8_savings",
                    "product_type": "savings",
                    "product_name": "우리SUPER주거래적금",
                    "product_ref": "fss:saving:0010001:WR0001F",
                    "principal_krw": 1800000,
                    "monthly_contribution_krw": 300000,
                    "status": "active",
                }
            ],
        },
    },
    {
        "code": "q9",
        "birth_date": "1995-01-01",
        "basic": {
            "region_sido": "서울특별시",
            "region_sigungu": "송파구",
            "employment_status": "employed",
        },
        "financial": {
            "monthly_net_income_krw": 3300000,
            "holdings": [
                {
                    "holding_id": "e2e_q9_savings",
                    "product_type": "savings",
                    "product_name": "푸른 정기적금",
                    "product_ref": "fss:saving:0010356:2001",
                    "principal_krw": 3600000,
                    "monthly_contribution_krw": 300000,
                    "annual_rate_pct": 4.2,
                    "status": "active",
                }
            ],
        },
    },
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Insert synthetic users into the shared database",
    )
    args = parser.parse_args()

    metadata = MetaData()
    users = Table("users", metadata, autoload_with=engine)
    basic = Table("basic_profiles", metadata, autoload_with=engine)
    financial = Table("financial_profiles", metadata, autoload_with=engine)

    # Validate all profiles before writing anything.
    for case in CASES:
        validate_profile("basic_profile", case["basic"])
        validate_profile("financial_profile", case["financial"])

    print("E2E user count:", len(CASES))
    print("Mode:", "APPLY" if args.apply else "DRY RUN")

    for case in CASES:
        print("Prepared:", case["code"])

    if not args.apply:
        print("DRY RUN PASS - No database changes")
        return

    password = os.environ.get("E2E_SEED_PASSWORD")
    if not password:
        raise RuntimeError("Set E2E_SEED_PASSWORD before applying")

    # Hash before beginning the database transaction.
    password_hash = hash_password(password)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # All inserts are committed together or rolled back together.
    with engine.begin() as conn:
        for case in CASES:
            code = case["code"]
            email = f"e2e-{code}@example.invalid"

            existing = conn.execute(
                select(users.c.id).where(users.c.email == email)
            ).scalar_one_or_none()

            if existing is not None:
                # Never overwrite an existing evaluation account.
                print("SKIP existing:", email)
                continue

            result = conn.execute(
                insert(users)
                .values(
                    email=email,
                    nickname=f"E2E-{code}",
                    password_hash=password_hash,
                    birth_date=date.fromisoformat(case["birth_date"]),
                    created_at=now,
                    updated_at=now,
                )
                .returning(users.c.id)
            )
            user_id = result.scalar_one()

            conn.execute(
                insert(basic).values(
                    user_id=user_id,
                    birth_date=date.fromisoformat(
                        case["birth_date"]
                    ),
                    snapshot_at=now,
                    version=1,
                    **case["basic"],
                )
            )

            conn.execute(
                insert(financial).values(
                    user_id=user_id,
                    snapshot_at=now,
                    version=1,
                    **case["financial"],
                )
            )

            print("CREATED:", email)

    print("APPLY COMPLETE")


if __name__ == "__main__":
    main()
