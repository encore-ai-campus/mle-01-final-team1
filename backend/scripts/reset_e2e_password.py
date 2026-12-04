from getpass import getpass

from sqlalchemy import MetaData, Table, select, update

from services.auth_service import hash_password
from services.database import engine


def main():
    # Q5·Q6 통합 테스트 계정만 변경
    emails = ["e2e-q5q6@example.invalid"]

    metadata = MetaData()
    users = Table("users", metadata, autoload_with=engine)

    # 실제 DB에 계정이 존재하는지 확인
    with engine.connect() as conn:
        existing_emails = set(
            conn.execute(
                select(users.c.email).where(users.c.email.in_(emails))
            ).scalars().all()
        )

    missing = sorted(set(emails) - existing_emails)

    if missing:
        print("존재하지 않는 계정:", missing)
        print("안전을 위해 변경하지 않았습니다.")
        return

    print(f"\n실제 변경 대상: {len(emails)}개 계정")
    print("비밀번호 변경 대상:")

    for email in emails:
        print(" -", email)

    print("\nQ5·Q6 통합 계정의 비밀번호를 재설정합니다.")

    # 비밀번호 입력
    password = getpass("새 비밀번호: ")

    if len(password) < 8:
        print("비밀번호는 8자 이상이어야 합니다.")
        return

    confirm = getpass("비밀번호 다시 입력: ")

    if password != confirm:
        print("비밀번호가 일치하지 않습니다.")
        return

    # 최종 확인
    answer = input(
        "\nQ5·Q6 통합 계정 1개의 비밀번호를 변경할까요? (yes): "
    )

    if answer != "yes":
        print("취소했습니다.")
        return

    password_hash = hash_password(password)

    # 해당 계정의 비밀번호 해시만 변경
    with engine.begin() as conn:
        result = conn.execute(
            update(users)
            .where(users.c.email == emails[0])
            .values(password_hash=password_hash)
        )

        if result.rowcount != 1:
            raise RuntimeError(
                "변경된 계정 수가 예상과 달라 작업을 취소합니다."
            )

    print("\n비밀번호 변경 완료!")
    print("변경된 계정: e2e-q5q6@example.invalid")
    print("다른 사용자 계정과 프로필 데이터는 변경하지 않았습니다.")


if __name__ == "__main__":
    main()