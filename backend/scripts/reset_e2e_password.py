
from getpass import getpass

from sqlalchemy import MetaData, Table, select, update

from services.auth_service import hash_password
from services.database import engine


def main():
    # Q1은 제외하고 Q2~Q9만 변경
    emails = [
        f"e2e-q{i}@example.invalid"
        for i in range(2, 10)
    ]

    metadata = MetaData()
    users = Table("users", metadata, autoload_with=engine)

    # 실제 DB에 존재하는 계정인지 확인
    with engine.connect() as conn:
        existing_emails = set(
            conn.execute(
                select(users.c.email).where(users.c.email.in_(emails))
            ).scalars().all()
        )

    missing = sorted(set(emails) - existing_emails)

    if missing:
        print("존재하지 않는 계정:", missing)

    emails = sorted(existing_emails)

    if not emails:
        print("변경할 계정이 없습니다.")
        return

    print(f"실제 변경 대상: {len(emails)}개 계정")

    print("비밀번호 변경 대상:")
    for email in emails:
        print(" -", email)

    print("\nQ2~Q9에 동일한 비밀번호를 설정합니다.")

    password = getpass("새 비밀번호: ")

    if len(password) < 8:
        print("비밀번호는 8자 이상이어야 합니다.")
        return

    confirm = getpass("비밀번호 다시 입력: ")

    if password != confirm:
        print("비밀번호가 일치하지 않습니다.")
        return

    answer = input("8개 계정의 비밀번호를 변경할까요? (yes): ")

    if answer != "yes":
        print("취소했습니다.")
        return

    password_hash = hash_password(password)

    # Q2~Q9의 비밀번호 해시만 변경
    with engine.begin() as conn:
        result = conn.execute(
            update(users)
            .where(users.c.email.in_(emails))
            .values(password_hash=password_hash)
        )

        if result.rowcount != len(emails):
            raise RuntimeError(
                "변경된 계정 수가 예상과 달라 작업을 취소합니다."
            )

    print("\n비밀번호 변경 완료!")
    print(f"변경된 계정: {len(emails)}개")
    print("Q1 및 다른 사용자 계정은 변경하지 않았습니다.")


if __name__ == "__main__":
    main()
