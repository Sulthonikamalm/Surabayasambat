"""End-to-end tests for public citizen tracking (/lacak), privacy allowlist, approved evidence gate, and IG reply tracking."""

import asyncio
import io
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
from PIL import Image

from app.config import Settings
from app.database import session
from app.database.migrate import upgrade_database
from app.domain import UserRole
from app.main import create_app
from app.public_tracking import normalize_tracking_code
from app.staff import AccountCreate, LoginLimits, new_account
from test_partner_workflow import _finding


def _jpeg_bytes(color="teal") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color).save(buf, "JPEG")
    return buf.getvalue()


def test_normalize_tracking_code_accepts_citizen_variants():
    assert normalize_tracking_code("SBY-56789") == "SBY-56789"
    assert normalize_tracking_code("#SBY-56789") == "SBY-56789"
    assert normalize_tracking_code("  sby 56789 ") == "SBY-56789"
    assert normalize_tracking_code("sby56789") == "SBY-56789"
    assert normalize_tracking_code("56789") == "SBY-56789"
    assert normalize_tracking_code("#56789") == "SBY-56789"
    assert normalize_tracking_code("invalid") is None
    assert normalize_tracking_code("1234") is None


def test_public_tracking_lifecycle_privacy_and_evidence_gate(project_root, tmp_path, monkeypatch):
    monkeypatch.setattr("app.assignment_evidence.get_settings", lambda: SimpleNamespace(data_dir=tmp_path))

    async def scenario():
        origin = "https://staff.test"
        password = "public-tracking-test-passphrase"
        settings = Settings(
            project_root=project_root,
            database_url=f"sqlite:///{tmp_path / 'tracking.db'}",
            auth_origin=origin,
            scheduler_enabled=False,
            external_geocoding_enabled=False,
            llm_provider="rule_based",
        )
        app = create_app(settings)

        def client():
            return httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url=origin,
                headers={"Origin": origin},
            )

        async with app.router.lifespan_context(app), client() as guest, client() as admin, client() as officer:
            with session.SessionLocal() as db:
                admin_acc = new_account(AccountCreate(username="admin", name="Admin Rahasia"), password, UserRole.ADMIN, temporary=False)
                officer_acc = new_account(AccountCreate(username="budi", name="Budi Petugas Rahasia"), password, UserRole.FIELD_OFFICER, temporary=False)
                db.add_all([admin_acc, officer_acc])
                db.commit()
                officer_id = officer_acc.id

            assert (await admin.post("/api/auth/login", json={"username": "admin", "password": password})).status_code == 200
            assert (await officer.post("/api/auth/login", json={"username": "budi", "password": password})).status_code == 200

            secret_comment = "Mohon perbaiki jalan berlubang di Jalan Ngagel. Hubungi 081234567890 atau warga@example.com @akun_rahasia."
            await _finding(admin, secret_comment)
            rows = (await admin.get("/api/analytics/dashboard?quality=all")).json()["table"]["items"]
            assert len(rows) == 1

            due = datetime.now(timezone(timedelta(hours=7))) + timedelta(days=2)
            created = await admin.post(
                "/api/assignments",
                json={
                    "finding_ref": rows[0]["assignment_ref"],
                    "kind": "FIELD_CHECK",
                    "assignee_id": officer_id,
                    "location_hint": "Jalan Ngagel depan RSI",
                    "instructions": "Instruksi internal rahasia: cek bersama mandor RT.",
                    "due_at": due.isoformat(),
                },
            )
            assert created.status_code == 201, created.text
            task = created.json()
            code = task["tracking_code"]
            assert code.startswith("SBY-") and len(code) == 9
            assert task["tracking_url"].endswith(f"/lacak/{code}")
            assert task["ig_reply"]["status"] == "PENDING"
            assert f"#{code}" in task["ig_reply_template"]
            assert f"/lacak/{code}" in task["ig_reply_template"]

            # Guest can view /lacak and /lacak/{code} without login
            page_resp = await guest.get("/lacak")
            assert page_resp.status_code == 200 and 'id="track-code-input"' in page_resp.text
            direct_page = await guest.get(f"/lacak/{code}")
            assert direct_page.status_code == 200 and 'id="track-code-input"' in direct_page.text

            # Guest can query tolerant code variants without login
            digits_only = code.split("-")[1]
            for variant in (code, code.lower(), digits_only):
                resp = await guest.get(f"/api/public/track/{variant}")
                assert resp.status_code == 200, (variant, resp.text)
                assert resp.json()["tracking_code"] == code

            # Non-GET requests to /api/public/track are blocked by auth boundary
            assert (await guest.post("/api/public/track/SBY-12345")).status_code == 401

            # Strict privacy negative assertions (no PII, no staff names, no raw comment field)
            public_body = (await guest.get(f"/api/public/track/{code}")).json()
            assert "source_text" not in public_body
            assert "assignee_name" not in public_body
            assert "instructions" not in public_body
            serialized = json.dumps(public_body)
            for forbidden in (
                "081234567890",
                "warga@example.com",
                "@akun_rahasia",
                "Budi Petugas Rahasia",
                "Admin Rahasia",
                "Instruksi internal rahasia",
                rows[0]["assignment_ref"],
                task["id"],
            ):
                assert forbidden not in serialized, f"Leaked sensitive string: {forbidden}"
            assert public_body["stage_index"] == 2
            assert public_body["public_evidence"] == []

            # Officer logs internal blocker + unblocks + uploads first photo (revision 3)
            task_id = task["id"]
            assert (await officer.post(
                f"/api/assignments/{task_id}/updates",
                json={"revision": 0, "request_id": str(uuid4()), "action": "BLOCK", "note": "Gerbang terkunci Pak RT internal"},
            )).status_code == 200
            assert (await officer.post(
                f"/api/assignments/{task_id}/updates",
                json={"revision": 1, "request_id": str(uuid4()), "action": "UNBLOCK", "note": "Sudah dibuka"},
            )).status_code == 200
            rep1 = await officer.post(
                f"/api/assignments/{task_id}/reports",
                data={"revision": 2, "request_id": str(uuid4()), "phase": "CHECK", "result": "CONFIRMED", "note": "Foto pertama buram"},
                files={"photo": ("p1.jpg", _jpeg_bytes("red"), "image/jpeg")},
            )
            assert rep1.status_code == 200, rep1.text

            # Unapproved photo must NOT be accessible publicly!
            assert (await guest.get(f"/api/public/track/{code}/evidence/3")).status_code == 404
            mid_public = (await guest.get(f"/api/public/track/{code}")).json()
            assert "Gerbang terkunci" not in json.dumps(mid_public)
            assert mid_public["public_evidence"] == []

            # Admin returns report with internal QA note (revision 4) -> must be omitted from public timeline
            ret = await admin.post(
                f"/api/assignments/{task_id}/reviews",
                json={"revision": 3, "request_id": str(uuid4()), "decision": "RETURN", "note": "Internal QA: foto terlalu gelap"},
            )
            assert ret.status_code == 200
            after_ret = (await guest.get(f"/api/public/track/{code}")).json()
            assert "Internal QA" not in json.dumps(after_ret)
            assert (await guest.get(f"/api/public/track/{code}/evidence/3")).status_code == 404

            # Officer uploads clear photo (revision 5) -> Admin approves (revision 6)
            rep2 = await officer.post(
                f"/api/assignments/{task_id}/reports",
                data={"revision": 4, "request_id": str(uuid4()), "phase": "CHECK", "result": "CONFIRMED", "note": "Lubang jelas terlihat"},
                files={"photo": ("p2.jpg", _jpeg_bytes("green"), "image/jpeg")},
            )
            assert rep2.status_code == 200
            assert (await guest.get(f"/api/public/track/{code}/evidence/5")).status_code == 404

            app1 = await admin.post(
                f"/api/assignments/{task_id}/reviews",
                json={"revision": 5, "request_id": str(uuid4()), "decision": "APPROVE", "note": "Disetujui untuk perbaikan"},
            )
            assert app1.status_code == 200

            # Now ONLY revision 5 photo is public; revision 3 stays 404!
            assert (await guest.get(f"/api/public/track/{code}/evidence/3")).status_code == 404
            ev5 = await guest.get(f"/api/public/track/{code}/evidence/5")
            assert ev5.status_code == 200 and ev5.headers["content-type"] == "image/jpeg"
            after_app = (await guest.get(f"/api/public/track/{code}")).json()
            assert [ev["revision"] for ev in after_app["public_evidence"]] == [5]
            assert after_app["stage_index"] == 4

            # Dispatch action -> action report -> final approve -> stage 5 COMPLETED
            disp = await admin.post(
                f"/api/assignments/{task_id}/dispatch",
                json={
                    "revision": 6,
                    "request_id": str(uuid4()),
                    "assignee_id": officer_id,
                    "instructions": "Tambal aspal segera",
                    "due_at": (due + timedelta(days=1)).isoformat(),
                },
            )
            assert disp.status_code == 200
            rep3 = await officer.post(
                f"/api/assignments/{task_id}/reports",
                data={"revision": 7, "request_id": str(uuid4()), "phase": "ACTION", "note": "Jalan sudah ditambal rapi"},
                files={"photo": ("p3.jpg", _jpeg_bytes("blue"), "image/jpeg")},
            )
            assert rep3.status_code == 200
            app2 = await admin.post(
                f"/api/assignments/{task_id}/reviews",
                json={"revision": 8, "request_id": str(uuid4()), "decision": "APPROVE", "note": "Selesai tuntas"},
            )
            assert app2.status_code == 200

            done_public = (await guest.get(f"/api/public/track/{code}")).json()
            assert done_public["status_code"] == "COMPLETED"
            assert done_public["stage_index"] == 5
            assert [ev["revision"] for ev in done_public["public_evidence"]] == [5, 8]
            assert (await guest.get(f"/api/public/track/{code}/evidence/8")).status_code == 200

            # Admin detail reflects completion IG reply template and IG reply status toggle
            admin_detail = (await admin.get(f"/api/assignments/{task_id}")).json()
            assert "telah selesai ditangani" in admin_detail["ig_reply_template"]
            assert (await officer.post(f"/api/assignments/{task_id}/ig-reply", json={"replied": True})).status_code == 403
            assert (await guest.post(f"/api/assignments/{task_id}/ig-reply", json={"replied": True})).status_code == 401

            before_pending = (await admin.get("/api/assignments/all?ig_pending=true")).json()
            assert before_pending["counts"]["ig_pending"] == 1
            assert len(before_pending["items"]) == 1

            marked = await admin.post(f"/api/assignments/{task_id}/ig-reply", json={"replied": True})
            assert marked.status_code == 200
            assert marked.json()["ig_reply"]["status"] == "REPLIED"

            after_pending = (await admin.get("/api/assignments/all?ig_pending=true")).json()
            assert after_pending["counts"]["ig_pending"] == 0
            assert after_pending["items"] == []

    asyncio.run(scenario())


def test_hosted_public_tracking_seeds_and_serves_without_login(project_root, tmp_path, monkeypatch):
    async def scenario():
        from api import hosted as hosted_module
        from app import hosted_demo

        origin = hosted_module.settings.auth_origin
        settings = Settings(
            project_root=project_root,
            database_url=f"sqlite:///{tmp_path / 'hosted_tracking.db'}",
            auth_origin=origin,
            scheduler_enabled=False,
            external_geocoding_enabled=False,
            llm_provider="rule_based",
        )
        upgrade_database(settings)
        session.configure_database(settings)
        monkeypatch.setattr(hosted_module.app.state, "login_limits", LoginLimits())
        monkeypatch.setattr(hosted_demo, "_SEED_CHECKED", False)
        monkeypatch.setenv("SURABAYASAMBAT_DEMO_SEED", "1")

        # Create only an admin account (no login performed!) so seeding can assign demo officers/tasks.
        with session.SessionLocal() as db:
            db.add(new_account(AccountCreate(username="admin", name="Admin Surabaya"), "seed-admin-passphrase", UserRole.ADMIN, temporary=False))
            db.commit()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=hosted_module.app),
            base_url=origin,
            headers={"Origin": origin},
        ) as guest:
            # First public hit triggers idempotent seeding and returns showcase cards immediately!
            showcase = await guest.get("/api/public/track")
            assert showcase.status_code == 200, showcase.text
            data = showcase.json()
            assert data["total_tracked"] == 12
            assert len(data["items"]) == 4

            first_code = data["items"][0]["tracking_code"]
            detail = await guest.get(f"/api/public/track/{first_code}")
            assert detail.status_code == 200, detail.text
            payload = detail.json()
            assert payload["tracking_code"] == first_code
            assert len(payload["steps"]) == 5
            assert len(payload["timeline"]) >= 2
            assert payload["opd_unit"]

    asyncio.run(scenario())
