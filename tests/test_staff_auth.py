import asyncio
from datetime import timedelta

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text, update

from app.auth import COOKIE
from app.config import Settings
from app.database import session
from app.database.models import StaffSession, utcnow
from app.domain import UserRole
from app.main import create_app
from app.staff import AccountCreate, new_account
from test_partner_workflow import _finding

ORIGIN = "https://staff.test"
ADMIN_PASSWORD = "admin-example-passphrase"
FIELD_PASSWORD = "field-example-passphrase"


def test_staff_login_and_permissions(project_root, tmp_path):
    async def scenario():
        settings = Settings(project_root=project_root, database_url=f"sqlite:///{tmp_path / 'staff.db'}",
                            auth_origin=ORIGIN, scheduler_enabled=False, external_geocoding_enabled=False,
                            llm_provider="rule_based")
        app = create_app(settings)
        async with app.router.lifespan_context(app):
            with session.SessionLocal() as db:
                db.add(new_account(AccountCreate(username="root", name="Admin"), ADMIN_PASSWORD, UserRole.ADMIN, temporary=False))
                db.commit()

            def client():
                return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN})

            async with client() as admin, client() as field:
                forged = {"X-User-Role": "ADMIN", "X-User-Id": "root"}
                for route in ("/api/cases", "/api/findings", "/api/events", "/api/comments", "/api/export-csv"):
                    assert (await field.get(route, headers=forged)).status_code == 401
                landing = await field.get("/")
                assert landing.status_code == 200 and 'href="/login"' in landing.text and 'id="app-content"' not in landing.text
                assert (await field.get("/dashboard")).headers["location"] == "/login"
                assert (await field.get("/account")).headers["location"] == "/login"
                response = await admin.post("/api/auth/login", json={"username": "ROOT", "password": ADMIN_PASSWORD})
                assert response.status_code == 200, response.text
                assert all(flag in response.headers["set-cookie"].lower() for flag in ("httponly", "secure", "samesite=lax"))
                admin_landing = await admin.get("/")
                assert admin_landing.status_code == 200 and 'href="/login"' in admin_landing.text and 'id="app-content"' not in admin_landing.text
                admin_dashboard = await admin.get("/dashboard")
                assert admin_dashboard.status_code == 200 and 'id="app-content"' in admin_dashboard.text
                assert (await admin.get("/login")).headers["location"] == "/dashboard"

                def payload(username):
                    return {"username": username, "name": username.title()}

                assert (await admin.post("/api/admin/users", json=payload("budi"), headers={"Origin": "https://other.test"})).status_code == 403
                created = await admin.post("/api/admin/users", json=payload("budi"))
                assert created.status_code == 201, created.text
                budi = created.json()
                other = (await admin.post("/api/admin/users", json=payload("wati"))).json()
                assert (await admin.post("/api/admin/users", json=payload("budi"))).status_code == 409
                path = f"/api/admin/users/{budi['account']['id']}"
                assert (await field.post("/api/auth/login", json={"username": "budi", "password": budi["temporary_password"]})).status_code == 200
                assert (await field.get("/api/field-tasks")).status_code == 403
                assert (await field.get("/dashboard")).headers["location"] == "/account"
                response = await field.post("/api/auth/change-password", json={
                    "current_password": budi["temporary_password"], "new_password": FIELD_PASSWORD})
                assert response.status_code == 200, response.text
                assert response.json()["must_change_password"] is False
                field_landing = await field.get("/")
                assert field_landing.status_code == 200 and 'id="app-content"' not in field_landing.text
                assert (await field.get("/dashboard")).headers["location"] == "/tugas-saya"
                assert (await field.get("/login")).headers["location"] == "/tugas-saya"
                assert (await field.get("/api/admin/users", headers=forged)).status_code == 403
                assert (await field.get("/api/cases")).status_code == 403

                async def assign(comment, *, account_id=None, team=None):
                    finding = await _finding(admin, comment)
                    assert (await admin.post(f"/api/findings/{finding}/desk-review",
                                             json={"action": "SENT_FOR_FIELD_CHECK"})).status_code == 200
                    endpoint = f"/api/findings/{finding}/assign-field-check"
                    base = {"assigned_unit": "Dinas"}
                    assert (await admin.post(endpoint, json={**base, "assigned_to": "missing"})).status_code == 409
                    response = await admin.post(endpoint, json={**base, "assigned_to": account_id, "assigned_team": team})
                    assert response.status_code == 200, response.text
                    return response.json()["field_task"]["id"]

                own = await assign("Mohon perbaiki jalan berlubang di Jalan Ngagel.", account_id=budi["account"]["id"])
                someone_elses = await assign("Mohon perbaiki jalan berlubang di Jalan Diponegoro.", account_id=other["account"]["id"])
                team_only = await assign("Mohon perbaiki jalan berlubang di Jalan Darmo.", team="Tim A")
                assert [item["id"] for item in (await field.get("/api/field-tasks")).json()] == [own]
                for hidden in (someone_elses, team_only):
                    assert (await field.get(f"/api/field-tasks/{hidden}")).status_code == 403
                    assert (await field.post(f"/api/field-tasks/{hidden}/start")).status_code == 403
                assert (await field.post(f"/api/field-tasks/{own}/start")).status_code == 200
                assert (await field.post(f"/api/field-tasks/{own}/complete",
                                         json={"result": "INCONCLUSIVE", "notes": "Perlu cek kembali."})).status_code == 200

                legacy = f"/api/assignments/legacy-{own}"
                history = (await field.get(legacy)).json()["history"]
                assert [event["action"] for event in history] == ["REPORT_RESULT", "PROGRESS", "ASSIGNED"]
                assert history[0]["note"] == "Perlu cek kembali."
                assert (await admin.get(legacy)).json()["history"] == history
                assert (await field.get(f"/api/assignments/legacy-{someone_elses}")).status_code == 404

                assert (await admin.patch(path, json={"active": False})).status_code == 200
                assert (await field.get("/api/auth/me")).status_code == 401
                assert (await admin.patch(path, json={"active": True})).status_code == 200
                assert (await field.get("/api/auth/me")).status_code == 401
                assert (await field.post("/api/auth/login", json={"username": "budi", "password": FIELD_PASSWORD})).status_code == 200
                reset = await admin.post(path + "/reset-password")
                assert reset.status_code == 200
                assert (await field.get("/api/auth/me")).status_code == 401
                assert (await field.post("/api/auth/login", json={"username": "budi", "password": FIELD_PASSWORD})).status_code == 401
                assert (await field.post("/api/auth/login", json={
                    "username": "budi", "password": reset.json()["temporary_password"]})).status_code == 200
                field_cookie = field.cookies[COOKIE]
                assert (await field.post("/api/auth/logout")).status_code == 204
                field.cookies.set(COOKIE, field_cookie)
                assert (await field.get("/api/auth/me")).status_code == 401
                with session.SessionLocal() as db:
                    db.execute(update(StaffSession).values(expires_at=utcnow() - timedelta(seconds=1)))
                    db.commit()
                assert (await admin.get("/api/auth/me")).status_code == 401
                invalid = await admin.post("/api/auth/login", json={"username": "root", "password": "x" * 129})
                assert invalid.status_code == 422 and "x" * 129 not in invalid.text
                for _ in range(5):
                    assert (await admin.post("/api/auth/login", json={"username": "root", "password": "wrong"})).status_code == 401
                assert (await admin.post("/api/auth/login", json={"username": "root", "password": ADMIN_PASSWORD})).status_code == 429

    asyncio.run(scenario())


def test_auth_migration_upgrades_existing_database(project_root, tmp_path):
    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("script_location", str(project_root / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "0004")
    engine = session.build_engine(Settings(database_url=url))
    with engine.begin() as database:
        # The bootstrap migration uses current metadata for an empty database.
        database.execute(text("DROP TABLE finding_assignment_updates"))
        database.execute(text("DROP TABLE finding_assignments"))
        database.execute(text("DROP TABLE staff_sessions"))
        database.execute(text("DROP TABLE staff_accounts"))
    command.upgrade(config, "head")
    assert {"staff_accounts", "staff_sessions", "raw_signals", "finding_assignments"} <= set(inspect(engine).get_table_names())
    engine.dispose()
