import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from app.config import Settings
from app.database import session
from app.domain import UserRole
from app.main import create_app
from app.staff import AccountCreate, new_account
from test_partner_workflow import _finding


def test_dashboard_assignment_is_persistent_and_visible_only_to_its_officer(project_root, tmp_path):
    async def scenario():
        origin = "https://staff.test"
        password = "example-test-passphrase"
        settings = Settings(project_root=project_root, database_url=f"sqlite:///{tmp_path / 'assignment.db'}",
                            auth_origin=origin, scheduler_enabled=False, external_geocoding_enabled=False,
                            llm_provider="rule_based")
        app = create_app(settings)

        def client():
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=origin, headers={"Origin": origin})

        async with app.router.lifespan_context(app), client() as admin, client() as owner, client() as other:
            with session.SessionLocal() as db:
                accounts = {}
                for username, role in (("admin", UserRole.ADMIN), ("owner", UserRole.FIELD_OFFICER),
                                       ("other", UserRole.FIELD_OFFICER)):
                    account = new_account(AccountCreate(username=username, name=username.title()), password, role, temporary=False)
                    db.add(account)
                    accounts[username] = account.id
                db.commit()

            assert (await owner.get("/api/assignments/mine")).status_code == 401
            for username, connection in (("admin", admin), ("owner", owner), ("other", other)):
                response = await connection.post("/api/auth/login", json={"username": username, "password": password})
                assert response.status_code == 200, response.text
            assert (await owner.get("/tugas-saya")).status_code == 200
            assert (await admin.get("/tugas-saya")).headers["location"] == "/"

            await _finding(admin, "Mohon perbaiki jalan berlubang, berbahaya untuk pengendara.")
            dashboard = "/api/analytics/dashboard?quality=all"
            rows = (await admin.get(dashboard)).json()["table"]["items"]
            assert len(rows) == 1
            assert rows[0]["assignment"] is None
            due = datetime.now(timezone(timedelta(hours=7))) + timedelta(days=1)
            payload = {"finding_ref": rows[0]["assignment_ref"], "kind": "FIELD_CHECK",
                       "due_at": due.isoformat(), "instructions": "Periksa lubang jalan.", "assignee_id": accounts["owner"]}
            endpoint = "/api/assignments"
            assert (await owner.post(endpoint, json=payload)).status_code == 403
            assert (await admin.post(endpoint, json=payload)).status_code == 422
            payload["location_hint"] = "Depan kantor kelurahan"
            assert (await admin.post(endpoint, json={**payload, "assignee_id": accounts["admin"]})).status_code == 422
            assert (await admin.post(endpoint, json={**payload, "due_at": "2020-01-01T00:00:00+07:00"})).status_code == 422

            first, second = await asyncio.gather(admin.post(endpoint, json=payload), admin.post(endpoint, json=payload))
            assert sorted([first.status_code, second.status_code]) == [201, 409], (first.text, second.text)
            assignment = next(response.json() for response in (first, second) if response.status_code == 201)
            assert datetime.fromisoformat(assignment["due_at"]) == due
            detail = f"{endpoint}/{assignment['id']}"
            assert (await admin.get(detail)).json() == assignment
            assert (await owner.get(detail)).json() == assignment
            assert (await other.get(detail)).status_code == 404
            assert (await owner.get(f"{endpoint}/mine")).json()["items"] == [assignment]
            assert (await other.get(f"{endpoint}/mine")).json()["items"] == []
            assert (await admin.get(dashboard)).json()["table"]["items"][0]["assignment"]["id"] == assignment["id"]

    asyncio.run(scenario())
