from uuid import UUID

from sqlalchemy import delete, select, text

from services.auth_service import verify_password
from services.database import SessionLocal, reflected_table


class AccountDeletionError(Exception):
    """Base error for an authenticated account deletion attempt."""


class AccountNotFoundError(AccountDeletionError):
    pass


class InvalidCurrentPasswordError(AccountDeletionError):
    pass


def _account_lock_key(user_id: UUID) -> str:
    return f"finpath_account:{user_id}"


def delete_user_account(authenticated_user_id: UUID, password: str) -> None:
    """Hard-delete one authenticated account in a single PostgreSQL transaction."""
    try:
        user_id = UUID(str(authenticated_user_id))
    except (TypeError, ValueError, AttributeError) as exc:
        raise AccountNotFoundError from exc

    users = reflected_table("users")
    child_tables = (
        reflected_table("profile_change_requests"),
        reflected_table("profile_contract_snapshots"),
        reflected_table("memories"),
        reflected_table("basic_profiles"),
        reflected_table("financial_profiles"),
    )

    with SessionLocal.begin() as db:
        # The same lock is taken by every server-side memory writer.  This
        # closes the race where an in-flight consultation could recreate an
        # orphan memory after the user row has been removed.
        db.execute(
            text(
                "SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"
            ),
            {"lock_key": _account_lock_key(user_id)},
        )

        user = db.execute(
            select(users)
            .where(users.c.id == user_id)
            .with_for_update()
        ).mappings().one_or_none()

        if user is None:
            raise AccountNotFoundError

        try:
            password_matches = verify_password(password, user["password_hash"])
        except (TypeError, ValueError):
            password_matches = False

        if not password_matches:
            raise InvalidCurrentPasswordError

        for table in child_tables:
            owner_id = str(user_id) if table.name == "memories" else user_id
            db.execute(delete(table).where(table.c.user_id == owner_id))

        deleted = db.execute(
            delete(users).where(users.c.id == user_id)
        )
        if deleted.rowcount != 1:
            raise AccountNotFoundError
