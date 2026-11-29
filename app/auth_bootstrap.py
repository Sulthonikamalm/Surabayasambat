"""Create the initial Superadmin interactively."""

import argparse
from getpass import getpass

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database import session
from app.database.migrate import upgrade_database
from app.database.models import StaffAccount
from app.domain import UserRole
from app.staff import AccountCreate, Password, new_account


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("--name", default="Superadmin")
    args = parser.parse_args()
    try:
        account = AccountCreate(username=args.username, name=args.name)
        password = TypeAdapter(Password).validate_python(getpass("Kata sandi Superadmin: "))
    except ValidationError:
        parser.exit(2, "Pastikan nama pengguna valid dan kata sandi 12–128 karakter.\n")
    if password != getpass("Konfirmasi kata sandi: "):
        parser.exit(2, "Konfirmasi kata sandi berbeda.\n")
    settings = get_settings()
    upgrade_database(settings)
    with session.SessionLocal() as db:
        if db.scalar(select(StaffAccount.id).where(StaffAccount.role == UserRole.ADMIN)):
            parser.exit(2, "Akun Superadmin sudah tersedia.\n")
        db.add(new_account(account, password, UserRole.ADMIN, temporary=False))
        try:
            db.commit()
        except IntegrityError:
            parser.exit(2, "Nama pengguna sudah digunakan.\n")
    print(f"Superadmin {account.username} siap digunakan.")


if __name__ == "__main__":
    main()
