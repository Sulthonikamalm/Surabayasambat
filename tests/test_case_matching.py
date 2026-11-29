import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.config import Settings
from app.database import session
from app.database.migrate import upgrade_database
from app.database.models import FindingAssignment, FindingAssignmentUpdate, ModelPrediction, PredictionLocation, RawSignal
from app.domain import UserRole
from app.main import create_app
from app.staff import AccountCreate, LoginLimits, new_account
from test_partner_workflow import _finding


@pytest.mark.parametrize("hosted", [False, True])
def test_match_and_triage_recurring_finding(project_root, tmp_path, hosted, monkeypatch):
    async def scenario():
        origin = "https://staff.test"
        password = "test-case-match-passphrase"
        settings = Settings(project_root=project_root, database_url=f"sqlite:///{tmp_path / 'matching.db'}",
                            auth_origin=origin, scheduler_enabled=False, external_geocoding_enabled=False,
                            llm_provider="rule_based")
        catalog = {}
        if hosted:
            from api import hosted as hosted_module
            origin = hosted_module.settings.auth_origin
            # Hosted routes use the installed auth middleware and the persistent app session.
            # Configure the fixture session and replace the snapshot only for this test.
            upgrade_database(settings)
            session.configure_database(settings)
            app = hosted_module.app
            monkeypatch.setattr(app.state, "login_limits", LoginLimits())
            monkeypatch.setattr(hosted_module, "snapshot_catalog", lambda: catalog)
        else:
            app = create_app(settings)

        def client():
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=origin, headers={"Origin": origin})

        async with app.router.lifespan_context(app), client() as admin, client() as operator, client() as officer:
            with session.SessionLocal() as db:
                accounts = {}
                for username, role in (("admin", UserRole.ADMIN), ("worker", UserRole.FIELD_OFFICER)):
                    account = new_account(AccountCreate(username=username, name=username.title()), password, role, temporary=False)
                    db.add(account)
                    accounts[username] = account.id
                db.commit()

            for client_, name in ((admin, "admin"), (officer, "worker")):
                response = await client_.post("/api/auth/login", json={"username": name, "password": password})
                assert response.status_code == 200, response.text

            account = await admin.post("/api/admin/users", json={"username": "operator", "name": "Operator", "role": "OPERATOR"})
            assert account.status_code == 201, account.text
            temp = account.json()["temporary_password"]
            assert (await operator.post("/api/auth/login", json={"username": "operator", "password": temp})).status_code == 200
            assert (await operator.get("/dashboard")).headers["location"] == "/account"
            assert (await operator.post("/api/auth/change-password", json={"current_password": temp, "new_password": password})).status_code == 200
            op_landing = await operator.get("/")
            assert op_landing.status_code == 200 and 'id="app-content"' not in op_landing.text
            op_dashboard = await operator.get("/dashboard")
            assert op_dashboard.status_code == 200 and 'id="app-content"' in op_dashboard.text
            assert (await operator.get("/api/analytics/dashboard")).status_code == 200
            assert (await operator.get("/api/assignments/all")).status_code == 403
            assert (await operator.get("/api/admin/users")).status_code == 403
            assert {item["role"] for item in (await admin.get("/api/admin/users")).json()} == {"FIELD_OFFICER"}

            now = datetime.now(timezone.utc)
            started = now - timedelta(days=4)
            closed = now - timedelta(days=2)

            async def finding(text, when, latitude=-7.28, match_type="building", precise_time=True):
                loc = {"status": "RESOLVED", "raw_text": "Jalan Ngagel 10", "display_name": "Jalan Ngagel 10",
                       "match_type": match_type, "latitude": latitude, "longitude": 112.74,
                       "administrative_boundary": "Kota Surabaya"}
                if hosted:
                    from app.assignments import snapshot_ref
                    item = {"signal_id": len(catalog) + 1, "raw_text": text, "source_account": "@warga",
                            "category": "Road and Transportation", "category_label": "Jalan dan transportasi",
                            "timestamp": when.isoformat(), "comment_created_at": when.isoformat() if precise_time else None,
                            "summary": text, "location": loc}
                    ref = snapshot_ref(item)
                    catalog[ref] = item
                    return ref
                prediction_id = await _finding(admin, text)
                with session.SessionLocal() as db:
                    prediction = db.get(ModelPrediction, prediction_id)
                    prediction.category = "Road and Transportation"
                    signal = db.get(RawSignal, prediction.signal_id)
                    signal.created_at = when
                    signal.comment_created_at = when if precise_time else None
                    place = db.scalar(select(PredictionLocation).where(PredictionLocation.prediction_id == prediction_id))
                    if place is None:
                        place = PredictionLocation(prediction_id=prediction_id)
                        db.add(place)
                    place.raw_location_text = loc["raw_text"]
                    for attr in ("display_name", "administrative_boundary", "status", "match_type", "latitude", "longitude"):
                        setattr(place, attr, loc[attr])
                    ref = "live:" + signal.signal_hash
                    db.commit()
                    return ref

            original = await finding("Mohon perbaiki jalan berlubang dekat kantor.", started)
            params = {"finding_ref": original, "kind": "FIELD_CHECK", "location_hint": "Jalan Ngagel 10",
                      "instructions": "Cek kondisi jalan.", "due_at": (now + timedelta(days=1)).isoformat(),
                      "assignee_id": accounts["worker"]}
            assignment = await admin.post("/api/assignments", json=params)
            assert assignment.status_code == 201, assignment.text
            task_id = assignment.json()["id"]
            case = f"assignment:{task_id}"
            with session.SessionLocal() as db:
                task = db.get(FindingAssignment, task_id)
                for revision, phase, action, status, proof in (
                    (1, "CHECK", "REPORT_RESULT", "REPORTED", str(uuid4())),
                    (2, "CHECK", "APPROVE", "AWAITING_DISPATCH", None),
                    (3, "ACTION", "REPORT_ACTION", "ACTION_REVIEW", str(uuid4())),
                    (4, "ACTION", "APPROVE", "APPROVED", None),
                ):
                    db.add(FindingAssignmentUpdate(id=str(uuid4()), assignment_id=task_id, revision=revision,
                           request_id=str(uuid4()), phase=phase, action=action, status=status, note="Bukti uji",
                           actor_id=accounts["admin"], actor_name="Admin", evidence_key=proof,
                           action_assignee_id=task.assignee_id if phase == "ACTION" else None,
                           created_at=closed - timedelta(minutes=4 - revision)))
                db.commit()

            async def matches(client_, ref):
                response = await client_.get(f"/api/case-matching/{ref}")
                assert response.status_code == 200, response.text
                return response.json()["items"]

            assert await matches(operator, original) == []
            before = await finding("Jalan masih berlubang sebelum penambalan.", started + timedelta(days=1))
            before_url = f"/api/case-matching/{before}"
            assert (await matches(operator, before))[0]["recurrence"] is False
            for _ in range(2):
                assert (await operator.post(before_url + "/links", json={"case_ref": case})).status_code == 200
            assert (await operator.put(before_url + "/ticket", json={"case_ref": case, "number": "WK-123"})).status_code == 200
            persisted = (await matches(operator, before))[0]
            assert persisted["official_ticket"] == "WK-123" and persisted["linked"] is True
            assert len(persisted["linked_comments"]) == 1 and persisted["evidence"] == []
            near = await finding("Lubang muncul lagi di depan kantor.", now - timedelta(days=1), latitude=-7.28008)
            far = await finding("Ada lubang lain di jalan sama, dekat toko.", now - timedelta(days=1), latitude=-7.2808)
            coarse = await finding("Ada lubang lagi di jalan yang sama.", now - timedelta(days=1), match_type="street")
            unknown = await finding("Ada lubang di titik yang sama tetapi tanggal tidak ada.", now - timedelta(days=1), precise_time=False)
            assert (await matches(admin, far))[0]["recurrence"] is False
            assert (await matches(admin, coarse))[0]["location_review"]
            assert (await matches(admin, coarse))[0]["recurrence"] is False
            assert (await matches(admin, unknown))[0]["recurrence"] is False
            candidate = (await matches(admin, near))[0]
            assert candidate["recurrence"] is True and candidate["closed_at"] is not None
            assert [proof["label"] for proof in candidate["evidence"]] == ["Bukti pengecekan lama", "Bukti tindakan lama"]
            near_url = f"/api/case-matching/{near}"
            assert (await officer.get(near_url)).status_code == 403
            payload = {"case_ref": case, "decision": "RECHECK", "assignment": {**params, "finding_ref": near}}
            assert (await operator.post(near_url + "/recurrence", json=payload)).status_code == 403
            assert (await operator.post(near_url + "/links", json={"case_ref": case})).status_code == 409
            first = await admin.post(near_url + "/recurrence", json=payload)
            assert first.status_code == 200, first.text
            repeat = await admin.post(near_url + "/recurrence", json=payload)
            assert first.json() == repeat.json()
            current = (await matches(admin, near))[0]
            assert current["recurrence_decision"]["assignment_ref"] == first.json()["assignment_ref"]
            assert (await admin.get(f"/api/assignments/{task_id}")).json()["status"] == "APPROVED"
            alternate = await finding("Lubang kembali setelah hujan di depan kantor.", now - timedelta(hours=3))
            alternate_url = f"/api/case-matching/{alternate}/recurrence"
            assert (await admin.post(alternate_url, json={"case_ref": case, "decision": "DISMISSED"})).status_code == 422
            response = await admin.post(alternate_url, json={"case_ref": case, "decision": "DISMISSED", "note": "Laporan ganda."})
            assert response.status_code == 200, response.text
            assert (await matches(admin, alternate))[0]["recurrence_decision"]["decision"] == "DISMISSED"
            assert (await admin.post(alternate_url, json={"case_ref": case, "decision": "RECHECK"})).status_code == 409

            existing = await finding("Jalan dekat kantor kembali berlubang.", now - timedelta(hours=1))
            existing_task = await admin.post("/api/assignments", json={**params, "finding_ref": existing})
            assert existing_task.status_code == 201, existing_task.text
            attached = await admin.post(f"/api/case-matching/{existing}/recurrence", json={"case_ref": case, "decision": "RECHECK"})
            assert attached.json()["assignment_ref"] == existing_task.json()["id"]

    asyncio.run(scenario())
