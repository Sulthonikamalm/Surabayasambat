"""Public citizen-facing complaint tracking (no login required, strict privacy allowlist)."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assignment_evidence import EvidenceStorage
from app.config import get_settings
from app.database.models import FindingAssignment, FindingAssignmentUpdate
from app.database.session import get_db
from app.demo_examples import DEMO_SHOWCASE_IDS, demo_illustration, is_simulated
from app.presentation import CATEGORY_LABELS, URGENCY_LABELS

CODE_PREFIX = "SBY"
CODE_PATTERN = re.compile(r"^(?:SBY[-\s]?)?(\d{5})$", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?62|0)8[\d\s\-]{7,14}(?!\d)")
_LONG_DIGITS_RE = re.compile(r"\b\d{10,}\b")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_HANDLE_RE = re.compile(r"(?<!\w)@[A-Za-z0-9._]{2,30}\b")


def sanitize_public_summary(text: str | None) -> str:
    """Redact potential citizen PII (phone numbers, NIK, email, @handles) before public exposure."""
    cleaned = (text or "").strip()
    if not cleaned:
        return "Aduan layanan publik warga Surabaya"
    cleaned = _EMAIL_RE.sub("[email disensor]", cleaned)
    cleaned = _PHONE_RE.sub("[nomor disensor]", cleaned)
    cleaned = _LONG_DIGITS_RE.sub("[data disensor]", cleaned)
    cleaned = _HANDLE_RE.sub("[akun warga]", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()

OPD_BY_CATEGORY = {
    "Road and Transportation": "Dinas Sumber Daya Air dan Bina Marga (DSDABM) / Dishub",
    "Drainage and Flooding": "Dinas Sumber Daya Air dan Bina Marga (DSDABM)",
    "Waste and Environmental Cleanliness": "Dinas Lingkungan Hidup (DLH)",
    "Water and Utilities": "PDAM Surya Sembada / Dinas Perumahan Rakyat",
    "Public Facilities": "Dinas Perumahan Rakyat, Kawasan Permukiman & Pertanahan (DPRKPP)",
    "Administrative Services": "Dispendukcapil / Kecamatan Terkait",
    "Public Order and Safety": "Satpol PP / BPBD Kota Surabaya",
    "Other Municipal Issues": "Pemerintah Kota Surabaya (Lintas OPD)",
}

OPD_BY_LABEL = {label.lower(): OPD_BY_CATEGORY[key] for key, label in CATEGORY_LABELS.items() if key in OPD_BY_CATEGORY}

PUBLIC_STEPS = (
    {"index": 1, "key": "received", "label": "Laporan Diterima"},
    {"index": 2, "key": "assigned", "label": "Ditugaskan ke Petugas"},
    {"index": 3, "key": "checking", "label": "Pengecekan Lapangan"},
    {"index": 4, "key": "handling", "label": "Penanganan & Tindak Lanjut"},
    {"index": 5, "key": "completed", "label": "Selesai Terverifikasi"},
)


class PublicTrackRateLimit:
    """Lightweight sliding-window IP limiter to prevent code enumeration."""

    def __init__(self, max_requests: int = 30, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, address: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits.setdefault(address, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                raise HTTPException(429, "Terlalu banyak permintaan pelacakan. Coba lagi sebentar lagi.")
            bucket.append(now)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def parse_context(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def derive_tracking_code(task_id: str, salt: int = 0) -> str:
    digest = sha256(f"surabayasambat-track:{task_id}:{salt}".encode("utf-8")).digest()
    number = (int.from_bytes(digest[:4], "big") % 90000) + 10000
    return f"{CODE_PREFIX}-{number:05d}"


def normalize_tracking_code(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip().lstrip("#").strip()
    match = CODE_PATTERN.match(cleaned)
    if not match:
        return None
    return f"{CODE_PREFIX}-{match.group(1)}"


def resolve_tracking_code(task: FindingAssignment, ctx: dict[str, Any] | None = None) -> str:
    data = ctx if ctx is not None else parse_context(task.context_json)
    stored = normalize_tracking_code(data.get("tracking_code"))
    if stored:
        return stored
    return derive_tracking_code(task.id)


def allocate_unique_tracking_code(db: Session, task_id: str) -> str:
    rows = db.execute(select(FindingAssignment.id, FindingAssignment.context_json)).all()
    used: set[str] = set()
    for existing_id, existing_ctx_raw in rows:
        existing_ctx = parse_context(existing_ctx_raw)
        code = normalize_tracking_code(existing_ctx.get("tracking_code")) or derive_tracking_code(existing_id)
        used.add(code)
    salt = 0
    while True:
        candidate = derive_tracking_code(task_id, salt=salt)
        if candidate not in used:
            return candidate
        salt += 1


def resolve_opd_unit(category_key: str | None, category_label: str | None) -> str:
    if category_key and category_key in OPD_BY_CATEGORY:
        return OPD_BY_CATEGORY[category_key]
    if category_label:
        matched = OPD_BY_LABEL.get(category_label.strip().lower())
        if matched:
            return matched
    return "Pemerintah Kota Surabaya (Lintas OPD)"


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def public_origin(request: Request | None = None) -> str:
    if os.getenv("VERCEL") == "1":
        return get_settings().auth_origin.rstrip("/")
    if request is not None:
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
        if host:
            return f"{proto}://{host}".rstrip("/")
        base = str(request.base_url).rstrip("/")
        if base:
            return base
    return get_settings().auth_origin.rstrip("/")


def tracking_url_for(code: str, origin: str | None = None) -> str:
    base = (origin or get_settings().auth_origin).rstrip("/")
    return f"{base}/lacak/{code}"


def build_ig_reply_template(
    *,
    code: str,
    summary: str | None,
    location_hint: str | None,
    status: str = "ASSIGNED",
    origin: str | None = None,
) -> str:
    url = tracking_url_for(code, origin=origin)
    topic = sanitize_public_summary(summary or "keluhan layanan publik").rstrip(".")
    if len(topic) > 85:
        topic = topic[:82].rstrip() + "…"
    loc = (location_hint or "").strip()
    loc_part = f" di {loc}" if loc and loc.lower() not in topic.lower() else ""

    if status == "APPROVED":
        return (
            f"Halo dulur, aduan terkait {topic}{loc_part} (#{code}) telah selesai ditangani dan diverifikasi. "
            f"Lihat progres dan dokumentasinya secara transparan di {url} (Kode: #{code})."
        )
    if status == "CLOSED_NO_ACTION":
        return (
            f"Halo dulur, aduan terkait {topic}{loc_part} (#{code}) telah selesai diverifikasi oleh petugas kami. "
            f"Lihat hasil pengecekannya secara transparan di {url} (Kode: #{code})."
        )
    return (
        f"Halo dulur, aduan terkait {topic}{loc_part} sudah kami terima dan sedang ditindaklanjuti petugas. "
        f"Pantau progresnya secara transparan di {url} (Kode: #{code})."
    )


def default_ig_reply_state(ctx: dict[str, Any]) -> dict[str, Any]:
    raw = ctx.get("ig_reply")
    if isinstance(raw, dict):
        return {
            "mode": raw.get("mode") or "manual_assist",
            "status": "REPLIED" if raw.get("status") == "REPLIED" else "PENDING",
            "replied_at": raw.get("replied_at"),
            "replied_by": raw.get("replied_by"),
        }
    return {
        "mode": "manual_assist",
        "status": "PENDING",
        "replied_at": None,
        "replied_by": None,
    }


def _approved_evidence_events(events: list[FindingAssignmentUpdate]) -> list[FindingAssignmentUpdate]:
    """Return ONLY report events whose revision was explicitly approved by an admin."""
    approved: list[FindingAssignmentUpdate] = []
    seen_revisions: set[int] = set()
    for idx, event in enumerate(events):
        if event.action != "APPROVE":
            continue
        expected_action = "REPORT_ACTION" if event.status == "APPROVED" else "REPORT_RESULT"
        for prev_idx in range(idx - 1, -1, -1):
            candidate = events[prev_idx]
            if candidate.action == expected_action:
                if candidate.evidence_key and candidate.revision not in seen_revisions:
                    approved.append(candidate)
                    seen_revisions.add(candidate.revision)
                break
            if candidate.action in {"RETURN", "APPROVE", "CLOSE"}:
                break
    return approved


def _public_status_meta(status: str, phase: str) -> dict[str, Any]:
    if status == "APPROVED":
        return {
            "status_code": "COMPLETED",
            "status_label": "Selesai Ditangani",
            "status_tone": "done",
            "status_description": "Penanganan lapangan telah selesai dan diverifikasi oleh tim SurabayaSambat.",
            "stage_index": 5,
            "closed_no_action": False,
        }
    if status == "CLOSED_NO_ACTION":
        return {
            "status_code": "VERIFIED_CLOSED",
            "status_label": "Selesai Diverifikasi",
            "status_tone": "done",
            "status_description": "Petugas telah memverifikasi lokasi; tidak ditemukan kendala aktif atau kondisi telah teratasi.",
            "stage_index": 3,
            "closed_no_action": True,
        }
    if status == "CANCELLED":
        return {
            "status_code": "CANCELLED",
            "status_label": "Penugasan Dibatalkan",
            "status_tone": "review",
            "status_description": "Penugasan ini telah dibatalkan atau dialihkan ke laporan terkait lainnya.",
            "stage_index": 2,
            "closed_no_action": True,
        }
    if status == "ACTION_REVIEW":
        return {
            "status_code": "FINAL_REVIEW",
            "status_label": "Verifikasi Akhir Penanganan",
            "status_tone": "review",
            "status_description": "Pekerjaan penanganan di lapangan telah dilaporkan dan sedang diverifikasi akhir.",
            "stage_index": 4,
            "closed_no_action": False,
        }
    if status == "AWAITING_DISPATCH":
        return {
            "status_code": "AWAITING_ACTION",
            "status_label": "Terverifikasi · Menyiapkan Penanganan",
            "status_tone": "review",
            "status_description": "Keluhan telah terkonfirmasi di lapangan dan sedang dijadwalkan tindak lanjut perbaikan.",
            "stage_index": 4,
            "closed_no_action": False,
        }
    if phase == "ACTION" and status in {"ASSIGNED", "IN_PROGRESS"}:
        return {
            "status_code": "HANDLING",
            "status_label": "Dalam Proses Penanganan",
            "status_tone": "running",
            "status_description": "Tim pelaksana lapangan sedang menangani keluhan ini di lokasi.",
            "stage_index": 4,
            "closed_no_action": False,
        }
    if status == "REPORTED":
        return {
            "status_code": "CHECK_REVIEW",
            "status_label": "Hasil Pengecekan Ditinjau",
            "status_tone": "review",
            "status_description": "Petugas telah melaporkan hasil pengecekan lapangan dan sedang ditinjau tim koordinasi.",
            "stage_index": 3,
            "closed_no_action": False,
        }
    if status == "IN_PROGRESS":
        return {
            "status_code": "CHECKING",
            "status_label": "Sedang Dicek di Lapangan",
            "status_tone": "running",
            "status_description": "Petugas lapangan sedang melakukan pengecekan dan verifikasi langsung di lokasi.",
            "stage_index": 3,
            "closed_no_action": False,
        }
    return {
        "status_code": "ASSIGNED",
        "status_label": "Ditugaskan ke Petugas",
        "status_tone": "running",
        "status_description": "Laporan telah diterima dan diteruskan kepada petugas lapangan untuk ditindaklanjuti.",
        "stage_index": 2,
        "closed_no_action": False,
    }


def _public_timeline(task: FindingAssignment, ctx: dict[str, Any], events: list[FindingAssignmentUpdate]) -> list[dict[str, Any]]:
    """Build citizen-safe chronological timeline without staff names or internal QA notes."""
    items: list[dict[str, Any]] = []
    source_at = ctx.get("source_at") or ctx.get("comment_created_at")
    if source_at:
        items.append({
            "title": "Laporan warga diterima sistem",
            "actor_role": "Sistem SurabayaSambat",
            "description": "Keluhan warga teridentifikasi melalui pemantauan aspirasi publik Kota Surabaya.",
            "timestamp": source_at,
            "phase_label": "Penerimaan",
        })

    kind_text = "klarifikasi" if task.kind == "CLARIFICATION" else "pengecekan lapangan"
    items.append({
        "title": "Ditugaskan ke petugas",
        "actor_role": "Admin SurabayaSambat",
        "description": f"Laporan telah diverifikasi awal dan diteruskan untuk {kind_text}.",
        "timestamp": _as_utc(task.created_at),
        "phase_label": "Penugasan",
    })

    for event in events:
        # Internal rework/return notes stay strictly internal.
        if event.action == "RETURN":
            continue
        phase = event.phase or "CHECK"
        phase_label = "Penanganan" if phase == "ACTION" else "Pengecekan"
        if event.action == "PROGRESS":
            title = "Pembaruan progres penanganan" if phase == "ACTION" else "Pengecekan berlangsung di lokasi"
            desc = (
                "Tim lapangan sedang melaksanakan perbaikan/tindakan di lokasi."
                if phase == "ACTION"
                else "Petugas sedang melakukan pengecekan kondisi di lapangan."
            )
            actor_role = "Petugas Lapangan Terverifikasi"
        elif event.action == "BLOCK":
            title = "Koordinasi kendala lapangan"
            desc = "Petugas sedang berkoordinasi terkait akses atau dukungan teknis di lapangan."
            actor_role = "Petugas Lapangan Terverifikasi"
        elif event.action == "UNBLOCK":
            title = "Kendala teratasi · Penanganan dilanjutkan"
            desc = "Koordinasi lapangan selesai dan pengerjaan kembali dilanjutkan."
            actor_role = "Petugas Lapangan Terverifikasi"
        elif event.action == "REPORT_RESULT":
            title = "Hasil pengecekan dilaporkan"
            desc = "Petugas telah mengirimkan laporan hasil pengecekan lapangan untuk ditinjau."
            actor_role = "Petugas Lapangan Terverifikasi"
        elif event.action == "APPROVE" and event.status == "AWAITING_DISPATCH":
            title = "Temuan terkonfirmasi"
            desc = "Hasil pengecekan disetujui. Laporan dilanjutkan ke tahap penjadwalan penanganan."
            actor_role = "Admin SurabayaSambat"
            phase_label = "Verifikasi"
        elif event.action == "DISPATCH":
            title = "Tim penanganan lapangan ditugaskan"
            desc = "Petugas pelaksana telah dijadwalkan untuk menuntaskan penanganan di lokasi."
            actor_role = "Admin SurabayaSambat"
            phase_label = "Penanganan"
        elif event.action == "REPORT_ACTION":
            title = "Hasil penanganan dilaporkan"
            desc = "Petugas telah menyelesaikan pekerjaan lapangan dan mengirim laporan verifikasi akhir."
            actor_role = "Petugas Lapangan Terverifikasi"
            phase_label = "Penanganan"
        elif event.action == "APPROVE" and event.status == "APPROVED":
            title = "Penanganan selesai & terverifikasi"
            desc = "Hasil tindak lanjut di lapangan telah disetujui dan aduan dinyatakan tuntas."
            actor_role = "Admin SurabayaSambat"
            phase_label = "Selesai"
        elif event.action == "CLOSE":
            title = "Verifikasi selesai · Ditutup"
            desc = "Hasil verifikasi lapangan menunjukkan tidak ada kendala aktif yang memerlukan tindakan lanjutan."
            actor_role = "Admin SurabayaSambat"
            phase_label = "Selesai"
        else:
            continue

        items.append({
            "title": title,
            "actor_role": actor_role,
            "description": desc,
            "timestamp": _as_utc(event.created_at),
            "phase_label": phase_label,
        })

    return items


def public_tracking_payload(
    task: FindingAssignment,
    events: list[FindingAssignmentUpdate],
    *,
    origin: str | None = None,
) -> dict[str, Any]:
    """Strict allowlist projection of an assignment for unauthenticated public viewing."""
    ctx = parse_context(task.context_json)
    code = resolve_tracking_code(task, ctx)
    latest = events[-1] if events else None
    status = latest.status if latest else "ASSIGNED"
    action_phase = bool(latest and latest.action_assignee_id)
    phase = "ACTION" if action_phase else "CHECK"
    meta = _public_status_meta(status, phase)

    match_loc = ctx.get("match_location") if isinstance(ctx.get("match_location"), dict) else {}
    location_display = (
        task.location_hint
        or match_loc.get("display_name")
        or match_loc.get("raw_text")
        or "Wilayah Kota Surabaya"
    )
    lat = match_loc.get("latitude") if match_loc.get("status") == "RESOLVED" else None
    lon = match_loc.get("longitude") if match_loc.get("status") == "RESOLVED" else None

    category_key = ctx.get("category_key")
    category_label = ctx.get("category") or CATEGORY_LABELS.get(category_key or "", "Layanan Publik Surabaya")
    raw_urgency = str(ctx.get("urgency") or "").lower()
    urgency_label = ctx.get("urgency_label") or URGENCY_LABELS.get(raw_urgency) or None

    due_at = latest.action_due_at if action_phase and latest else task.due_at
    updated_at = latest.created_at if latest else task.created_at

    approved_evidence = _approved_evidence_events(events)
    public_evidence = [
        {
            "revision": ev.revision,
            "phase_label": "Dokumentasi Penanganan" if (ev.phase or "CHECK") == "ACTION" else "Dokumentasi Pengecekan",
            "timestamp": _as_utc(ev.created_at),
            "url": f"/api/public/track/{code}/evidence/{ev.revision}",
        }
        for ev in approved_evidence
    ]

    steps = []
    for step in PUBLIC_STEPS:
        idx = step["index"]
        if meta["closed_no_action"]:
            state = "done" if idx <= 3 else "skipped"
        elif idx < meta["stage_index"] or (meta["stage_index"] == 5 and idx == 5):
            state = "done"
        elif idx == meta["stage_index"]:
            state = "current"
        else:
            state = "upcoming"
        steps.append({**step, "state": state})

    return {
        "tracking_code": code,
        "tracking_url": tracking_url_for(code, origin=origin),
        "simulation_demo": is_simulated(task.id, ctx),
        "demo_illustration": demo_illustration(task.id, ctx),
        "status_code": meta["status_code"],
        "status_label": meta["status_label"],
        "status_tone": meta["status_tone"],
        "status_description": meta["status_description"],
        "stage_index": meta["stage_index"],
        "closed_no_action": meta["closed_no_action"],
        "steps": steps,
        "summary": sanitize_public_summary(ctx.get("summary")),
        "category_label": category_label,
        "urgency_label": urgency_label,
        "opd_unit": resolve_opd_unit(category_key, category_label),
        "kind_label": "Klarifikasi" if task.kind == "CLARIFICATION" else "Cek & Penanganan Lapangan",
        "location": {
            "display_name": location_display,
            "latitude": lat if isinstance(lat, (int, float)) else None,
            "longitude": lon if isinstance(lon, (int, float)) else None,
        },
        "reported_at": ctx.get("source_at") or ctx.get("comment_created_at"),
        "assigned_at": _as_utc(task.created_at),
        "target_due_at": _as_utc(due_at),
        "updated_at": _as_utc(updated_at),
        "timeline": _public_timeline(task, ctx, events),
        "public_evidence": public_evidence,
    }


def _find_assignment_by_code(db: Session, code: str) -> FindingAssignment | None:
    # Fast path: tasks that persisted tracking_code inside context_json.
    needle = f'"tracking_code": "{code}"'
    compact_needle = f'"tracking_code":"{code}"'
    candidates = db.scalars(
        select(FindingAssignment).where(
            FindingAssignment.context_json.contains(compact_needle)
            | FindingAssignment.context_json.contains(needle)
        )
    ).all()
    for task in candidates:
        if resolve_tracking_code(task) == code:
            return task
    # Fallback path: pre-existing assignments whose code is deterministically derived from id.
    all_tasks = db.scalars(select(FindingAssignment)).all()
    for task in all_tasks:
        if resolve_tracking_code(task) == code:
            return task
    return None


def _load_events(db: Session, assignment_id: str) -> list[FindingAssignmentUpdate]:
    return list(
        db.scalars(
            select(FindingAssignmentUpdate)
            .where(FindingAssignmentUpdate.assignment_id == assignment_id)
            .order_by(FindingAssignmentUpdate.revision.asc())
        ).all()
    )


def public_tracking_router(*, hosted: bool = False) -> APIRouter:
    router = APIRouter(prefix="/api/public/track", tags=["public tracking"])
    limiter = PublicTrackRateLimit(max_requests=60, window_seconds=60)

    @router.get("")
    def showcase_tracked_cases(request: Request, response: Response, demo: bool = False, db: Session = Depends(get_db)):
        """Return up to 4 representative public tracked cases across statuses for discovery."""
        response.headers["Cache-Control"] = "no-store"
        origin = public_origin(request)
        query = select(FindingAssignment)
        if demo:
            fixtures = {task.id: task for task in db.scalars(query.where(FindingAssignment.id.in_(DEMO_SHOWCASE_IDS)))}
            tasks = [fixtures[task_id] for task_id in DEMO_SHOWCASE_IDS if task_id in fixtures]
        else:
            tasks = list(db.scalars(query.order_by(FindingAssignment.created_at.desc()).limit(30)))
        if not tasks:
            return {"items": [], "total_tracked": 0}

        buckets: dict[str, list[dict[str, Any]]] = {"running": [], "review": [], "done": []}
        cards = []
        for task in tasks:
            events = _load_events(db, task.id)
            full = public_tracking_payload(task, events, origin=origin)
            card = {
                "tracking_code": full["tracking_code"],
                "tracking_url": full["tracking_url"],
                "summary": full["summary"],
                "category_label": full["category_label"],
                "opd_unit": full["opd_unit"],
                "location_display": full["location"]["display_name"],
                "status_label": full["status_label"],
                "status_tone": full["status_tone"],
                "stage_index": full["stage_index"],
                "updated_at": full["updated_at"],
                "simulation_demo": full["simulation_demo"],
                "demo_illustration": full["demo_illustration"],
            }
            cards.append(card)
            buckets.setdefault(full["status_tone"], []).append(card)

        if demo:
            return {"items": cards, "total_tracked": len(cards)}

        picked: list[dict[str, Any]] = []
        for tone in ("running", "review", "done", "done"):
            if buckets.get(tone):
                picked.append(buckets[tone].pop(0))
        if len(picked) < 4:
            for tone in ("running", "review", "done"):
                while buckets.get(tone) and len(picked) < 4:
                    picked.append(buckets[tone].pop(0))

        total_tracked = db.scalar(select(func.count(FindingAssignment.id))) or 0
        return {"items": picked[:4], "total_tracked": total_tracked}

    @router.get("/{raw_code}")
    def track_by_code(raw_code: str, request: Request, response: Response, db: Session = Depends(get_db)):
        limiter.check(_client_ip(request))
        response.headers["Cache-Control"] = "no-store"
        code = normalize_tracking_code(raw_code)
        if not code:
            raise HTTPException(
                404,
                "Format kode lacak tidak dikenali. Gunakan format seperti SBY-56789 atau 5 digit angka.",
            )
        task = _find_assignment_by_code(db, code)
        if task is None:
            raise HTTPException(
                404,
                f"Kode lacak #{code} tidak ditemukan. Periksa kembali penulisan kode dari balasan Instagram kami.",
            )
        events = _load_events(db, task.id)
        return public_tracking_payload(task, events, origin=public_origin(request))

    @router.get("/{raw_code}/evidence/{revision}")
    def public_evidence_photo(raw_code: str, revision: int, request: Request, db: Session = Depends(get_db)):
        limiter.check(_client_ip(request))
        code = normalize_tracking_code(raw_code)
        if not code:
            raise HTTPException(404, "Dokumentasi tidak ditemukan.")
        task = _find_assignment_by_code(db, code)
        if task is None:
            raise HTTPException(404, "Dokumentasi tidak ditemukan.")
        events = _load_events(db, task.id)
        approved = {ev.revision: ev for ev in _approved_evidence_events(events)}
        event = approved.get(revision)
        if event is None or not event.evidence_key:
            raise HTTPException(404, "Dokumentasi tidak ditemukan atau belum diverifikasi.")
        data = EvidenceStorage(hosted and os.getenv("VERCEL") == "1").get(event.evidence_key)
        return Response(
            data,
            media_type="image/jpeg",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
        )

    return router
