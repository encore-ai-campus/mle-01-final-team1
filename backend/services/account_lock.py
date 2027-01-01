ACCOUNT_LOCK_PREFIX = "finpath_account:"


def account_lock_key(user_id) -> str:
    return f"{ACCOUNT_LOCK_PREFIX}{user_id}"


def acquire_account_lock(cursor, user_id) -> None:
    cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (account_lock_key(user_id),),
    )
