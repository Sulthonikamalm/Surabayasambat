from __future__ import annotations

import asyncio

import httpx

from app.config import Settings
from conftest import create_test_app as create_app
from app.modules.intelligence.circuit_breaker import CircuitBreaker
from app.modules.intelligence.orchestrator import IntelligenceOrchestrator
from app.modules.intelligence.providers.rule_based import RuleBasedProvider
from app.modules.intelligence.taxonomy import TaxonomyRegistry


OPERATOR = {"X-User-Id": "operator-1", "X-User-Name": "Rina Operator", "X-User-Role": "OPERATOR"}
FIELD = {"X-User-Id": "field-1", "X-User-Name": "Budi Lapangan", "X-User-Role": "FIELD_OFFICER"}
OTHER_FIELD = {"X-User-Id": "field-2", "X-User-Name": "Petugas Lain", "X-User-Role": "FIELD_OFFICER"}
SUPERVISOR = {"X-User-Id": "supervisor-1", "X-User-Name": "Sari Supervisor", "X-User-Role": "SUPERVISOR"}


def _app(project_root, tmp_path, *, app_env="test"):
    settings = Settings(
        project_root=project_root,
        database_url=f"sqlite:///{(tmp_path / f'partner-{app_env}.db').as_posix()}",
        scheduler_enabled=False,
        app_env=app_env,
    )
    provider = RuleBasedProvider()
    orchestrator = IntelligenceOrchestrator(
        primary=provider,
        fallback=provider,
        taxonomy=TaxonomyRegistry.load(project_root / "config"),
        circuit_breaker=CircuitBreaker(2, 1),
    )
    return create_app(settings, orchestrator)


async def _finding(client: httpx.AsyncClient, text: str) -> int:
    ingested = await client.post("/api/signals/ingest", json=[{
        "platform": "instagram",
        "source_account": "@warga",
        "raw_text": text,
        "request_analysis": False,
        "provenance": {"test": True},
    }])
    signal_id = ingested.json()["signal_ids"][0]
    analyzed = await client.post(f"/api/intelligence/analyze/{signal_id}")
    return analyzed.json()["final"]["id"]


def test_confirmed_field_check_creates_one_case_and_human_timeline(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                finding_id = await _finding(client, "Mohon perbaiki jalan berlubang di Jalan Ngagel, berbahaya untuk pengendara.")

                listing = await client.get("/api/findings", headers=OPERATOR)
                assert listing.status_code == 200
                assert listing.json()["items"][0]["status_label"] == "Temuan baru"

                detail = await client.get(f"/api/findings/{finding_id}", headers=OPERATOR)
                assert detail.status_code == 200
                assert "model_provider" not in detail.text
                assert "fallback_used" not in detail.text

                review_payload = {
                    "action": "SENT_FOR_FIELD_CHECK",
                    "corrected_category": "Road and Transportation",
                    "corrected_urgency": "high",
                    "corrected_summary": "Jalan berlubang membahayakan pengendara.",
                    "corrected_location": "Jalan Ngagel, Surabaya",
                }
                reviewed = await client.post(f"/api/findings/{finding_id}/desk-review", json=review_payload, headers=OPERATOR)
                assert reviewed.status_code == 200, reviewed.text
                assert reviewed.json()["desk_review"]["reviewer"] == "Rina Operator"
                repeated_review = await client.post(f"/api/findings/{finding_id}/desk-review", json=review_payload, headers=OPERATOR)
                assert repeated_review.json()["idempotent"] is True

                assignment_payload = {
                    "assigned_to": "field-1",
                    "assigned_unit": "UPT Jalan Surabaya Selatan",
                    "priority": "HIGH",
                    "instructions": "Periksa panjang dan kedalaman kerusakan.",
                    "due_at": "2026-07-18T09:00:00Z",
                }
                assigned = await client.post(
                    f"/api/findings/{finding_id}/assign-field-check", json=assignment_payload, headers=OPERATOR
                )
                assert assigned.status_code == 200, assigned.text
                task_id = assigned.json()["field_task"]["id"]
                repeated_assignment = await client.post(
                    f"/api/findings/{finding_id}/assign-field-check", json=assignment_payload, headers=OPERATOR
                )
                assert repeated_assignment.json()["idempotent"] is True

                forbidden = await client.get(f"/api/field-tasks/{task_id}", headers=OTHER_FIELD)
                assert forbidden.status_code == 403
                started = await client.post(f"/api/field-tasks/{task_id}/start", headers=FIELD)
                assert started.status_code == 200, started.text
                assert started.json()["field_task"]["status_code"] == "IN_PROGRESS"

                completed_payload = {
                    "result": "CONFIRMED",
                    "notes": "Lubang terlihat sepanjang sekitar lima meter dan perlu segera ditambal.",
                    "actual_location": "Jalan Ngagel No. 20, Surabaya",
                    "latitude": -7.294,
                    "longitude": 112.743,
                    "location_source": "DEVICE",
                    "location_confidence": 0.94,
                    "evidence_url": "https://example.invalid/evidence/road-1.jpg",
                }
                completed = await client.post(
                    f"/api/field-tasks/{task_id}/complete", json=completed_payload, headers=FIELD
                )
                assert completed.status_code == 200, completed.text
                case_id = completed.json()["case_id"]
                assert case_id
                repeated_completion = await client.post(
                    f"/api/field-tasks/{task_id}/complete", json=completed_payload, headers=FIELD
                )
                assert repeated_completion.json()["idempotent"] is True

                case = await client.get(f"/api/cases/{case_id}", headers=SUPERVISOR)
                assert case.status_code == 200
                assert case.json()["verification_method"] == "FIELD"
                assert case.json()["workflow_status_label"] == "Belum ditugaskan"
                assert case.json()["verified_by"] == "field-1"

                transitions = [
                    ("ASSIGNED", "Dinas Sumber Daya Air dan Bina Marga"),
                    ("ACKNOWLEDGED", None),
                    ("IN_PROGRESS", None),
                    ("RESOLVED", None),
                    ("CLOSED", None),
                ]
                for status, unit in transitions:
                    payload = {"workflow_status": status, "notes": f"Transisi ke {status}"}
                    if unit:
                        payload["assigned_unit"] = unit
                    response = await client.patch(f"/api/cases/{case_id}/workflow", json=payload, headers=SUPERVISOR)
                    assert response.status_code == 200, response.text
                final_case = (await client.get(f"/api/cases/{case_id}", headers=SUPERVISOR)).json()
                assert final_case["workflow_status_label"] == "Ditutup"

                timeline = (await client.get(f"/api/findings/{finding_id}", headers=OPERATOR)).json()["timeline"]
                descriptions = " ".join(item["description"] for item in timeline)
                assert "Rina Operator" in descriptions
                assert "Budi Lapangan" in descriptions
                assert len((await client.get("/api/cases", headers=SUPERVISOR)).json()) == 1
    asyncio.run(scenario())


def test_nonconfirmed_and_rejected_findings_do_not_create_cases(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                rejected_id = await _finding(client, "Mantap pak, sehat selalu.")
                rejected = await client.post(
                    f"/api/findings/{rejected_id}/desk-review",
                    json={"action": "NOT_RELEVANT", "reason": "Pujian tanpa masalah layanan kota."},
                    headers=OPERATOR,
                )
                assert rejected.status_code == 200

                checked_id = await _finding(client, "Ada sampah di sekitar Rungkut, mohon dicek.")
                await client.post(
                    f"/api/findings/{checked_id}/desk-review",
                    json={"action": "SENT_FOR_FIELD_CHECK"},
                    headers=OPERATOR,
                )
                assignment = await client.post(
                    f"/api/findings/{checked_id}/assign-field-check",
                    json={"assigned_to": "field-1", "assigned_unit": "Dinas Lingkungan Hidup"},
                    headers=OPERATOR,
                )
                task_id = assignment.json()["field_task"]["id"]
                await client.post(f"/api/field-tasks/{task_id}/start", headers=FIELD)
                completed = await client.post(
                    f"/api/field-tasks/{task_id}/complete",
                    json={"result": "WRONG_LOCATION", "notes": "Lokasi yang disebut tidak sesuai dengan kondisi yang ditemukan."},
                    headers=FIELD,
                )
                assert completed.status_code == 200
                assert completed.json()["case_id"] is None
                assert (await client.get("/api/cases", headers=SUPERVISOR)).json() == []
    asyncio.run(scenario())


def test_needs_information_and_explicit_desk_verification_are_separate(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                incomplete_id = await _finding(client, "Mohon diperiksa, ada masalah tetapi lokasinya belum jelas.")
                incomplete = await client.post(
                    f"/api/findings/{incomplete_id}/desk-review",
                    json={"action": "NEEDS_INFORMATION", "reason": "Lokasi dan jenis masalah belum cukup jelas."},
                    headers=OPERATOR,
                )
                assert incomplete.status_code == 200
                assert incomplete.json()["case"] is None

                administrative_id = await _finding(client, "Status permohonan administrasi saya belum berubah di sistem.")
                administrative = await client.post(
                    f"/api/findings/{administrative_id}/desk-review",
                    json={
                        "action": "DESK_VERIFIED",
                        "corrected_category": "Administrative Services",
                        "corrected_urgency": "medium",
                        "corrected_summary": "Status permohonan administratif belum berubah.",
                        "reason": "Status diverifikasi melalui catatan layanan resmi.",
                    },
                    headers=OPERATOR,
                )
                assert administrative.status_code == 200, administrative.text
                case_id = administrative.json()["case"]["id"]
                case = (await client.get(f"/api/cases/{case_id}", headers=SUPERVISOR)).json()
                assert case["verification_method"] == "DESK"
                assert (await client.get("/api/field-tasks", headers=SUPERVISOR)).json() == []

                protected_id = await _finding(client, "Ada lampu jalan mati dan perlu dicek.")
                forbidden = await client.post(
                    f"/api/findings/{protected_id}/desk-review",
                    json={"action": "MONITORING", "reason": "Pantau dahulu."},
                    headers=FIELD,
                )
                assert forbidden.status_code == 403
    asyncio.run(scenario())


def test_production_partner_routes_require_real_auth_integration(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path, app_env="production")
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/api/findings")
                assert response.status_code == 401
                assert (await client.get("/api/health")).status_code == 200
    asyncio.run(scenario())
