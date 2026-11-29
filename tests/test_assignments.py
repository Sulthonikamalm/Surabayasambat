import asyncio
import io
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

from uuid import uuid4

import httpx
from fastapi import HTTPException
from PIL import Image

from app.config import Settings
from app.database import session
from app.domain import UserRole
from app.main import create_app
from app.staff import AccountCreate, new_account
from test_partner_workflow import _finding


def test_dashboard_assignment_is_persistent_and_visible_only_to_its_officer(project_root, tmp_path, monkeypatch):
    monkeypatch.setattr("app.assignment_evidence.get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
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
            assert (await admin.get("/tugas-saya")).headers["location"] == "/dashboard"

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
            initial = (await admin.get(detail)).json()
            assert {key: initial[key] for key in assignment} == assignment
            assert initial["history"][0]["actor_name"] == "Admin"
            assert (await owner.get(detail)).json() == initial
            assert (await other.get(detail)).status_code == 404
            assert (await owner.get(f"{endpoint}/mine")).json()["items"] == [assignment]
            assert (await other.get(f"{endpoint}/mine")).json()["items"] == []
            assert (await other.get(f"{endpoint}/activity")).json()["items"] == []
            active = (await owner.get(f"{endpoint}/mine", params={"queue": "active", "search": "kelurahan"})).json()
            assert [task["id"] for task in active["items"]] == [assignment["id"]]
            assert active["next_due"]["id"] == assignment["id"]
            assert active["counts"] == {"active": 1, "review": 0, "archive": 0, "late": 0}
            assert (await owner.get(f"{endpoint}/mine", params={"search": "tidak ada hasil"})).json()["items"] == []
            assert (await admin.get(f"{endpoint}/activity")).status_code == 403

            assert (await admin.get(dashboard)).json()["table"]["items"][0]["assignment"]["id"] == assignment["id"]

            assert (await admin.get("/penugasan")).status_code == 200
            assert (await owner.get("/penugasan")).headers["location"] == "/tugas-saya"
            board = f"{endpoint}/all"
            assert (await owner.get(board)).status_code == 403
            updates = detail + "/updates"

            def entry(revision, action, note, **kwargs):
                return {"revision": revision, "action": action, "note": note, "request_id": str(uuid4()), **kwargs}

            progress = entry(0, "PROGRESS", "Sudah sampai di kelurahan.")
            assert (await other.post(updates, json=progress)).status_code == 404
            assert (await admin.post(updates, json=progress)).status_code == 403
            assert (await owner.post(updates, json={**progress, "note": "  "})).status_code == 422
            assert (await owner.post(updates, json=progress, headers={"Origin": "https://elsewhere.test"})).status_code == 403
            same = await asyncio.gather(owner.post(updates, json=progress), owner.post(updates, json=progress))
            assert same[0].status_code == same[1].status_code == 200
            assert same[0].json() == same[1].json()
            assert (await owner.post(updates, json=entry(0, "BLOCK", "Terlambat dikirim"))).status_code == 409
            concurrent = await asyncio.gather(
                owner.post(updates, json=entry(1, "BLOCK", "Akses ditutup.")),
                owner.post(updates, json=entry(1, "BLOCK", "Gerbang terkunci.")),
            )
            assert sorted(response.status_code for response in concurrent) == [200, 409]
            blocked = (await admin.get(board, params={"blocked": True, "assignee_id": accounts["owner"]})).json()["items"]
            assert len(blocked) == 1 and blocked[0]["blocker"] in {"Akses ditutup.", "Gerbang terkunci."}
            note = await owner.post(updates, json=entry(2, "PROGRESS", "Menunggu petugas gedung."))
            assert note.json()["blocker"] == blocked[0]["blocker"]
            lifted = await owner.post(updates, json=entry(3, "UNBLOCK", "Akses sudah dibuka."))
            assert lifted.json()["blocker"] is None
            assert (await admin.get(board, params={"blocked": True})).json()["items"] == []
            def photo(color):
                stream = io.BytesIO()
                exif = Image.Exif()
                exif[270] = "Photo metadata that must be removed"
                Image.new("RGB", (16, 16), color).save(stream, "JPEG", exif=exif)
                return {"photo": ("proof.jpg", stream.getvalue(), "image/jpeg")}

            def fields(revision, **values):
                return {"revision": revision, "request_id": str(uuid4()), **values}

            reports, reviews, dispatch = (detail + f"/{path}" for path in ("reports", "reviews", "dispatch"))
            report = fields(4, phase="CHECK", note="Lubang ditemukan.", result="CONFIRMED")
            assert (await owner.post(updates, json=entry(4, "REPORT_RESULT", "Lewati bukti", result="CONFIRMED"))).status_code == 422
            assert (await owner.post(reports, data=report)).status_code == 422
            assert (await owner.post(reports, data=report, files={"photo": ("wrong.jpg", b"invalid")})).status_code == 422
            def unavailable(*args):
                raise HTTPException(503, "Penyimpanan foto sedang tidak tersedia.")

            with monkeypatch.context() as context:
                context.setattr("app.assignment_evidence.EvidenceStorage.put", unavailable)
                assert (await owner.post(reports, data=report, files=photo("red"))).status_code == 503
            assert (await owner.get(detail)).json()["revision"] == 4
            copies = await asyncio.gather(*(owner.post(reports, data=report, files=photo("red")) for _ in range(2)))
            assert [response.status_code for response in copies] == [200, 200], [response.text for response in copies]
            assert copies[0].json() == copies[1].json()
            assert copies[0].json()["status"] == "REPORTED"
            assert len(list((tmp_path / "private-assignments").iterdir())) == 1
            check_photo = f"{detail}/evidence/5"
            assert (await other.get(check_photo)).status_code == 404
            proof = await admin.get(check_photo)
            assert proof.status_code == 200 and proof.headers["cache-control"] == "no-store"
            assert not Image.open(io.BytesIO(proof.content)).getexif()
            assert (await admin.get(board, params={"review": True})).json()["items"][0]["id"] == assignment["id"]
            assert (await admin.post(reviews, json=fields(4, decision="APPROVE"))).status_code == 409
            assert (await owner.post(reviews, json=fields(5, decision="APPROVE"))).status_code == 403
            assert (await admin.post(reviews, json=fields(5, decision="RETURN"))).status_code == 422
            assert (await admin.post(reviews, json=fields(5, decision="RETURN", note="Foto lebih dekat."))).json()["status"] == "IN_PROGRESS"
            assert (await owner.post(reports, data={**fields(6), "phase": "CHECK", "note": "Foto dari dekat.", "result": "CONFIRMED"},
                                     files=photo("green"))).json()["status"] == "REPORTED"
            assert (await admin.post(reviews, json=fields(7, decision="APPROVE"))).json()["status"] == "AWAITING_DISPATCH"
            action_due = due + timedelta(days=2)
            dispatch_payload = fields(8, assignee_id=accounts["other"], due_at=action_due.isoformat(), instructions="Tambal lubang.")
            handoff = await admin.post(dispatch, json=dispatch_payload)
            assert handoff.status_code == 200, handoff.text
            assert (await admin.post(dispatch, json=dispatch_payload)).json() == handoff.json()
            assert (await other.get(check_photo)).status_code == 200
            assert (await other.get(f"{endpoint}/mine")).json()["items"][0]["phase"] == "ACTION"
            previous_queue = (await owner.get(f"{endpoint}/mine", params={"queue": "archive"})).json()
            assert previous_queue["counts"]["active"] == 0 and previous_queue["items"][0]["id"] == assignment["id"]
            handed_off = (await other.get(f"{endpoint}/activity")).json()
            assert handed_off["items"][0]["action"] == "DISPATCH"
            assert handed_off["items"][-1]["action"] == "ASSIGNED"
            assert all(event["task_id"] == assignment["id"] for event in handed_off["items"])

            assert (await owner.post(updates, json=entry(9, "PROGRESS", "Petugas lama"))).status_code == 403
            action = fields(9, phase="ACTION", note="Lubang sudah ditambal.")
            assert (await other.post(reports, data=action)).status_code == 422
            assert (await other.post(reports, data=action, files=photo("blue"))).json()["status"] == "ACTION_REVIEW"
            assert (await admin.post(reviews, json=fields(10, decision="RETURN", note="Rapikan tepi."))).json()["status"] == "IN_PROGRESS"
            assert (await other.post(reports, data=fields(11, phase="ACTION", note="Tepi dirapikan."),
                                     files=photo("yellow"))).json()["status"] == "ACTION_REVIEW"
            assert (await admin.post(reviews, json=fields(12, decision="APPROVE"))).json()["status"] == "APPROVED"
            latest = (await admin.get(detail)).json()
            assert datetime.fromisoformat(latest["check_due_at"]) == due
            assert datetime.fromisoformat(latest["action_due_at"]) == action_due
            assert len(latest["history"]) == 14
            assert latest["history"][0]["actor_name"] == "Admin"
            assert (await admin.get(dashboard)).json()["table"]["items"][0]["assignment"]["status"] == "APPROVED"
            journal = (await other.get(f"{endpoint}/activity")).json()
            assert journal["items"][0]["action"] == "APPROVE"
            assert "evidence_key" not in journal["items"][1]
            assert (await other.get(f"{endpoint}/mine", params={"queue": "archive"})).json()["items"][0]["status"] == "APPROVED"


            await _finding(admin, "Mohon periksa banjir di kawasan ini.")
            rows = (await admin.get(dashboard)).json()["table"]["items"]
            another = next(row for row in rows if row["assignment"] is None)
            closed = (await admin.post(endpoint, json={**payload, "finding_ref": another["assignment_ref"]})).json()
            closed_path = f"{endpoint}/{closed['id']}"
            assert (await owner.post(closed_path + "/reports", data=fields(
                0, phase="CHECK", note="Alamat tidak sesuai.", result="WRONG_LOCATION"))).json()["status"] == "REPORTED"
            assert (await admin.post(closed_path + "/reviews", json=fields(
                1, decision="CLOSE", note="Laporan merujuk kota lain."))).json()["status"] == "CLOSED_NO_ACTION"

    asyncio.run(scenario())
