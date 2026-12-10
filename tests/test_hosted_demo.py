"""End-to-end tests for Vercel hosted demo simulation and idempotent Penugasan seeding."""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx

from app.config import Settings
from app.database import session
from app.database.migrate import upgrade_database
from app.domain import UserRole
from app.hosted_demo import DEMO_COOKIE, ensure_demo_assignments
from app.hosted_demo_corpus import BATCH_SIZE, INITIAL_PENDING_COUNT
from app.staff import AccountCreate, LoginLimits, new_account


def test_hosted_demo_10_batches_ai_and_seeded_assignments(project_root, tmp_path, monkeypatch):
    async def scenario():
        from api import hosted as hosted_module
        from app import hosted_demo

        password = "hosted-demo-test-passphrase"
        origin = hosted_module.settings.auth_origin
        settings = Settings(
            project_root=project_root,
            database_url=f"sqlite:///{tmp_path / 'hosted_demo.db'}",
            auth_origin=origin,
            scheduler_enabled=False,
            external_geocoding_enabled=False,
            llm_provider="rule_based",
        )
        upgrade_database(settings)
        session.configure_database(settings)
        monkeypatch.setattr(hosted_module.app.state, "login_limits", LoginLimits())
        monkeypatch.setattr(hosted_demo, "_SEED_CHECKED", False)

        # Control virtual clock so 10 full runs + AI runs execute deterministically and fast.
        clock = [hosted_demo.time.time()]
        monkeypatch.setattr(hosted_demo.time, "time", lambda: clock[0])

        with session.SessionLocal() as db:
            admin_acc = new_account(AccountCreate(username="admin", name="Admin Surabaya"), password, UserRole.ADMIN, temporary=False)
            db.add(admin_acc)
            db.commit()

        # Verify idempotent seeding produces >=5 active and >=5 completed assignments without schema changes.
        with session.SessionLocal() as db:
            assert ensure_demo_assignments(db, force=True) is True
            assert ensure_demo_assignments(db, force=True) is False  # idempotent second call

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=hosted_module.app), base_url=origin) as guest:
            examples = (await guest.get("/api/public/track?demo=1")).json()["items"]
            assert len(examples) == 3
            images = set()
            for example in examples:
                detail = (await guest.get(f"/api/public/track/{example['tracking_code']}")).json()
                assert detail["simulation_demo"] is True
                assert detail["public_evidence"] == []
                image = detail["demo_illustration"]["src"]
                images.add(image)
                assert (await guest.get(image)).headers["content-type"] == "image/webp"
            assert len(images) == 3

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=hosted_module.app),
            base_url=origin,
            headers={"Origin": origin},
        ) as admin:
            login = await admin.post("/api/auth/login", json={"username": "admin", "password": password})
            assert login.status_code == 200, login.text

            # 1) Verify pre-seeded Penugasan: 5 active, 2 review, 5 done (12 total).
            tasks_resp = await admin.get("/api/assignments/all")
            assert tasks_resp.status_code == 200, tasks_resp.text
            tasks_data = tasks_resp.json()
            assert tasks_data["counts"]["active"] == 5
            assert tasks_data["counts"]["review"] == 2
            assert tasks_data["counts"]["done"] == 5
            assert tasks_data["counts"]["total"] == 12
            assert tasks_data["counts"]["blocked"] == 1

            # Verify admin can approve one of the CLARIFICATION review tasks live without needing a photo.
            review_task = next(item for item in tasks_data["items"] if item["status"] == "REPORTED")
            approve = await admin.post(
                f"/api/assignments/{review_task['id']}/reviews",
                json={"request_id": str(uuid4()), "revision": review_task["revision"], "decision": "APPROVE", "note": "Disetujui saat demo"},
            )
            assert approve.status_code == 200, approve.text
            assert approve.json()["status"] == "AWAITING_DISPATCH"

            # 2) Verify initial AI status is connected & ready with 16 initial pending comments.
            ai_status = (await admin.get("/api/system/ai-status")).json()
            assert ai_status["ai_enabled"] is True
            assert ai_status["available"] is True
            progress0 = (await admin.get("/api/system/analysis-progress")).json()
            assert progress0["eligible_new_count"] == INITIAL_PENDING_COUNT

            # 3) Run 10 consecutive Acquisition batches (10 * 35 = 350 new comments!).
            seen_stages = set()
            for batch_num in range(1, 11):
                start = await admin.post("/api/acquisition/fetch-latest")
                assert start.status_code == 202, start.text
                # Step through stages mid-run on batch 1 to verify realistic progression.
                if batch_num == 1:
                    for offset in (0.6, 2.2, 3.6, 5.8, 8.0, 8.7):
                        clock[0] += offset - (0.0 if offset == 0.6 else prev_offset)
                        prev_offset = offset
                        st = (await admin.get("/api/acquisition/status")).json()
                        assert st["is_running"] is True
                        seen_stages.add(st["stage"])
                    clock[0] += 1.5
                else:
                    clock[0] += 10.0

                done = (await admin.get("/api/acquisition/status")).json()
                assert done["is_running"] is False
                assert done["stage"] == "COMPLETED"
                assert done["run"]["inserted_count"] == BATCH_SIZE

            assert {"DISCOVERY", "RELEVANCE_SCORING", "POST_QUEUE", "COMMENT_SCRAPING", "DEDUPLICATION", "PERSISTING"}.issubset(seen_stages)

            # Verify cookie stays compact (< 1500 bytes even after 10 full batches!).
            cookie_val = admin.cookies.get(DEMO_COOKIE)
            assert cookie_val and len(cookie_val) < 1500

            # Verify comments total increased by 10 * 35 = 350 and all top comments are unique Suroboyoan texts.
            comments_page = (await admin.get("/api/acquisition/comments?page=1&per_page=100")).json()
            assert comments_page["total"] == 2960 + 10 * BATCH_SIZE
            raw_texts = [c["raw_text"] for c in comments_page["comments"]]
            assert len(set(raw_texts)) == len(raw_texts)

            # Verify usage & runs updated.
            usage = (await admin.get("/api/acquisition/usage")).json()
            assert usage["today_calls"] == 100  # 10 batches * 10 calls
            runs = (await admin.get("/api/acquisition/runs?page=1&per_page=20")).json()
            assert len(runs["runs"]) == 17  # 10 demo + 7 snapshot

            # 4) Run AI Analysis over 35 waiting comments and verify live progress + audit + dashboard merge.
            before_dash = (await admin.get("/api/analytics/dashboard")).json()
            base_problems = before_dash["metrics"]["total_problems"]

            ai_start = await admin.post("/api/system/analyze-pending", json={"limit": 35, "scope": "recent", "include_baseline": False})
            assert ai_start.status_code == 202, ai_start.text
            assert ai_start.json()["status"] == "RUNNING"
            assert ai_start.json()["requested_count"] == 35

            clock[0] += 4.5
            mid_progress = (await admin.get("/api/system/analysis-progress")).json()
            assert mid_progress["status"] == "RUNNING"
            assert 0 < mid_progress["processed_count"] < 35

            clock[0] += 8.0
            end_progress = (await admin.get("/api/system/analysis-progress")).json()
            assert end_progress["status"] == "COMPLETED"
            assert end_progress["processed_count"] == 35
            assert end_progress["eligible_new_count"] == INITIAL_PENDING_COUNT + 10 * BATCH_SIZE - 35

            # Verify AI Audit shows completed Suroboyoan predictions with exact evidence & grounding strong.
            audit = (await admin.get("/api/system/analysis-audit?status=COMPLETED&per_page=10")).json()
            assert audit["counts"]["waiting_new"] == INITIAL_PENDING_COUNT + 10 * BATCH_SIZE - 35
            first_completed = next(i for i in audit["items"] if i["prediction"] and i["prediction"]["is_complaint"])
            assert first_completed["grounding"]["label"] == "strong"
            assert first_completed["prediction"]["evidence_spans"][0] in first_completed["raw_text"]

            # Verify audit feedback persists.
            fb_resp = await admin.put(
                f"/api/system/analysis-audit/{first_completed['prediction_id']}/feedback",
                json={"verdict": "accurate"},
            )
            assert fb_resp.status_code == 200, fb_resp.text

            # Verify Dashboard now reflects the newly analyzed Suroboyoan complaints in metrics, map_points, charts, & filters!
            after_dash = (await admin.get("/api/analytics/dashboard")).json()
            assert after_dash["metrics"]["total_problems"] > base_problems
            added_problems = after_dash["metrics"]["total_problems"] - base_problems
            assert len(after_dash["map_points"]) == len(before_dash["map_points"]) + added_problems
            newest_problem = after_dash["table"]["items"][0]
            assert newest_problem["is_baseline"] is False
            assert newest_problem["location"]["status"] == "RESOLVED"
            assert newest_problem["location"]["latitude"] is not None
            assert newest_problem["assignment_ref"].startswith("snapshot:")
            assert any(p["signal_id"] == newest_problem["signal_id"] for p in after_dash["map_points"])

            # Verify 7-day date filter shows today's newly analyzed Suroboyoan complaints on map + table + timeline!
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            week_start = (datetime.now(timezone.utc) - timedelta(days=6)).strftime("%Y-%m-%d")
            recent_dash = (await admin.get(f"/api/analytics/dashboard?start_date={week_start}&end_date={today_str}")).json()
            assert recent_dash["metrics"]["total_problems"] == added_problems
            assert len(recent_dash["map_points"]) == added_problems
            assert len(recent_dash["timeline"]) >= 1

            # Verify category filter preserves located points on map + cross-category strip counts!
            cat_key = newest_problem["category"]
            cat_dash = (await admin.get(f"/api/analytics/dashboard?category={cat_key}")).json()
            assert all(item["category"] == cat_key for item in cat_dash["table"]["items"])
            assert any(p["signal_id"] == newest_problem["signal_id"] for p in cat_dash["map_points"])
            assert sum(1 for row in cat_dash["category_distribution"] if row["count"] > 0) > 1

            # Assign a newly analyzed synthetic complaint directly into the database!
            officers = (await admin.get("/api/admin/users")).json()
            assert len(officers) >= 3
            assign_resp = await admin.post(
                "/api/assignments",
                json={
                    "finding_ref": newest_problem["assignment_ref"],
                    "kind": "FIELD_CHECK",
                    "assignee_id": officers[0]["id"],
                    "instructions": "Verifikasi langsung keluhan warga hasil penarikan demo.",
                    "location_hint": newest_problem["location"]["display_name"],
                    "due_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
                },
            )
            assert assign_resp.status_code == 201, assign_resp.text
            code = assign_resp.json()["tracking_code"]
            public_detail = (await admin.get(f"/api/public/track/{code}")).json()
            assert public_detail["simulation_demo"] is True

    asyncio.run(scenario())


def test_hosted_landing_and_dashboard_routes_are_strictly_separated(project_root, tmp_path, monkeypatch):
    async def scenario():
        from api import hosted as hosted_module

        password = "hosted-route-test-passphrase"
        origin = hosted_module.settings.auth_origin
        settings = Settings(
            project_root=project_root,
            database_url=f"sqlite:///{tmp_path / 'hosted_routes.db'}",
            auth_origin=origin,
            scheduler_enabled=False,
            external_geocoding_enabled=False,
            llm_provider="rule_based",
        )
        upgrade_database(settings)
        session.configure_database(settings)
        monkeypatch.setattr(hosted_module.app.state, "login_limits", LoginLimits())

        with session.SessionLocal() as db:
            for uname, role in (
                ("admin", UserRole.ADMIN),
                ("operator", UserRole.OPERATOR),
                ("petugas", UserRole.FIELD_OFFICER),
            ):
                db.add(new_account(AccountCreate(username=uname, name=uname.title()), password, role, temporary=False))
            db.commit()

        def client():
            return httpx.AsyncClient(
                transport=httpx.ASGITransport(app=hosted_module.app),
                base_url=origin,
                headers={"Origin": origin},
            )

        async with client() as guest, client() as admin, client() as operator, client() as officer:
            # Unauthenticated visitor: / is landing page, /dashboard redirects to /login
            for path in ("/", "/beranda", "/landing"):
                resp = await guest.get(path)
                assert resp.status_code == 200
                assert 'href="/login"' in resp.text and 'id="app-content"' not in resp.text
            assert (await guest.get("/dashboard")).headers["location"] == "/login"
            assert (await guest.get("/login")).status_code == 200

            # Log in all 3 roles
            for conn, uname in ((admin, "admin"), (operator, "operator"), (officer, "petugas")):
                resp = await conn.post("/api/auth/login", json={"username": uname, "password": password})
                assert resp.status_code == 200, resp.text

            # Logged-in Admin: / stays on landing page, /dashboard serves dashboard, /login redirects to /dashboard
            resp = await admin.get("/")
            assert resp.status_code == 200 and 'id="app-content"' not in resp.text and 'href="/dashboard"' in resp.text
            dash = await admin.get("/dashboard")
            assert dash.status_code == 200 and 'id="app-content"' in dash.text
            assert (await admin.get("/login")).headers["location"] == "/dashboard"
            assert (await admin.get("/tugas-saya")).headers["location"] == "/dashboard"

            # Logged-in Operator: / stays on landing page, /dashboard serves dashboard, /penugasan redirects to /dashboard
            resp = await operator.get("/")
            assert resp.status_code == 200 and 'id="app-content"' not in resp.text
            dash = await operator.get("/dashboard")
            assert dash.status_code == 200 and 'id="app-content"' in dash.text
            assert (await operator.get("/login")).headers["location"] == "/dashboard"
            assert (await operator.get("/penugasan")).headers["location"] == "/dashboard"

            # Logged-in Field Officer: / stays on landing page, /dashboard & /login & /penugasan redirect to /tugas-saya
            resp = await officer.get("/")
            assert resp.status_code == 200 and 'id="app-content"' not in resp.text
            assert (await officer.get("/dashboard")).headers["location"] == "/tugas-saya"
            assert (await officer.get("/login")).headers["location"] == "/tugas-saya"
            assert (await officer.get("/penugasan")).headers["location"] == "/tugas-saya"
            assert (await officer.get("/tugas-saya")).status_code == 200

    asyncio.run(scenario())

