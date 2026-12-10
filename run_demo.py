"""Run the Vercel simulation locally with a dedicated SQLite database."""

import argparse
import json
import os
from pathlib import Path
from secrets import token_urlsafe


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port harus 1–65535")

    root = Path(__file__).resolve().parent
    os.chdir(root)
    origin = f"http://127.0.0.1:{args.port}"
    os.environ.update({
        "APP_ENV": "development",
        "AUTH_ORIGIN": origin,
        "DATABASE_URL": "sqlite:///data/demo-local.db",
        "SURABAYASAMBAT_DEMO_SEED": "1",
        "VERCEL": "0",
    })

    import uvicorn
    from sqlalchemy import select

    from app.config import get_settings
    from app.database.migrate import upgrade_database
    from app.database.models import StaffAccount
    from app.database.session import SessionLocal
    from app.domain import UserRole
    from app.staff import AccountCreate, new_account

    settings = get_settings()
    upgrade_database(settings)
    credentials_file = settings.data_dir / "demo-local-credentials.json"
    roles = {"demo-admin": UserRole.ADMIN, "demo-petugas": UserRole.FIELD_OFFICER}
    with SessionLocal.begin() as db:
        existing = set(db.scalars(select(StaffAccount.username).where(StaffAccount.username.in_(roles))))
        if not credentials_file.exists():
            if existing:
                parser.error("File kredensial demo lokal hilang. Pulihkan file tersebut atau gunakan database demo baru.")
            with credentials_file.open("x", encoding="utf-8") as credentials_stream:
                json.dump({username: token_urlsafe(16) for username in roles}, credentials_stream, indent=2)
        credentials = json.loads(credentials_file.read_text(encoding="utf-8"))
        for username, role in roles.items():
            if username not in existing:
                account = AccountCreate(username=username, name="Superadmin Demo" if role == UserRole.ADMIN else "Petugas Demo")
                db.add(new_account(account, credentials[username], role, temporary=False))

    print(f"Demo lokal: {origin}/login", flush=True)
    print(f"Pelacakan publik: {origin}/lacak?demo=1", flush=True)
    print(f"Akun lokal: {credentials_file}", flush=True)
    uvicorn.run("api.hosted:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
