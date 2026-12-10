"""Vercel-only interactive demo engine and idempotent assignment seeder.

Keeps demo acquisition runs, AI analysis runs, and audit feedback persisted in a
compact compressed HTTP-only cookie so multi-instance Vercel serverless requests
stay completely consistent with zero Supabase schema changes.
"""

from __future__ import annotations

import base64
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
import math
import os
from pathlib import Path
from secrets import token_urlsafe
import time
from typing import Any
import zlib

from argon2 import PasswordHasher
from fastapi import HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.assignments import context as assignment_context, snapshot_ref
from app.config import PROJECT_ROOT, Settings
from app.database.models import FindingAssignment, FindingAssignmentUpdate, StaffAccount, utcnow
from app.demo_examples import demo_uuid as _demo_uuid
from app.domain import UserRole
from app.hosted_demo_corpus import (
    BATCH_SIZE,
    CATEGORIES,
    INITIAL_PENDING_COUNT,
    URGENCY_LABELS,
    build_batch_posts,
    get_batch_entries,
    get_entries_up_to_batch,
)

DEMO_COOKIE = "surabayasambat_demo_state"
DEMO_COOKIE_MAX_AGE = 12 * 60 * 60
ACQ_DURATION_SECONDS = 9.0
STOP_GRACE_SECONDS = 0.8
ROOT = Path(PROJECT_ROOT)
_SEED_CHECKED = False
_PASSWORDS = PasswordHasher()

DEMO_OFFICERS: tuple[tuple[str, str], ...] = (
    ("petugas.utara", "Budi Santoso (Tim Lapangan Utara)"),
    ("petugas.timur", "Siti Rahmawati (Tim Lapangan Timur)"),
    ("petugas.selatan", "Agus Prasetyo (Tim Lapangan Selatan)"),
)


def _iso(ts: float | datetime | None) -> str | None:
    if ts is None:
        return None
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _default_state() -> dict[str, Any]:
    return {
        "v": 1,
        "ab": 0,          # completed acquisition batches (batch 0 is preloaded)
        "ap": 0,          # extra partial comments from stopped runs
        "ar": None,       # active/last acquisition run
        "ah": [],         # compact history: [id, batch, start_ts, end_ts, status, posts, comments, calls]
        "ai_on": True,
        "an": 0,          # total synthetic comments analyzed
        "air": None,      # active/last AI run
        "fb": {},         # prediction_id(str) -> "accurate" | "questionable"
        "src_add": [],    # added sources
        "src_del": [],    # removed source keys
        "cfg": None,      # monitoring settings override
    }


def _decode_state(raw: str | None) -> dict[str, Any]:
    if not raw or len(raw) > 3800:
        return _default_state()
    try:
        padded = raw + "=" * (-len(raw) % 4)
        blob = zlib.decompress(base64.urlsafe_b64decode(padded.encode("ascii")))
        parsed = json.loads(blob.decode("utf-8"))
        if not isinstance(parsed, dict):
            return _default_state()
        merged = _default_state()
        merged.update(parsed)
        if not isinstance(merged["ah"], list):
            merged["ah"] = []
        if not isinstance(merged["fb"], dict):
            merged["fb"] = {}
        if not isinstance(merged["src_add"], list):
            merged["src_add"] = []
        if not isinstance(merged["src_del"], list):
            merged["src_del"] = []
        return merged
    except Exception:
        return _default_state()


def _encode_state(state: dict[str, Any]) -> str:
    compact = dict(state)
    compact["ah"] = list(state.get("ah", []))[:15]
    fb = dict(state.get("fb", {}))
    if len(fb) > 40:
        keys = list(fb.keys())[-40:]
        fb = {k: fb[k] for k in keys}
    compact["fb"] = fb
    raw = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compressed = zlib.compress(raw, level=6)
    return base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")


def write_state_cookie(response: Response, state: dict[str, Any], settings: Settings) -> None:
    response.set_cookie(
        DEMO_COOKIE,
        _encode_state(state),
        max_age=DEMO_COOKIE_MAX_AGE,
        httponly=True,
        secure=settings.auth_origin.startswith("https:"),
        samesite="lax",
        path="/",
    )


def _available_synthetic_count(state: dict[str, Any]) -> int:
    completed_batches = int(state.get("ab") or 0)
    partial = int(state.get("ap") or 0)
    return INITIAL_PENDING_COUNT + completed_batches * BATCH_SIZE + partial


def _resolve_state(state: dict[str, Any], now: float | None = None) -> tuple[dict[str, Any], bool]:
    """Advance any completed acquisition/AI runs deterministically based on wall-clock elapsed time."""
    ts = now if now is not None else time.time()
    dirty = False

    ar = state.get("ar")
    if isinstance(ar, dict) and ar.get("done") is not True:
        start_ts = float(ar["t"])
        duration = float(ar["d"])
        stop_ts = float(ar.get("s") or 0.0)
        batch_num = int(ar["b"])
        if stop_ts > 0 and ts >= stop_ts + STOP_GRACE_SECONDS:
            elapsed_before_stop = max(0.0, stop_ts - start_ts)
            ratio = min(0.95, elapsed_before_stop / max(duration, 1.0))
            partial_comments = max(6, min(BATCH_SIZE - 1, int(BATCH_SIZE * ratio))) if ratio >= 0.35 else 0
            posts_found = max(1, min(5, int(5 * min(1.0, ratio / 0.32))))
            calls = max(2, posts_found + (partial_comments // 8))
            ar["done"] = True
            ar["st"] = "STOPPED"
            ar["et"] = stop_ts + STOP_GRACE_SECONDS
            ar["pc"] = partial_comments
            ar["pf"] = posts_found
            ar["cl"] = calls
            if partial_comments > 0:
                state["ab"] = max(int(state.get("ab") or 0), batch_num - 1)
                state["ap"] = min(BATCH_SIZE - 1, int(state.get("ap") or 0) + partial_comments)
            history_row = [ar["id"], batch_num, round(start_ts, 2), round(ar["et"], 2), "STOPPED", posts_found, partial_comments, calls]
            if not any(row[0] == ar["id"] for row in state["ah"]):
                state["ah"].insert(0, history_row)
            dirty = True
        elif stop_ts == 0 and ts >= start_ts + duration:
            end_ts = start_ts + duration
            ar["done"] = True
            ar["st"] = "COMPLETED"
            ar["et"] = end_ts
            ar["pc"] = BATCH_SIZE
            ar["pf"] = 5
            ar["cl"] = 10
            state["ab"] = max(int(state.get("ab") or 0), batch_num)
            state["ap"] = 0
            history_row = [ar["id"], batch_num, round(start_ts, 2), round(end_ts, 2), "COMPLETED", 5, BATCH_SIZE, 10]
            if not any(row[0] == ar["id"] for row in state["ah"]):
                state["ah"].insert(0, history_row)
            dirty = True

    air = state.get("air")
    if isinstance(air, dict) and air.get("done") is not True:
        start_ts = float(air["t"])
        duration = float(air["d"])
        if ts >= start_ts + duration:
            end_ts = start_ts + duration
            air["done"] = True
            air["st"] = "COMPLETED"
            air["et"] = end_ts
            target_end = int(air["fr"]) + int(air["n"])
            state["an"] = max(int(state.get("an") or 0), target_end)
            dirty = True

    return state, dirty


def load_demo_state(request: Request) -> tuple[dict[str, Any], bool]:
    state = _decode_state(request.cookies.get(DEMO_COOKIE))
    return _resolve_state(state)


# ---------------------------------------------------------------------------
# Cached base snapshot loaders (read-only)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _base_sources() -> list[dict[str, Any]]:
    return json.loads((ROOT / "api/acquisition_sources.json").read_text(encoding="utf-8"))["sources"]


@lru_cache(maxsize=1)
def _base_runs() -> list[dict[str, Any]]:
    return json.loads((ROOT / "api/acquisition_runs_page.json").read_text(encoding="utf-8"))["runs"]


@lru_cache(maxsize=1)
def _base_posts() -> tuple[list[dict[str, Any]], int]:
    data = json.loads((ROOT / "api/posts.json").read_text(encoding="utf-8"))
    return data["posts"], int(data.get("total") or len(data["posts"]))


@lru_cache(maxsize=1)
def _base_comments() -> tuple[list[dict[str, Any]], int]:
    data = json.loads((ROOT / "api/acquisition_comments.json").read_text(encoding="utf-8"))
    return data["comments"], int(data.get("total") or len(data["comments"]))


@lru_cache(maxsize=1)
def _base_usage() -> dict[str, Any]:
    return json.loads((ROOT / "api/usage.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _base_settings() -> dict[str, Any]:
    return json.loads((ROOT / "api/monitoring-settings.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _base_status() -> dict[str, Any]:
    return json.loads((ROOT / "api/acquisition_status.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _base_audit_items() -> list[dict[str, Any]]:
    """Normalize legacy flat api/analysis-audit.json items into AnalysisAuditPublic item format."""
    raw = json.loads((ROOT / "api/analysis-audit.json").read_text(encoding="utf-8"))
    items: list[dict[str, Any]] = []
    for row in raw.get("items", []):
        is_complaint = row.get("is_complaint")
        fallback_used = bool(row.get("fallback_used"))
        schema_valid = row.get("schema_valid", True)
        provider = row.get("model_provider") or "sahabat_ai"
        prompt_ver = row.get("prompt_version") or "complaint-extraction-v3"
        category = row.get("category")
        urgency = row.get("urgency")
        summary = row.get("summary")
        raw_text = row.get("raw_text") or ""
        if fallback_used:
            quality_state = "FALLBACK_PERLU_DIPERIKSA"
            analysis_status = "REVIEW_REQUIRED"
            grounding_label = "review"
        elif not schema_valid or str(provider).startswith("legacy"):
            quality_state = "HASIL_LAMA"
            analysis_status = "LEGACY"
            grounding_label = "review"
        else:
            quality_state = "SAHABAT_VALID"
            analysis_status = "COMPLETED"
            grounding_label = "strong"
        evidence_spans = [raw_text[:120]] if (is_complaint and raw_text) else []
        prediction = {
            "id": row.get("prediction_id"),
            "signal_id": row.get("signal_id"),
            "model_provider": provider,
            "model_id": row.get("model_id") or "Sambat-AI (Sahabat-AI v1 Q4_K_M)",
            "model_version": row.get("model_version") or "local-ollama",
            "prompt_version": prompt_ver,
            "is_complaint": bool(is_complaint) if is_complaint is not None else False,
            "category": category,
            "urgency": urgency,
            "summary": summary,
            "evidence_spans": evidence_spans,
            "location_mentions": [],
            "schema_valid": bool(schema_valid),
            "fallback_used": fallback_used,
            "fallback_reason": row.get("fallback_reason"),
            "needs_human_review": fallback_used,
            "latency_ms": row.get("latency_ms"),
            "created_at": row.get("created_at"),
        }
        items.append({
            "signal_id": row.get("signal_id"),
            "raw_text": raw_text,
            "source_account": row.get("source_account") or "@aslisuroboyo",
            "post_url": None,
            "comment_created_at": row.get("comment_created_at"),
            "created_at": row.get("created_at"),
            "is_baseline": True,
            "analysis_status": analysis_status,
            "quality_state": quality_state,
            "category_label": CATEGORIES.get(category, category) if category else None,
            "prediction_id": row.get("prediction_id"),
            "prediction": prediction,
            "grounding": {
                "score": 90 if grounding_label == "strong" else 65,
                "label": grounding_label,
                "evidence_exact": grounding_label == "strong",
                "issues": ["FALLBACK_USED"] if fallback_used else [],
            },
            "attempt_count": 1,
            "attempts": [{
                "id": row.get("prediction_id"),
                "provider": provider,
                "model_id": prediction["model_id"],
                "prompt_version": prompt_ver,
                "schema_valid": bool(schema_valid),
                "fallback_used": fallback_used,
                "error_type": None,
                "latency_ms": row.get("latency_ms") or 2400,
                "created_at": row.get("created_at"),
            }],
            "latest_error": None,
            "human_feedback": None,
            "feedback_reviewed_at": None,
        })
    return items


@lru_cache(maxsize=1)
def _base_dashboard_bundle() -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """Load base analytics_dashboard.json + all table, map, and urgent items across pages 1..5."""
    directory = ROOT / "api"
    first = json.loads((directory / "analytics_dashboard.json").read_text(encoding="utf-8"))
    metadata = json.loads((directory / "analytics_match_metadata.json").read_text(encoding="utf-8"))
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(item: dict[str, Any]) -> None:
        if not item.get("signal_id"):
            return
        ref = snapshot_ref(item)
        if ref in seen:
            return
        seen.add(ref)
        item["assignment_ref"] = ref
        stored = metadata.get(ref, {})
        item.setdefault("comment_created_at", stored.get("comment_created_at"))
        if isinstance(item.get("location"), dict):
            item["location"].setdefault("match_type", stored.get("match_type"))
        items.append(item)

    for page in range(1, 6):
        path = directory / ("analytics_dashboard.json" if page == 1 else f"analytics_dashboard_page_{page}.json")
        if not path.is_file():
            break
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data["table"]["items"]:
            _add(item)
    for item in [*first.get("urgent_items", []), *first.get("map_points", [])]:
        _add(item)
    return first, items, metadata


def _batch_timestamps(state: dict[str, Any]) -> dict[int, datetime]:
    """Map batch_index -> completion datetime from run history so freshly scraped batches show live times."""
    mapping: dict[int, datetime] = {}
    for row in state.get("ah", []):
        if len(row) >= 4:
            batch_num = int(row[1])
            end_ts = float(row[3])
            mapping[batch_num] = datetime.fromtimestamp(end_ts, tz=timezone.utc)
    return mapping


def _collected_entries(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return all collected synthetic entries (batch 0 + completed batches + partial) oldest-to-newest."""
    max_batch = int(state.get("ab") or 0)
    partial = int(state.get("ap") or 0)
    entries = get_entries_up_to_batch(max_batch)
    if partial > 0:
        next_entries = get_batch_entries(max_batch + 1)
        entries.extend(next_entries[:partial])
    return entries


def _current_ai_counts(state: dict[str, Any], now: float | None = None) -> tuple[int, int, int, int, int | None, bool]:
    """Return (effective_analyzed, running_from, running_req, running_processed, current_sig_id, is_running)."""
    ts = now if now is not None else time.time()
    base_an = int(state.get("an") or 0)
    air = state.get("air")
    if isinstance(air, dict) and air.get("done") is not True:
        start_ts = float(air["t"])
        duration = max(1.0, float(air["d"]))
        req = int(air["n"])
        fr = int(air["fr"])
        ratio = min(0.99, max(0.0, (ts - start_ts) / duration))
        processed = min(req - 1, int(req * ratio)) if req > 1 else 0
        eff = max(base_an, fr + processed)
        entries = _collected_entries(state)
        cur_idx = min(len(entries) - 1, fr + processed) if entries else -1
        cur_sig = entries[cur_idx]["signal_id"] if cur_idx >= 0 else None
        return eff, fr, req, processed, cur_sig, True
    return base_an, 0, 0, 0, None, False


# ---------------------------------------------------------------------------
# Acquisition Simulation Endpoints
# ---------------------------------------------------------------------------

def effective_sources(state: dict[str, Any]) -> list[dict[str, Any]]:
    deleted = set(state.get("src_del", []))
    sources = [deepcopy(src) for src in _base_sources() if src["source_key"] not in deleted]
    for added in state.get("src_add", []):
        if added.get("source_key") not in deleted:
            sources.append(deepcopy(added))
    return sources


def start_acquisition(state: dict[str, Any]) -> dict[str, Any]:
    ar = state.get("ar")
    if isinstance(ar, dict) and ar.get("done") is not True:
        raise HTTPException(409, "Pengambilan data sedang berjalan.")
    if not effective_sources(state):
        raise HTTPException(422, "Tambahkan minimal satu akun sumber terlebih dahulu.")
    now = time.time()
    next_batch = int(state.get("ab") or 0) + 1
    run_id = f"acq-live-{next_batch:02d}-{int(now) % 100000:05d}"
    state["ar"] = {
        "id": run_id,
        "b": next_batch,
        "t": round(now, 2),
        "d": ACQ_DURATION_SECONDS,
        "s": 0,
        "done": False,
    }
    return {
        "run_id": run_id,
        "id": run_id,
        "status": "QUEUED",
        "trigger": "manual",
        "message": "Pengambilan data terbaru dimulai.",
    }


def stop_acquisition(state: dict[str, Any]) -> dict[str, Any]:
    ar = state.get("ar")
    if not isinstance(ar, dict) or ar.get("done") is True:
        return {"status": "IDLE", "message": "Tidak ada proses pengambilan data yang berjalan."}
    if not ar.get("s"):
        ar["s"] = round(time.time(), 2)
    return {
        "run_id": ar["id"],
        "status": "STOPPING",
        "message": "Permintaan berhenti diterima. Menyelesaikan langkah yang aman…",
    }


def acquisition_status_payload(state: dict[str, Any]) -> dict[str, Any]:
    ar = state.get("ar")
    if not isinstance(ar, dict):
        return deepcopy(_base_status())
    sources_count = max(1, len(effective_sources(state)))
    now = time.time()
    start_ts = float(ar["t"])
    duration = max(1.0, float(ar["d"]))
    stop_ts = float(ar.get("s") or 0.0)
    run_id = ar["id"]
    batch_num = int(ar["b"])

    if ar.get("done") is True:
        final_status = ar.get("st") or "COMPLETED"
        comments_count = int(ar.get("pc", BATCH_SIZE))
        posts_found = int(ar.get("pf", 5))
        calls = int(ar.get("cl", 10))
        end_ts = float(ar.get("et") or (start_ts + duration))
        msg = (
            f"Pengambilan data dihentikan dengan aman ({comments_count} komentar tersimpan)."
            if final_status == "STOPPED"
            else f"Pengambilan data terbaru selesai — {comments_count} komentar warga Surabaya tersimpan (Batch #{batch_num})."
        )
        run = {
            "id": run_id,
            "run_id": run_id,
            "trigger": "manual",
            "status": final_status,
            "current_stage": final_status,
            "stage": final_status,
            "progress_message": msg,
            "message": msg,
            "source_total": sources_count,
            "source_processed": sources_count if final_status == "COMPLETED" else max(1, min(sources_count, posts_found)),
            "queue_total": posts_found,
            "queue_processed": posts_found,
            "discovered_count": posts_found,
            "inserted_count": comments_count,
            "duplicate_count": 3 if final_status == "COMPLETED" else 1,
            "rejected_count": 0,
            "comment_count": comments_count,
            "baseline_count": 0,
            "failed_count": 0,
            "external_request_count": calls,
            "billable_request_count": calls,
            "estimated_cost": round(calls * 0.032, 3),
            "stop_requested": final_status == "STOPPED",
            "error_type": None,
            "started_at": _iso(start_ts),
            "finished_at": _iso(end_ts),
            "updated_at": _iso(end_ts),
            "progress_percent": 100 if final_status == "COMPLETED" else max(10, int(comments_count / BATCH_SIZE * 100)),
        }
        return {
            "is_running": False,
            "run": run,
            "progress_percent": run["progress_percent"],
            "stage": final_status,
            "message": msg,
        }

    elapsed = max(0.0, now - start_ts)
    ratio = min(0.99, elapsed / duration)
    pct = max(5, min(98, int(ratio * 100)))

    if stop_ts > 0:
        status_code = "STOPPING"
        stage = "PERSISTING"
        msg = "Permintaan berhenti diterima. Menyimpan komentar yang sudah terkumpul…"
        src_proc = sources_count
        q_total = 5
        q_proc = max(1, min(5, int(5 * ratio)))
        disc = 5
        cmts = max(4, int(BATCH_SIZE * ratio))
    elif ratio < 0.17:
        status_code = "RUNNING"
        stage = "DISCOVERY"
        src_proc = max(1, min(sources_count, math.ceil(sources_count * (ratio / 0.17))))
        disc = max(1, min(5, math.ceil(5 * (ratio / 0.17))))
        q_total = disc
        q_proc = 0
        cmts = 0
        msg = f"Menemukan post terbaru dari {src_proc}/{sources_count} akun sumber Surabaya…"
    elif ratio < 0.33:
        status_code = "RUNNING"
        stage = "RELEVANCE_SCORING"
        src_proc = sources_count
        disc = 5
        q_total = 5
        q_proc = 0
        cmts = 0
        msg = "Menilai relevansi caption post terhadap isu layanan publik Kota Surabaya…"
    elif ratio < 0.45:
        status_code = "RUNNING"
        stage = "POST_QUEUE"
        src_proc = sources_count
        disc = 5
        q_total = 5
        q_proc = 1
        cmts = 3
        msg = "Menyiapkan antrean pengambilan komentar dari 5 post relevan…"
    elif ratio < 0.85:
        status_code = "RUNNING"
        stage = "COMMENT_SCRAPING"
        sub = (ratio - 0.45) / 0.40
        src_proc = sources_count
        disc = 5
        q_total = 5
        q_proc = max(1, min(5, 1 + int(sub * 4)))
        cmts = max(5, min(BATCH_SIZE, int(5 + sub * (BATCH_SIZE - 5))))
        msg = f"Mengambil komentar warga ({cmts}/{BATCH_SIZE}) dari post @ericahyadi_, @dishubsurabaya, @aslisuroboyo…"
    elif ratio < 0.94:
        status_code = "RUNNING"
        stage = "DEDUPLICATION"
        src_proc = sources_count
        disc = 5
        q_total = 5
        q_proc = 5
        cmts = BATCH_SIZE
        msg = "Menghapus duplikat komentar dan menormalkan teks dialek Suroboyoan…"
    else:
        status_code = "RUNNING"
        stage = "PERSISTING"
        src_proc = sources_count
        disc = 5
        q_total = 5
        q_proc = 5
        cmts = BATCH_SIZE
        msg = f"Menyimpan {BATCH_SIZE} komentar baru ke basis data SurabayaSambat…"

    calls = max(1, src_proc + q_proc)
    run = {
        "id": run_id,
        "run_id": run_id,
        "trigger": "manual",
        "status": status_code,
        "current_stage": stage,
        "stage": stage,
        "progress_message": msg,
        "message": msg,
        "source_total": sources_count,
        "source_processed": src_proc,
        "queue_total": q_total,
        "queue_processed": q_proc,
        "discovered_count": disc,
        "inserted_count": cmts,
        "duplicate_count": 3 if ratio >= 0.85 else 0,
        "rejected_count": 0,
        "comment_count": cmts,
        "baseline_count": 0,
        "failed_count": 0,
        "external_request_count": calls,
        "billable_request_count": calls,
        "estimated_cost": round(calls * 0.032, 3),
        "stop_requested": stop_ts > 0,
        "error_type": None,
        "started_at": _iso(start_ts),
        "finished_at": None,
        "updated_at": _iso(now),
        "progress_percent": pct,
    }
    return {
        "is_running": True,
        "run": run,
        "progress_percent": pct,
        "stage": stage,
        "message": msg,
    }


def acquisition_runs_payload(state: dict[str, Any], page: int = 1, per_page: int = 15) -> dict[str, Any]:
    sources_count = max(1, len(effective_sources(state)))
    demo_runs: list[dict[str, Any]] = []
    # Include active run at top if currently running
    ar = state.get("ar")
    if isinstance(ar, dict) and ar.get("done") is not True:
        demo_runs.append(acquisition_status_payload(state)["run"])
    for row in state.get("ah", []):
        run_id, batch_num, start_ts, end_ts, st, posts_c, cmts_c, calls = row
        msg = (
            f"Pengambilan data selesai — {cmts_c} komentar warga Surabaya (Batch #{batch_num})."
            if st == "COMPLETED"
            else f"Pengambilan data dihentikan dengan aman ({cmts_c} komentar tersimpan)."
        )
        demo_runs.append({
            "id": run_id,
            "run_id": run_id,
            "trigger": "manual",
            "status": st,
            "current_stage": st,
            "stage": st,
            "progress_message": msg,
            "message": msg,
            "source_total": sources_count,
            "source_processed": sources_count,
            "queue_total": posts_c,
            "queue_processed": posts_c,
            "discovered_count": posts_c,
            "inserted_count": cmts_c,
            "duplicate_count": 3 if st == "COMPLETED" else 1,
            "rejected_count": 0,
            "comment_count": cmts_c,
            "baseline_count": 0,
            "failed_count": 0,
            "external_request_count": calls,
            "billable_request_count": calls,
            "estimated_cost": round(calls * 0.032, 3),
            "stop_requested": st == "STOPPED",
            "error_type": None,
            "started_at": _iso(start_ts),
            "finished_at": _iso(end_ts),
            "updated_at": _iso(end_ts),
            "progress_percent": 100 if st == "COMPLETED" else max(10, int(cmts_c / BATCH_SIZE * 100)),
        })
    combined = [*demo_runs, *deepcopy(_base_runs())]
    total = len(combined)
    start = max(0, (page - 1) * per_page)
    return {"runs": combined[start:start + per_page], "total": total, "page": page, "per_page": per_page}


def acquisition_posts_payload(state: dict[str, Any], page: int = 1, per_page: int = 20) -> dict[str, Any]:
    completed_batches = int(state.get("ab") or 0)
    timestamps = _batch_timestamps(state)
    demo_posts: list[dict[str, Any]] = []
    for b in range(completed_batches, 0, -1):
        demo_posts.extend(build_batch_posts(b, discovered_at=timestamps.get(b)))
    base_posts, base_total = _base_posts()
    combined = [*demo_posts, *deepcopy(base_posts)]
    total = base_total + len(demo_posts)
    start = max(0, (page - 1) * per_page)
    return {"posts": combined[start:start + per_page], "total": total, "page": page, "per_page": per_page}


def acquisition_comments_payload(state: dict[str, Any], page: int = 1, per_page: int = 20) -> dict[str, Any]:
    entries = _collected_entries(state)
    timestamps = _batch_timestamps(state)
    eff_an, run_fr, run_req, _, cur_sig, ai_running = _current_ai_counts(state)

    demo_comments: list[dict[str, Any]] = []
    for entry in reversed(entries):
        idx = entry["global_index"]
        batch_num = entry["batch_index"]
        b_time = timestamps.get(batch_num)
        if b_time is not None:
            scraped_iso = b_time.isoformat()
            comment_iso = (b_time - timedelta(minutes=3 + (idx % 27))).isoformat()
        else:
            scraped_iso = entry["default_scraped_at"]
            comment_iso = entry["default_comment_at"]
        if idx < eff_an:
            a_status = "COMPLETED"
        elif ai_running and run_fr <= idx < run_fr + run_req:
            a_status = "RUNNING" if entry["signal_id"] == cur_sig else "PENDING"
        else:
            a_status = "NOT_REQUESTED"
        demo_comments.append({
            "id": entry["signal_id"],
            "signal_id": entry["signal_id"],
            "signal_hash": entry["signal_hash"],
            "platform": entry["platform"],
            "source_account": entry["source_account"],
            "post_id": entry["post_id"],
            "post_url": entry["post_url"],
            "raw_text": entry["raw_text"],
            "comment_text": entry["raw_text"],
            "comment_created_at": comment_iso,
            "scraped_at": scraped_iso,
            "is_baseline": False,
            "analysis_status": a_status,
        })

    base_comments, base_total = _base_comments()
    # Batch 0 represents the 16 unanalyzed comments already within base_total=2960; extra batches add to total.
    extra_count = max(0, len(entries) - INITIAL_PENDING_COUNT)
    total = base_total + extra_count
    combined = [*demo_comments, *deepcopy(base_comments)]
    start = max(0, (page - 1) * per_page)
    return {"comments": combined[start:start + per_page], "total": total, "page": page, "per_page": per_page}


def acquisition_usage_payload(state: dict[str, Any]) -> dict[str, Any]:
    usage = deepcopy(_base_usage())
    extra_calls = sum(int(row[7]) for row in state.get("ah", []))
    ar = state.get("ar")
    if isinstance(ar, dict) and ar.get("done") is not True:
        extra_calls += int(acquisition_status_payload(state)["run"]["external_request_count"])
    cost_per_call = float(usage.get("cost_per_call") or 0.032)
    extra_cost = round(extra_calls * cost_per_call, 3)
    usage["today_calls"] = int(usage.get("today_calls", 0)) + extra_calls
    usage["today_cost"] = round(float(usage.get("today_cost", 0.0)) + extra_cost, 3)
    usage["week_calls"] = int(usage.get("week_calls", 0)) + extra_calls
    usage["week_cost"] = round(float(usage.get("week_cost", 0.0)) + extra_cost, 3)
    usage["total_calls"] = int(usage.get("total_calls", 0)) + extra_calls
    usage["total_cost"] = round(float(usage.get("total_cost", 0.0)) + extra_cost, 3)
    usage["billable_successes"] = int(usage.get("billable_successes", 0)) + extra_calls
    return usage


def add_demo_source(state: dict[str, Any], profile_url: str, priority_level: int = 3) -> dict[str, Any]:
    cleaned = (profile_url or "").strip()
    if not cleaned:
        raise HTTPException(422, "Masukkan URL profil atau @username akun sumber.")
    handle = cleaned.rstrip("/").split("/")[-1].lstrip("@")
    if not handle:
        raise HTTPException(422, "Format akun sumber tidak valid.")
    account = f"@{handle}"
    existing = effective_sources(state)
    if any(src["source_account"].casefold() == account.casefold() for src in existing):
        raise HTTPException(409, "Akun sumber sudah terdaftar.")
    key = f"SRC{len(existing) + 1 + len(state.get('src_del', [])):03d}"
    now_iso = _iso(time.time())
    source = {
        "id": 100 + len(state.get("src_add", [])) + 1,
        "source_key": key,
        "source_id": key,
        "source_account": account,
        "platform": "instagram",
        "priority_level": max(1, min(3, int(priority_level))),
        "monitoring_window_days": 60,
        "status": "active",
        "notes": "Ditambahkan via dashboard (instagram)",
        "is_active": True,
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    state["src_add"].append(source)
    return {"success": True, "source": source}


def delete_demo_source(state: dict[str, Any], source_key: str) -> dict[str, Any]:
    if not any(src["source_key"] == source_key for src in effective_sources(state)):
        raise HTTPException(404, "Akun sumber tidak ditemukan.")
    if source_key not in state["src_del"]:
        state["src_del"].append(source_key)
    state["src_add"] = [src for src in state["src_add"] if src.get("source_key") != source_key]
    return {"success": True, "source_key": source_key}


def monitoring_settings_payload(state: dict[str, Any]) -> dict[str, Any]:
    cfg = state.get("cfg")
    return deepcopy(cfg) if isinstance(cfg, dict) else deepcopy(_base_settings())


def update_monitoring_settings(state: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    updated = {
        "monitoring_enabled": bool(payload.get("monitoring_enabled", False)),
        "monitoring_interval_minutes": max(5, min(10080, int(payload.get("monitoring_interval_minutes", 120)))),
        "max_posts_per_source": max(1, min(100, int(payload.get("max_posts_per_source", 10)))),
        "comments_per_post": max(1, min(1000, int(payload.get("comments_per_post", 100)))),
        "updated_at": _iso(time.time()),
    }
    state["cfg"] = updated
    return {"success": True, "settings": updated}


# ---------------------------------------------------------------------------
# AI Analysis Simulation Endpoints
# ---------------------------------------------------------------------------

def ai_status_payload(state: dict[str, Any]) -> dict[str, Any]:
    enabled = bool(state.get("ai_on", True))
    return {
        "ai_enabled": enabled,
        "available": True,
        "model_connected": True,
        "provider": "Ollama",
        "model_id": "Sambat-AI (Sahabat-AI v1 Q4_K_M)",
        "model_version": "sambat-ai-v3",
        "message": (
            "AI aktif — komentar baru siap dianalisis oleh Sambat-AI."
            if enabled
            else "AI tidak aktif — data tetap dikumpulkan tanpa analisis."
        ),
        "updated_at": _iso(time.time()),
    }


def set_ai_enabled(state: dict[str, Any], enabled: bool) -> dict[str, Any]:
    state["ai_on"] = bool(enabled)
    return ai_status_payload(state)


def start_ai_analysis(state: dict[str, Any], *, limit: int = 10, scope: str = "recent", include_baseline: bool = False) -> dict[str, Any]:
    if not state.get("ai_on", True):
        raise HTTPException(409, "Aktifkan sakelar Analisis AI terlebih dahulu.")
    air = state.get("air")
    if isinstance(air, dict) and air.get("done") is not True:
        raise HTTPException(409, "Proses analisis AI masih berjalan.")
    total_available = _available_synthetic_count(state)
    already_analyzed = min(total_available, int(state.get("an") or 0))
    waiting = max(0, total_available - already_analyzed)
    if waiting <= 0:
        raise HTTPException(409, "Tidak ada komentar baru yang menunggu analisis.")
    requested = waiting if (limit <= 0 or limit >= waiting) else int(limit)
    now = time.time()
    duration = round(min(12.5, max(5.5, 3.8 + requested * 0.16)), 2)
    run_id = f"analysis-live-{int(now) % 100000:05d}"
    state["air"] = {
        "id": run_id,
        "t": round(now, 2),
        "fr": already_analyzed,
        "n": requested,
        "d": duration,
        "sc": scope,
        "done": False,
    }
    return analysis_progress_payload(state)


def analysis_progress_payload(state: dict[str, Any]) -> dict[str, Any]:
    total_available = _available_synthetic_count(state)
    eff_an, run_fr, run_req, run_proc, cur_sig, is_running = _current_ai_counts(state)
    waiting_new = max(0, total_available - eff_an)
    base_analyzed = 2944
    base_total_comments = 2960 + max(0, total_available - INITIAL_PENDING_COUNT)

    air = state.get("air")
    if isinstance(air, dict):
        if is_running:
            pct = max(4, min(98, int((run_proc / max(1, run_req)) * 100)))
            return {
                "run_id": air["id"],
                "status": "RUNNING",
                "requested_count": run_req,
                "processed_count": run_proc,
                "succeeded_count": run_proc,
                "failed_count": 0,
                "fallback_count": 0,
                "current_signal_id": cur_sig,
                "error_message": None,
                "progress_percent": pct,
                "eligible_count": waiting_new,
                "not_requested_count": max(0, total_available - (run_fr + run_req)),
                "pending_count": max(0, run_req - run_proc),
                "eligible_new_count": waiting_new,
                "eligible_archive_count": 0,
                "analyzed_count": base_analyzed + eff_an,
                "total_comments": base_total_comments,
                "empty_comments": 0,
                "started_at": _iso(float(air["t"])),
                "finished_at": None,
            }
        req = int(air["n"])
        return {
            "run_id": air["id"],
            "status": air.get("st") or "COMPLETED",
            "requested_count": req,
            "processed_count": req,
            "succeeded_count": req,
            "failed_count": 0,
            "fallback_count": 0,
            "current_signal_id": None,
            "error_message": None,
            "progress_percent": 100,
            "eligible_count": waiting_new,
            "not_requested_count": waiting_new,
            "pending_count": 0,
            "eligible_new_count": waiting_new,
            "eligible_archive_count": 0,
            "analyzed_count": base_analyzed + eff_an,
            "total_comments": base_total_comments,
            "empty_comments": 0,
            "started_at": _iso(float(air["t"])),
            "finished_at": _iso(float(air.get("et") or (float(air["t"]) + float(air["d"])))),
        }

    return {
        "run_id": "analysis-a3b5df9797944719b52b9b8d4a53c180",
        "status": "COMPLETED",
        "requested_count": 10,
        "processed_count": 10,
        "succeeded_count": 10,
        "failed_count": 0,
        "fallback_count": 0,
        "current_signal_id": None,
        "error_message": None,
        "progress_percent": 100,
        "eligible_count": waiting_new,
        "not_requested_count": waiting_new,
        "pending_count": 0,
        "eligible_new_count": waiting_new,
        "eligible_archive_count": 0,
        "analyzed_count": base_analyzed + eff_an,
        "total_comments": base_total_comments,
        "empty_comments": 0,
        "started_at": "2026-07-18T06:32:26.526382+00:00",
        "finished_at": "2026-07-18T06:40:29.111297+00:00",
    }


def analysis_audit_payload(
    state: dict[str, Any],
    *,
    page: int = 1,
    per_page: int = 10,
    status: str = "",
    verdict: str = "",
    search: str = "",
) -> dict[str, Any]:
    entries = _collected_entries(state)
    timestamps = _batch_timestamps(state)
    eff_an, run_fr, run_req, _, cur_sig, ai_running = _current_ai_counts(state)
    feedback_map = state.get("fb", {})
    air = state.get("air")
    analyzed_at_iso = _iso(float(air.get("et") or time.time())) if isinstance(air, dict) else _iso(time.time())

    synthetic_items: list[dict[str, Any]] = []
    for entry in reversed(entries):
        idx = entry["global_index"]
        batch_num = entry["batch_index"]
        b_time = timestamps.get(batch_num)
        comment_iso = (b_time - timedelta(minutes=3 + (idx % 27))).isoformat() if b_time else entry["default_comment_at"]
        created_iso = b_time.isoformat() if b_time else entry["default_scraped_at"]
        pred_id = entry["prediction_id"]
        fb = feedback_map.get(str(pred_id))

        if idx < eff_an:
            prediction = {
                "id": pred_id,
                "signal_id": entry["signal_id"],
                "model_provider": "Ollama",
                "model_id": "Sambat-AI (Sahabat-AI v1 Q4_K_M)",
                "model_version": "sambat-ai-v3",
                "prompt_version": "complaint-extraction-v3",
                "is_complaint": entry["is_complaint"],
                "category": entry["category"],
                "urgency": entry["urgency"],
                "summary": entry["summary"],
                "evidence_spans": entry["evidence_spans"],
                "location_mentions": entry["location_mentions"],
                "schema_valid": True,
                "fallback_used": False,
                "fallback_reason": None,
                "needs_human_review": False,
                "latency_ms": entry["latency_ms"],
                "created_at": analyzed_at_iso,
            }
            item = {
                "signal_id": entry["signal_id"],
                "raw_text": entry["raw_text"],
                "source_account": entry["source_account"],
                "post_url": entry["post_url"],
                "comment_created_at": comment_iso,
                "created_at": created_iso,
                "is_baseline": False,
                "analysis_status": "COMPLETED",
                "quality_state": "SAHABAT_VALID",
                "category_label": entry["category_label"],
                "prediction_id": pred_id,
                "prediction": prediction,
                "grounding": entry["grounding"],
                "attempt_count": 1,
                "attempts": [{
                    "id": pred_id,
                    "provider": "sahabat_ai",
                    "model_id": prediction["model_id"],
                    "prompt_version": "complaint-extraction-v3",
                    "schema_valid": True,
                    "fallback_used": False,
                    "error_type": None,
                    "latency_ms": entry["latency_ms"],
                    "created_at": analyzed_at_iso,
                }],
                "latest_error": None,
                "human_feedback": fb,
                "feedback_reviewed_at": analyzed_at_iso if fb else None,
            }
        else:
            if ai_running and run_fr <= idx < run_fr + run_req:
                a_status = "RUNNING" if entry["signal_id"] == cur_sig else "PENDING"
            else:
                a_status = "NOT_REQUESTED"
            item = {
                "signal_id": entry["signal_id"],
                "raw_text": entry["raw_text"],
                "source_account": entry["source_account"],
                "post_url": entry["post_url"],
                "comment_created_at": comment_iso,
                "created_at": created_iso,
                "is_baseline": False,
                "analysis_status": a_status,
                "quality_state": "BELUM_DIANALISIS",
                "category_label": None,
                "prediction_id": None,
                "prediction": None,
                "grounding": None,
                "attempt_count": 0,
                "attempts": [],
                "latest_error": None,
                "human_feedback": None,
                "feedback_reviewed_at": None,
            }
        synthetic_items.append(item)

    synthetic_items.sort(
        key=lambda item: (
            2 if item["analysis_status"] in {"RUNNING", "PENDING"} else 1 if item["prediction"] is not None else 0,
            int(item["signal_id"]),
        ),
        reverse=True,
    )

    base_items = deepcopy(_base_audit_items())
    for item in base_items:
        pid = item.get("prediction_id")
        if pid is not None and str(pid) in feedback_map:
            item["human_feedback"] = feedback_map[str(pid)]

    all_items = [*synthetic_items, *base_items]

    # Global counts reflecting full corpus (2944 base analyzed + synthetic entries)
    extra_batches_count = max(0, len(entries) - INITIAL_PENDING_COUNT)
    waiting_new = sum(1 for item in synthetic_items if item["prediction"] is None and item["analysis_status"] == "NOT_REQUESTED")
    in_progress = sum(1 for item in synthetic_items if item["prediction"] is None and item["analysis_status"] in {"PENDING", "RUNNING"})
    syn_analyzed = sum(1 for item in synthetic_items if item["prediction"] is not None)
    counts = {
        "total_comments": 2960 + extra_batches_count,
        "analyzed": 2944 + syn_analyzed,
        "primary_valid": 420 + syn_analyzed,
        "primary_outdated": 0,
        "legacy_unverified": 203,
        "fallback_review": 164,
        "waiting_new": waiting_new,
        "waiting_archive": 0,
        "failed": 0,
        "in_progress": in_progress,
        "grounded_strong": 412 + syn_analyzed,
        "grounded_review": 172,
        "grounded_weak": 0,
        "average_latency_ms": 2150,
        "empty_comments": 0,
    }

    norm_status = status.strip().upper()
    norm_verdict = verdict.strip().casefold()
    needle = search.strip().casefold()

    def keep(item: dict[str, Any]) -> bool:
        if norm_status:
            st = str(item["analysis_status"]).upper()
            if norm_status == "PENDING":
                if st not in {"PENDING", "RUNNING", "QUEUED"}:
                    return False
            elif st != norm_status:
                return False
        if needle and needle not in f"{item['raw_text']} {item['source_account'] or ''}".casefold():
            return False
        pred = item["prediction"]
        if norm_verdict == "complaint" and not (pred and pred["is_complaint"] is True):
            return False
        if norm_verdict == "not_complaint" and not (pred and pred["is_complaint"] is False):
            return False
        if norm_verdict == "review" and not (
            item["quality_state"] in {"HASIL_LAMA", "FALLBACK_PERLU_DIPERIKSA", "PERLU_DIPERIKSA", "AI_OUTDATED"}
            or (item.get("grounding") or {}).get("label") in {"review", "weak"}
        ):
            return False
        if norm_verdict in {"accurate", "questionable"} and item.get("human_feedback") != norm_verdict:
            return False
        return True

    filtered = [item for item in all_items if keep(item)]
    total = len(filtered)
    pages = max(1, math.ceil(total / per_page))
    safe_page = min(max(1, page), pages)
    start = (safe_page - 1) * per_page
    return {
        "items": filtered[start:start + per_page],
        "total": total,
        "page": safe_page,
        "per_page": per_page,
        "pages": pages,
        "counts": counts,
    }


def save_demo_feedback(state: dict[str, Any], prediction_id: int, verdict: str) -> dict[str, Any]:
    if verdict not in {"accurate", "questionable"}:
        raise HTTPException(422, "Pilihan penilaian tidak valid.")
    state["fb"][str(prediction_id)] = verdict
    return {
        "prediction_id": prediction_id,
        "verdict": verdict,
        "reviewed_at": _iso(time.time()),
    }


# ---------------------------------------------------------------------------
# Dynamic Dashboard Merging & Filtering
# ---------------------------------------------------------------------------

def _quality_bucket(item: dict[str, Any]) -> str:
    q = str((item.get("analysis") or {}).get("quality_state") or "").upper()
    if q == "SAHABAT_VALID":
        return "current"
    if q == "AI_OUTDATED":
        return "outdated"
    if q == "HASIL_LAMA":
        return "legacy"
    if q == "FALLBACK_PERLU_DIPERIKSA":
        return "fallback"
    return "legacy"


def build_dynamic_dashboard(
    state: dict[str, Any],
    *,
    page: int = 1,
    per_page: int = 20,
    category: str | None = None,
    urgency: str | None = None,
    search: str | None = None,
    quality: str = "all",
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    base_first, base_items, _ = _base_dashboard_bundle()
    eff_an, _, _, _, _, _ = _current_ai_counts(state)
    entries = _collected_entries(state)
    timestamps = _batch_timestamps(state)

    analyzed_synthetic_complaints: list[dict[str, Any]] = []
    for entry in reversed(entries[:eff_an]):
        if not entry["is_complaint"] or entry["dashboard_item"] is None:
            continue
        item = deepcopy(entry["dashboard_item"])
        b_time = timestamps.get(entry["batch_index"])
        if b_time is not None:
            item["comment_created_at"] = (b_time - timedelta(minutes=3 + (entry["global_index"] % 27))).isoformat()
            item["analysis"]["created_at"] = b_time.isoformat()
        analyzed_synthetic_complaints.append(item)

    # Fast path when no synthetic items analyzed AND no active filter (preserves exact snapshot baseline metrics)
    has_filter = any([
        category,
        urgency,
        (search or "").strip(),
        quality and quality != "all",
        start_date,
        end_date,
    ])
    all_items = [*analyzed_synthetic_complaints, *deepcopy(base_items)]

    def matches_filter(item: dict[str, Any]) -> bool:
        if category and item.get("category") != category:
            return False
        if urgency and str(item.get("urgency") or "").lower() != urgency.lower():
            return False
        if quality and quality != "all" and _quality_bucket(item) != quality:
            return False
        if search and search.strip():
            needle = search.strip().casefold()
            loc = item.get("location") or {}
            haystack = " ".join(str(v or "") for v in (
                item.get("raw_text"),
                item.get("summary"),
                item.get("category_label"),
                item.get("source_account"),
                loc.get("display_name"),
                loc.get("raw_text"),
                loc.get("administrative_boundary"),
            )).casefold()
            if needle not in haystack:
                return False
        if start_date or end_date:
            ts_str = str(item.get("comment_created_at") or item.get("timestamp") or "")[:10]
            if start_date and ts_str and ts_str < start_date:
                return False
            if end_date and ts_str and ts_str > end_date:
                return False
        return True

    filtered_items = [item for item in all_items if matches_filter(item)] if has_filter else all_items

    result = deepcopy(base_first)
    result["filters"] = {
        "start_date": start_date or None,
        "end_date": end_date or None,
        "category": category or None,
        "urgency": urgency or None,
        "search": (search or "").strip() or None,
        "quality": quality or "all",
    }

    if not has_filter:
        # Increment baseline dashboard aggregates cleanly by analyzed_synthetic_complaints
        extra_total = len(analyzed_synthetic_complaints)
        extra_critical = sum(1 for i in analyzed_synthetic_complaints if i["urgency"] == "critical")
        extra_high = sum(1 for i in analyzed_synthetic_complaints if i["urgency"] == "high")
        extra_medium = sum(1 for i in analyzed_synthetic_complaints if i["urgency"] == "medium")
        extra_low = sum(1 for i in analyzed_synthetic_complaints if i["urgency"] == "low")
        m = result["metrics"]
        m["total_problems"] = int(m["total_problems"]) + extra_total
        m["critical"] = int(m["critical"]) + extra_critical
        m["high"] = int(m["high"]) + extra_high
        m["urgent"] = m["critical"] + m["high"]
        m["medium"] = int(m["medium"]) + extra_medium
        m["low"] = int(m["low"]) + extra_low
        m["analyzed_comments"] = int(m["analyzed_comments"]) + eff_an
        m["trusted_ai_problems"] = int(m["trusted_ai_problems"]) + extra_total
        m["strongly_grounded_ai_problems"] = int(m["strongly_grounded_ai_problems"]) + extra_total
        m["current_ai_problems"] = int(m["current_ai_problems"]) + extra_total
        m["located"] = int(m["located"]) + extra_total
        # Prepend urgent synthetic items and map points first so unique_locations reflects exact map points
        new_urgent = [i for i in analyzed_synthetic_complaints if i["urgency"] in {"critical", "high"}]
        result["urgent_items"] = [*new_urgent[:12], *result["urgent_items"]][:12]
        result["map_points"] = [*analyzed_synthetic_complaints, *result["map_points"]]
        all_map_loc_names = {
            (i.get("location") or {}).get("normalized_text")
            or (i.get("location") or {}).get("raw_text")
            or (i.get("location") or {}).get("display_name")
            for i in result["map_points"]
            if isinstance(i.get("location"), dict) and i["location"].get("latitude") is not None
        }
        m["unique_locations"] = max(int(m["unique_locations"]), len(all_map_loc_names))
        m["unique_posts"] = int(m["unique_posts"]) + len({i.get("post_url") for i in analyzed_synthetic_complaints})
        m["location_coverage_percent"] = round(m["located"] / max(1, m["total_problems"]) * 100, 1)

        result["available_quality_counts"]["current"] = int(result["available_quality_counts"]["current"]) + extra_total
        result["location_funnel"]["resolved_records"] = int(result["location_funnel"]["resolved_records"]) + extra_total
        result["location_funnel"]["unique_locations"] = m["unique_locations"]

        # Update category distribution
        cat_add = Counter(i["category"] for i in analyzed_synthetic_complaints)
        for row in result["category_distribution"]:
            delta = cat_add.get(row["key"], 0)
            if delta:
                row["count"] = int(row["count"]) + delta
                row["all_count"] = int(row["all_count"]) + delta
                row["current_ai_count"] = int(row["current_ai_count"]) + delta
        result["category_distribution"].sort(key=lambda r: r["count"], reverse=True)

        # Update urgency distribution
        urg_add = {"critical": extra_critical, "high": extra_high, "medium": extra_medium, "low": extra_low}
        for row in result["urgency_distribution"]:
            row["count"] = int(row["count"]) + urg_add.get(row["key"], 0)

        # Update regions
        region_counts = Counter({r["name"]: int(r["count"]) for r in result["regions"]})
        for i in analyzed_synthetic_complaints:
            loc_name = (i.get("location") or {}).get("raw_text")
            if loc_name:
                region_counts[loc_name] += 1
        result["regions"] = [{"name": name, "count": cnt} for name, cnt in region_counts.most_common(10)]

        # Update timeline & activity charts if demo runs occurred
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if analyzed_synthetic_complaints:
            result["timeline"].append({
                "date": today_str,
                "total": extra_total,
                "critical": extra_critical,
                "high": extra_high,
                "medium": extra_medium,
                "low": extra_low,
                "analyzed": eff_an,
            })
            result["analysis_activity"].append({"date": today_str, "count": eff_an})
            result["dataset_range"]["end_date"] = today_str
        if state.get("ah"):
            demo_runs_count = len(state["ah"])
            demo_posts = sum(int(r[5]) for r in state["ah"])
            demo_cmts = sum(int(r[6]) for r in state["ah"])
            demo_calls = sum(int(r[7]) for r in state["ah"])
            result["acquisition_activity"].append({
                "date": today_str,
                "runs": demo_runs_count,
                "posts": demo_posts,
                "comments": demo_cmts,
                "api_calls": demo_calls,
            })
    else:
        # Recompute metrics, map, and charts accurately from filtered_items
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if analyzed_synthetic_complaints:
            result["dataset_range"]["end_date"] = today_str
        crit = sum(1 for i in filtered_items if i.get("urgency") == "critical")
        high = sum(1 for i in filtered_items if i.get("urgency") == "high")
        med = sum(1 for i in filtered_items if i.get("urgency") == "medium")
        low = sum(1 for i in filtered_items if i.get("urgency") == "low")
        located_items = [
            i for i in filtered_items
            if isinstance(i.get("location"), dict) and i["location"].get("latitude") is not None
        ]
        cur_ai = sum(1 for i in filtered_items if _quality_bucket(i) == "current")
        leg = sum(1 for i in filtered_items if _quality_bucket(i) == "legacy")
        fb = sum(1 for i in filtered_items if _quality_bucket(i) == "fallback")
        uniq_loc = len({(i["location"].get("normalized_text") or i["location"].get("raw_text") or i["location"].get("display_name")) for i in located_items})
        result["metrics"] = {
            "total_problems": len(filtered_items),
            "urgent": crit + high,
            "critical": crit,
            "high": high,
            "medium": med,
            "low": low,
            "analyzed_comments": int(result["metrics"]["analyzed_comments"]) + eff_an,
            "trusted_ai_problems": cur_ai,
            "strongly_grounded_ai_problems": cur_ai,
            "current_ai_problems": cur_ai,
            "outdated_ai_problems": 0,
            "legacy_unverified_problems": leg,
            "fallback_review_problems": fb,
            "located": len(located_items),
            "unlocated": len(filtered_items) - len(located_items),
            "unique_locations": uniq_loc,
            "unique_posts": len({i.get("post_url") for i in filtered_items if i.get("post_url")}),
            "location_coverage_percent": round(len(located_items) / max(1, len(filtered_items)) * 100, 1),
        }
        # Keep category strip comparing all categories under the same non-category filters
        if category:
            def matches_without_category(item: dict[str, Any]) -> bool:
                if urgency and str(item.get("urgency") or "").lower() != urgency.lower():
                    return False
                if quality and quality != "all" and _quality_bucket(item) != quality:
                    return False
                if search and search.strip():
                    needle = search.strip().casefold()
                    loc = item.get("location") or {}
                    haystack = " ".join(str(v or "") for v in (
                        item.get("raw_text"), item.get("summary"), item.get("category_label"),
                        item.get("source_account"), loc.get("display_name"), loc.get("raw_text"),
                        loc.get("administrative_boundary"),
                    )).casefold()
                    if needle not in haystack:
                        return False
                if start_date or end_date:
                    ts_str = str(item.get("comment_created_at") or item.get("timestamp") or "")[:10]
                    if start_date and ts_str and ts_str < start_date:
                        return False
                    if end_date and ts_str and ts_str > end_date:
                        return False
                return True
            cat_source = [item for item in all_items if matches_without_category(item)]
        else:
            cat_source = filtered_items
        cat_counts = Counter(i.get("category") for i in cat_source)
        result["category_distribution"] = [
            {
                "key": key,
                "label": label,
                "count": cat_counts.get(key, 0),
                "current_ai_count": sum(1 for i in cat_source if i.get("category") == key and _quality_bucket(i) == "current"),
                "outdated_ai_count": 0,
                "legacy_count": sum(1 for i in cat_source if i.get("category") == key and _quality_bucket(i) == "legacy"),
                "fallback_count": sum(1 for i in cat_source if i.get("category") == key and _quality_bucket(i) == "fallback"),
                "all_count": cat_counts.get(key, 0),
            }
            for key, label in CATEGORIES.items()
        ]
        result["category_distribution"].sort(key=lambda r: r["count"], reverse=True)
        result["urgency_distribution"] = [
            {"key": "critical", "label": URGENCY_LABELS["critical"], "count": crit},
            {"key": "high", "label": URGENCY_LABELS["high"], "count": high},
            {"key": "medium", "label": URGENCY_LABELS["medium"], "count": med},
            {"key": "low", "label": URGENCY_LABELS["low"], "count": low},
        ]
        reg_counts = Counter(
            (i["location"].get("raw_text") or i["location"].get("display_name"))
            for i in located_items
            if (i["location"].get("raw_text") or i["location"].get("display_name"))
        )
        result["regions"] = [{"name": n, "count": c} for n, c in reg_counts.most_common(10)]
        result["urgent_items"] = [i for i in filtered_items if i.get("urgency") in {"critical", "high"}][:12]
        result["map_points"] = located_items

        # Build filtered daily timeline so Tren Indikasi Harian updates cleanly with any filter
        by_day: dict[str, dict[str, int]] = {}
        for item in filtered_items:
            day = str(item.get("comment_created_at") or item.get("timestamp") or "")[:10]
            if not day:
                continue
            bucket = by_day.setdefault(day, {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0, "analyzed": 0})
            bucket["total"] += 1
            bucket["analyzed"] += 1
            u = str(item.get("urgency") or "medium").lower()
            if u in bucket:
                bucket[u] += 1
        result["timeline"] = [{"date": day, **by_day[day]} for day in sorted(by_day)]

    safe_per_page = max(1, min(100, int(per_page)))
    total_rows = len(filtered_items)
    total_pages = max(1, math.ceil(total_rows / safe_per_page))
    safe_page = min(max(1, int(page)), total_pages)
    start = (safe_page - 1) * safe_per_page
    result["table"] = {
        "items": filtered_items[start:start + safe_per_page],
        "page": safe_page,
        "per_page": safe_per_page,
        "total": total_rows,
        "pages": total_pages,
    }
    return result


# ---------------------------------------------------------------------------
# Idempotent Penugasan Seeding in Existing Supabase Tables (5+ Active, 5 Done)
# ---------------------------------------------------------------------------

def _seed_specs() -> list[dict[str, Any]]:
    """12 realistic Surabaya assignments: 5 Active, 2 Review (Clarification), 5 Completed."""
    return [
        # --- 5 ACTIVE (OPEN_STATES: ASSIGNED / IN_PROGRESS) ---
        {
            "key": "task-active-01",
            "kind": "FIELD_CHECK",
            "officer_slot": 0,
            "summary": "Jalan berlubang dalam di Jl. Banyu Urip arah Pasar Simo",
            "category": "Jalan dan transportasi",
            "category_key": "Road and Transportation",
            "source_account": "@ericahyadi_",
            "source_text": "Pak Eri, tulung dicekno Jl. Banyu Urip arah Pasar Simo, dalan e jeglongan jero tenan, wis telung dino akeh wong numpak motor kejungkel pas udan deres.",
            "location_hint": "Jl. Banyu Urip arah Pasar Simo, Kec. Sawahan",
            "lat": -7.2683,
            "lng": 112.7121,
            "instructions": "Lakukan pengecekan titik lubang aspal dalam dan ukur luas area kerusakan untuk penjadwalan tambal sulam DSDABM.",
            "due_days": 2,
            "created_hours_ago": 18,
            "events": [
                {
                    "hours_ago": 6,
                    "action": "PROGRESS",
                    "status": "IN_PROGRESS",
                    "phase": "CHECK",
                    "note": "Tim sudah tiba di Jl. Banyu Urip dekat tikungan Pasar Simo, mendata 4 titik lubang aspal sedalam ±14 cm dan memasang kerucut pengaman sementara.",
                },
            ],
        },
        {
            "key": "task-active-02",
            "kind": "FIELD_CHECK",
            "officer_slot": 2,
            "summary": "Saluran drainase mampet memicu genangan di Jl. Raya Menganti Babatan",
            "category": "Drainase dan banjir",
            "category_key": "Drainage and Flooding",
            "source_account": "@cakj1",
            "source_text": "Cak, got nang Jl. Raya Menganti Babatan ngarepe SPBU Babatan mampet total wis patang dino, udan sak jam ae banyune wis mbludak sak dhengkul mlebu teras omah warga.",
            "location_hint": "Jl. Raya Menganti Babatan ngarepe SPBU, Kec. Wiyung",
            "lat": -7.3134,
            "lng": 112.6778,
            "instructions": "Periksa sumbatan saluran drainase serta ketinggian endapan lumpur pemicu genangan saat hujan deras.",
            "due_days": 1,
            "created_hours_ago": 26,
            "events": [
                {
                    "hours_ago": 9,
                    "action": "PROGRESS",
                    "status": "IN_PROGRESS",
                    "phase": "CHECK",
                    "note": "Pemeriksaan box culvert depan SPBU Babatan sedang berlangsung; ditemukan sedimen padat dan tumpukan plastik pada inlet saluran sisi selatan.",
                },
            ],
        },
        {
            "key": "task-active-03",
            "kind": "FIELD_CHECK",
            "officer_slot": 1,
            "summary": "Lampu PJU padam total sepanjang Jl. Ahmad Yani depan Royal Plaza",
            "category": "Air dan utilitas",
            "category_key": "Water and Utilities",
            "source_account": "@dishubsurabaya",
            "source_text": "Min, lampu PJU sepanjang Jl. Ahmad Yani ngarepe Royal Plaza mati total wis patang dino, peteng ndedet banget pas bengi, rawan jambret karo kecelakaan rek.",
            "location_hint": "Jl. Ahmad Yani ngarepe Royal Plaza, Kec. Wonokromo",
            "lat": -7.3095,
            "lng": 112.7347,
            "instructions": "Verifikasi kondisi panel dan 5 tiang lampu PJU padam sepanjang jalur frontage arah Wonokromo sebelum jam malam.",
            "due_days": 3,
            "created_hours_ago": 5,
            "events": [],  # ASSIGNED
        },
        {
            "key": "task-active-04",
            "kind": "FIELD_CHECK",
            "officer_slot": 0,
            "action_officer_slot": 1,
            "summary": "Parkir liar badan jalan memicu kemacetan di Jl. Kedungdoro arah Pasar Kembang",
            "category": "Ketertiban dan keamanan",
            "category_key": "Public Order and Safety",
            "source_account": "@dishubsurabaya",
            "source_text": "Lapor Pak, parkir liar mobil nang pinggir Jl. Kedungdoro arah Pasar Kembang njupuk separo dalan, saben sore macet cet ora iso lewat, tulung ditertibno Dishub.",
            "location_hint": "Jl. Kedungdoro arah Pasar Kembang, Kec. Tegalsari",
            "lat": -7.2654,
            "lng": 112.7340,
            "instructions": "Cek laporan parkir liar badan jalan yang memicu kemacetan sore di depan deretan rumah makan.",
            "action_instructions": "Laksanakan penertiban parkir liar bersama tim Dishub dan pasang rambu larangan parkir portabel.",
            "due_days": 2,
            "created_hours_ago": 60,
            "events": [
                {
                    "hours_ago": 48,
                    "action": "REPORT_RESULT",
                    "status": "REPORTED",
                    "phase": "CHECK",
                    "result": "CONFIRMED",
                    "note": "Terkonfirmasi 11 kendaraan roda empat parkir berlapis di bahu kanan Jl. Kedungdoro pada pukul 17.30 WIB sehingga lajur menyempit.",
                },
                {
                    "hours_ago": 40,
                    "action": "APPROVE",
                    "status": "AWAITING_DISPATCH",
                    "phase": "CHECK",
                    "by_admin": True,
                    "note": "Hasil pengecekan disetujui. Lanjutkan penugasan penertiban lapangan.",
                },
                {
                    "hours_ago": 32,
                    "action": "DISPATCH",
                    "status": "ASSIGNED",
                    "phase": "ACTION",
                    "by_admin": True,
                    "dispatch": True,
                    "note": "Tindakan penertiban ditugaskan kepada tim lapangan sore bersama Dishub.",
                },
                {
                    "hours_ago": 4,
                    "action": "PROGRESS",
                    "status": "IN_PROGRESS",
                    "phase": "ACTION",
                    "by_action_officer": True,
                    "note": "Tim gabungan sudah di lokasi Jl. Kedungdoro, melakukan sosialisasi kepada juru parkir dan penataan pembatas lajur.",
                },
            ],
        },
        {
            "key": "task-active-05",
            "kind": "FIELD_CHECK",
            "officer_slot": 0,
            "summary": "Tumpukan sampah liar belum terangkut di Jl. Kembang Jepun dekat Kya-Kya",
            "category": "Sampah dan kebersihan lingkungan",
            "category_key": "Waste and Environmental Cleanliness",
            "source_account": "@aslisuroboyo",
            "source_text": "Wadul sitik min, nang Jl. Kembang Jepun cedak Kya-Kya sampah e numpuk ora diangkut wis telung dino, ambune badek poll sampek mlebu warung lan ganggu wong liwat.",
            "location_hint": "Jl. Kembang Jepun cedak Kya-Kya, Kec. Pabean Cantikan",
            "lat": -7.2377,
            "lng": 112.7424,
            "instructions": "Cek volume tumpukan sampah liar di sudut gang komersial dan koordinasikan jadwal armada pengangkut DLH.",
            "due_days": 1,
            "created_hours_ago": 30,
            "events": [
                {
                    "hours_ago": 14,
                    "action": "PROGRESS",
                    "status": "IN_PROGRESS",
                    "phase": "CHECK",
                    "note": "Lokasi tumpukan sampah sudah dipetakan dengan estimasi volume ±2,5 kubik.",
                },
                {
                    "hours_ago": 7,
                    "action": "BLOCK",
                    "status": "IN_PROGRESS",
                    "phase": "CHECK",
                    "blocker": "Akses truk pengangkut DLH terhalang bongkar muat toko pagi; dijadwalkan masuk pukul 14.30 WIB dengan pendampingan kelurahan.",
                    "note": "Akses truk pengangkut DLH terhalang bongkar muat toko pagi; dijadwalkan masuk pukul 14.30 WIB dengan pendampingan kelurahan.",
                },
            ],
        },
        # --- 2 REVIEW (CLARIFICATION -> REPORTED so admin can approve live without photo dependency) ---
        {
            "key": "task-review-01",
            "kind": "CLARIFICATION",
            "officer_slot": 1,
            "summary": "Saluran air penuh sedimen lumpur di Jl. Rungkut Madya dekat UPN",
            "category": "Drainase dan banjir",
            "category_key": "Drainage and Flooding",
            "source_account": "@satgasviralsby",
            "source_text": "Nyuwun tulung Pak, saluran air pinggir Jl. Rungkut Madya cedak kampus UPN kebak endapan lumpur, saben udan deres banyune ngembeng suwe ora iso surut.",
            "location_hint": "Jl. Rungkut Madya cedak kampus UPN, Kec. Rungkut",
            "lat": -7.3324,
            "lng": 112.7885,
            "instructions": "Klarifikasi kondisi saluran air mampet dan jadwal pengerukan terakhir bersama pihak Kelurahan Rungkut Kidul.",
            "due_days": 1,
            "created_hours_ago": 36,
            "events": [
                {
                    "hours_ago": 20,
                    "action": "PROGRESS",
                    "status": "IN_PROGRESS",
                    "phase": "CHECK",
                    "note": "Berkoordinasi dengan Kasi Trantib Kelurahan Rungkut Kidul dan RW 04 setempat.",
                },
                {
                    "hours_ago": 5,
                    "action": "REPORT_RESULT",
                    "status": "REPORTED",
                    "phase": "CHECK",
                    "result": "CONFIRMED",
                    "note": "Terkonfirmasi saluran sekunder depan ruko Rungkut Madya belum dikeruk sejak 5 bulan lalu; warga dan kelurahan siap mendukung normalisasi.",
                },
            ],
        },
        {
            "key": "task-review-02",
            "kind": "CLARIFICATION",
            "officer_slot": 2,
            "summary": "Pohon angsana besar miring rawan tumbang di Jl. Raya Darmo dekat Taman Bungkul",
            "category": "Fasilitas umum",
            "category_key": "Public Facilities",
            "source_account": "@ericahyadi_",
            "source_text": "Pak Eri, wit angsana gede nang pinggir Jl. Raya Darmo cedak Taman Bungkul pang e wis miring keropos meh ambruk, bahaya banget nek pas angin kenceng.",
            "location_hint": "Jl. Raya Darmo cedak Taman Bungkul, Kec. Wonokromo",
            "lat": -7.2913,
            "lng": 112.7398,
            "instructions": "Klarifikasi status pemangkasan pohon angsana miring di jalur hijau bersama tim perantingan DLH.",
            "due_days": 1,
            "created_hours_ago": 40,
            "events": [
                {
                    "hours_ago": 8,
                    "action": "REPORT_RESULT",
                    "status": "REPORTED",
                    "phase": "CHECK",
                    "result": "CONFIRMED",
                    "note": "Terkonfirmasi 2 dahan utama pohon angsana sisi barat Taman Bungkul miring ke badan jalan; tim crane DLH siap dijadwalkan pemangkasan.",
                },
            ],
        },
        # --- 5 COMPLETED (APPROVED with full chronological lifecycle) ---
        {
            "key": "task-done-01",
            "kind": "FIELD_CHECK",
            "officer_slot": 2,
            "action_officer_slot": 2,
            "summary": "Aspal berlubang dan mengelupas di Jl. Diponegoro depan RS RKZ",
            "category": "Jalan dan transportasi",
            "category_key": "Road and Transportation",
            "source_account": "@ericahyadi_",
            "source_text": "Tolong dibantu Pak, aspal nang Jl. Diponegoro ngarepe RS RKZ wis ambles karo ngelupas amba, nek bengi ora ketok rawan banget garai kecelakaan.",
            "location_hint": "Jl. Diponegoro ngarepe RS RKZ, Kec. Wonokromo",
            "lat": -7.2896,
            "lng": 112.7351,
            "instructions": "Verifikasi lubang aspal dan kerusakan permukaan jalan di jalur cepat depan RS RKZ.",
            "action_instructions": "Laksanakan penambalan aspal hotmix dan perataan permukaan jalur cepat.",
            "due_days": -2,
            "created_hours_ago": 144,
            "events": [
                {"hours_ago": 134, "action": "PROGRESS", "status": "IN_PROGRESS", "phase": "CHECK", "note": "Tim lapangan melakukan pengukuran 3 titik lubang aspal di lajur tengah Jl. Diponegoro."},
                {"hours_ago": 124, "action": "REPORT_RESULT", "status": "REPORTED", "phase": "CHECK", "result": "CONFIRMED", "note": "Kerusakan aspal terkonfirmasi sepanjang 4 meter di depan akses IGD RS RKZ."},
                {"hours_ago": 116, "action": "APPROVE", "status": "AWAITING_DISPATCH", "phase": "CHECK", "by_admin": True, "note": "Hasil pengecekan disetujui untuk penambalan prioritas."},
                {"hours_ago": 108, "action": "DISPATCH", "status": "ASSIGNED", "phase": "ACTION", "by_admin": True, "dispatch": True, "note": "Penambalan aspal ditugaskan kepada tim satgas jalan malam hari."},
                {"hours_ago": 92, "action": "REPORT_ACTION", "status": "ACTION_REVIEW", "phase": "ACTION", "by_action_officer": True, "note": "Penambalan hotmix dan pemadatan stamper selesai pukul 01.30 WIB; arus lalu lintas kembali lancar."},
                {"hours_ago": 80, "action": "APPROVE", "status": "APPROVED", "phase": "ACTION", "by_admin": True, "note": "Hasil perbaikan jalan disetujui dan penugasan dinyatakan selesai."},
            ],
        },
        {
            "key": "task-done-02",
            "kind": "FIELD_CHECK",
            "officer_slot": 1,
            "action_officer_slot": 1,
            "summary": "Drainase tersumbat sedimen lumpur di Jl. Kenjeran depan Pasar Kapas Krampung",
            "category": "Drainase dan banjir",
            "category_key": "Drainage and Flooding",
            "source_account": "@cakj1",
            "source_text": "Cak, saluran air pinggir Jl. Kenjeran ngarepe Pasar Kapas Krampung kebak endapan lumpur, saben udan deres banyune ngembeng suwe ora iso surut.",
            "location_hint": "Jl. Kenjeran ngarepe Pasar Kapas Krampung, Kec. Tambaksari",
            "lat": -7.2484,
            "lng": 112.7667,
            "instructions": "Cek sumbatan saluran air dan genangan di sekitar pintu masuk Pasar Kapas Krampung.",
            "action_instructions": "Lakukan pengerukan sedimen saluran dan pembersihan grill penangkap air.",
            "due_days": -1,
            "created_hours_ago": 128,
            "events": [
                {"hours_ago": 118, "action": "PROGRESS", "status": "IN_PROGRESS", "phase": "CHECK", "note": "Tim membuka 6 grill saluran depan Pasar Kapas Krampung untuk pengecekan aliran."},
                {"hours_ago": 106, "action": "REPORT_RESULT", "status": "REPORTED", "phase": "CHECK", "result": "CONFIRMED", "note": "Saluran tersumbat endapan lumpur pasar setebal 35 cm dan sampah kantong plastik."},
                {"hours_ago": 98, "action": "APPROVE", "status": "AWAITING_DISPATCH", "phase": "CHECK", "by_admin": True, "note": "Disetujui untuk pengerukan oleh Satgas Pematusan."},
                {"hours_ago": 90, "action": "DISPATCH", "status": "ASSIGNED", "phase": "ACTION", "by_admin": True, "dispatch": True, "note": "Pengerukan dan pengangkutan sedimen ditugaskan ke tim lapangan Timur."},
                {"hours_ago": 68, "action": "REPORT_ACTION", "status": "ACTION_REVIEW", "phase": "ACTION", "by_action_officer": True, "note": "Sebanyak 18 karung sedimen dan sampah berhasil diangkat; uji alir menunjukkan saluran kembali lancar."},
                {"hours_ago": 56, "action": "APPROVE", "status": "APPROVED", "phase": "ACTION", "by_admin": True, "note": "Normalisasi drainase terverifikasi tuntas. Penugasan ditutup selesai."},
            ],
        },
        {
            "key": "task-done-03",
            "kind": "FIELD_CHECK",
            "officer_slot": 1,
            "action_officer_slot": 1,
            "summary": "Enam tiang lampu PJU padam di median Jl. Dr. Ir. H. Soekarno (MERR)",
            "category": "Air dan utilitas",
            "category_key": "Water and Utilities",
            "source_account": "@dishubsurabaya",
            "source_text": "Halo @dishubsurabaya, lampu PJU sepanjang Jl. Dr. Ir. H. Soekarno MERR arah Gunung Anyar mati total wis limang dino, peteng ndedet banget pas bengi.",
            "location_hint": "Jl. Dr. Ir. H. Soekarno (MERR) arah Gunung Anyar, Kec. Rungkut",
            "lat": -7.3292,
            "lng": 112.7805,
            "instructions": "Verifikasi laporan 6 titik lampu PJU mati total di median jalan MERR.",
            "action_instructions": "Perbaiki panel MCB dan ganti modul lampu LED PJU yang padam.",
            "due_days": -2,
            "created_hours_ago": 115,
            "events": [
                {"hours_ago": 104, "action": "REPORT_RESULT", "status": "REPORTED", "phase": "CHECK", "result": "CONFIRMED", "note": "Ditemukan MCB panel KWH MERR sisi timur trip akibat sambungan kabel lembap, memadamkan 6 tiang PJU."},
                {"hours_ago": 96, "action": "APPROVE", "status": "AWAITING_DISPATCH", "phase": "CHECK", "by_admin": True, "note": "Hasil pengecekan PJU disetujui untuk perbaikan segera."},
                {"hours_ago": 88, "action": "DISPATCH", "status": "ASSIGNED", "phase": "ACTION", "by_admin": True, "dispatch": True, "note": "Tim mobil tangga PJU ditugaskan mengganti konektor dan mengaktifkan kembali 6 titik lampu."},
                {"hours_ago": 60, "action": "REPORT_ACTION", "status": "ACTION_REVIEW", "phase": "ACTION", "by_action_officer": True, "note": "Panel MCB dan 2 driver LED telah diganti; seluruh 6 lampu PJU MERR menyala normal saat uji malam."},
                {"hours_ago": 44, "action": "APPROVE", "status": "APPROVED", "phase": "ACTION", "by_admin": True, "note": "Penerangan jalan kembali normal dan disetujui selesai."},
            ],
        },
        {
            "key": "task-done-04",
            "kind": "FIELD_CHECK",
            "officer_slot": 0,
            "action_officer_slot": 0,
            "summary": "Pembuangan sampah liar di bahu jalan Jl. Perak Timur",
            "category": "Sampah dan kebersihan lingkungan",
            "category_key": "Waste and Environmental Cleanliness",
            "source_account": "@aslisuroboyo",
            "source_text": "Sambat sek rek, akeh wong buwak uwuh sembarangan nang pinggir Jl. Perak Timur cedak Pelabuhan Tanjung Perak saben bengi, tulung diangkut.",
            "location_hint": "Jl. Perak Timur cedak Pelabuhan Tanjung Perak, Kec. Pabean Cantikan",
            "lat": -7.2165,
            "lng": 112.7351,
            "instructions": "Periksa tumpukan sampah liar di bahu jalan dan koordinasikan pembersihan menyeluruh.",
            "action_instructions": "Lakukan pengangkutan sampah tuntas, penyemprotan disinfektan bau, dan pemasangan papan imbauan.",
            "due_days": -3,
            "created_hours_ago": 160,
            "events": [
                {"hours_ago": 150, "action": "REPORT_RESULT", "status": "REPORTED", "phase": "CHECK", "result": "CONFIRMED", "note": "Terkonfirmasi tumpukan sampah rumah tangga dan kemasan kayu di sisi barat Jl. Perak Timur."},
                {"hours_ago": 140, "action": "APPROVE", "status": "AWAITING_DISPATCH", "phase": "CHECK", "by_admin": True, "note": "Disetujui untuk pembersihan armada dump truck."},
                {"hours_ago": 132, "action": "DISPATCH", "status": "ASSIGNED", "phase": "ACTION", "by_admin": True, "dispatch": True, "note": "Pengangkutan sampah dan penataan lokasi ditugaskan ke tim lapangan Utara."},
                {"hours_ago": 100, "action": "REPORT_ACTION", "status": "ACTION_REVIEW", "phase": "ACTION", "by_action_officer": True, "note": "Seluruh tumpukan telah diangkut menggunakan 1 dump truck, area disemprot penghilang bau, dan papan larangan terpasang."},
                {"hours_ago": 86, "action": "APPROVE", "status": "APPROVED", "phase": "ACTION", "by_admin": True, "note": "Kebersihan area terverifikasi. Penugasan selesai."},
            ],
        },
        {
            "key": "task-done-05",
            "kind": "FIELD_CHECK",
            "officer_slot": 0,
            "action_officer_slot": 2,
            "summary": "Keramik trotoar pecah dan kabel menjuntai di Jl. Tunjungan depan Siola",
            "category": "Fasilitas umum",
            "category_key": "Public Facilities",
            "source_account": "@ericahyadi_",
            "source_text": "Lapor Pak, trotoar Jl. Tunjungan ngarepe Siola keramik e akeh sing pecah lan amblas, pejalan kaki terutama lansia sering kesandung pas bar udan.",
            "location_hint": "Jl. Tunjungan ngarepe Siola, Kec. Genteng",
            "lat": -7.2579,
            "lng": 112.7376,
            "instructions": "Verifikasi keramik trotoar pecah dan kabel utilitas menjuntai di koridor wisata Jl. Tunjungan.",
            "action_instructions": "Ganti ubin trotoar yang pecah dan rapikan pengikat kabel bersama operator utilitas.",
            "due_days": -1,
            "created_hours_ago": 96,
            "events": [
                {"hours_ago": 84, "action": "REPORT_RESULT", "status": "REPORTED", "phase": "CHECK", "result": "CONFIRMED", "note": "Terkonfirmasi 9 ubin trotoar retak di depan gedung Siola dan 1 ikatan kabel fiber mengendur."},
                {"hours_ago": 74, "action": "APPROVE", "status": "AWAITING_DISPATCH", "phase": "CHECK", "by_admin": True, "note": "Hasil pengecekan disetujui untuk perbaikan fasilitas pejalan kaki."},
                {"hours_ago": 66, "action": "DISPATCH", "status": "ASSIGNED", "phase": "ACTION", "by_admin": True, "dispatch": True, "note": "Perbaikan trotoar dan penataan kabel ditugaskan ke tim lapangan."},
                {"hours_ago": 34, "action": "REPORT_ACTION", "status": "ACTION_REVIEW", "phase": "ACTION", "by_action_officer": True, "note": "Ubin trotoar telah diganti rata dengan nat semen cepat kering dan kabel utilitas sudah dirapikan kembali ke tiang."},
                {"hours_ago": 22, "action": "APPROVE", "status": "APPROVED", "phase": "ACTION", "by_admin": True, "note": "Trotoar kembali aman untuk pejalan kaki. Penugasan disetujui selesai."},
            ],
        },
    ]


def should_seed_demo_assignments() -> bool:
    return os.getenv("VERCEL") == "1" or os.getenv("SURABAYASAMBAT_DEMO_SEED") == "1"


def ensure_demo_assignments(db: Session, *, force: bool = False) -> bool:
    """Idempotently seed 12 realistic Surabaya assignments (5 active, 2 review, 5 completed) into existing tables."""
    global _SEED_CHECKED
    if not force and (not should_seed_demo_assignments() or _SEED_CHECKED):
        return False

    specs = _seed_specs()
    demo_ids = [_demo_uuid(spec["key"]) for spec in specs]
    try:
        already = db.scalar(select(FindingAssignment.id).where(FindingAssignment.id.in_(demo_ids)).limit(1))
        if already is not None:
            _SEED_CHECKED = True
            return False

        admin = db.scalar(
            select(StaffAccount)
            .where(StaffAccount.role == UserRole.ADMIN, StaffAccount.active.is_(True))
            .order_by(StaffAccount.username)
            .limit(1)
        )
        if admin is None:
            return False

        officers = list(
            db.scalars(
                select(StaffAccount)
                .where(StaffAccount.role == UserRole.FIELD_OFFICER, StaffAccount.active.is_(True))
                .order_by(StaffAccount.username)
            )
        )
        existing_usernames = {acc.username for acc in officers}
        if len(officers) < 3:
            for uname, full_name in DEMO_OFFICERS:
                if len(officers) >= 3:
                    break
                if uname in existing_usernames:
                    continue
                existing_any = db.scalar(select(StaffAccount).where(StaffAccount.username == uname))
                if existing_any is not None:
                    if existing_any.role == UserRole.FIELD_OFFICER and existing_any.active:
                        officers.append(existing_any)
                    continue
                officer = StaffAccount(
                    id=_demo_uuid(f"officer-{uname}"),
                    username=uname,
                    name=full_name,
                    role=UserRole.FIELD_OFFICER,
                    password_hash=_PASSWORDS.hash(token_urlsafe(24)),
                    active=True,
                    must_change_password=False,
                )
                db.add(officer)
                officers.append(officer)
            db.flush()

        if not officers:
            return False

        taken_refs = set(db.scalars(select(FindingAssignment.finding_ref)))
        now = utcnow()
        for idx, spec in enumerate(specs, start=1):
            task_id = _demo_uuid(spec["key"])
            check_officer = officers[spec["officer_slot"] % len(officers)]
            action_officer = officers[spec.get("action_officer_slot", spec["officer_slot"]) % len(officers)]
            created_at = now - timedelta(hours=spec["created_hours_ago"])
            due_at = now + timedelta(days=spec["due_days"])
            source_at = (created_at - timedelta(hours=2)).isoformat()
            post_url = f"https://www.instagram.com/p/DbSeedSby{idx:02d}/"
            synthetic_item = {
                "signal_id": 69000 + idx,
                "source_account": spec["source_account"],
                "post_url": post_url,
                "timestamp": source_at,
                "comment_created_at": source_at,
                "raw_text": spec["source_text"],
                "summary": spec["summary"],
                "category": spec["category_key"],
                "category_label": spec["category"],
                "location": {
                    "status": "RESOLVED",
                    "raw_text": spec["location_hint"],
                    "display_name": f"{spec['location_hint']}, Kota Surabaya",
                    "latitude": spec["lat"],
                    "longitude": spec["lng"],
                    "match_type": "street",
                    "administrative_boundary": "Kota Surabaya",
                },
            }
            ref = snapshot_ref(synthetic_item)
            if ref in taken_refs:
                continue
            ctx_payload = assignment_context(synthetic_item)
            task = FindingAssignment(
                id=task_id,
                finding_ref=ref,
                kind=spec["kind"],
                assignee_id=check_officer.id,
                created_by=admin.id,
                instructions=spec["instructions"],
                location_hint=spec["location_hint"],
                due_at=due_at,
                created_at=created_at,
                context_json=json.dumps(ctx_payload, ensure_ascii=False),
            )
            db.add(task)
            db.flush()

            dispatched = False
            action_due = due_at + timedelta(days=1) if spec["due_days"] > 0 else now - timedelta(hours=12)
            for rev, ev in enumerate(spec["events"], start=1):
                if ev.get("dispatch"):
                    dispatched = True
                if ev.get("by_admin"):
                    actor = admin
                elif ev.get("by_action_officer"):
                    actor = action_officer
                else:
                    actor = check_officer
                update_row = FindingAssignmentUpdate(
                    id=_demo_uuid(f"{spec['key']}-rev-{rev}"),
                    assignment_id=task_id,
                    revision=rev,
                    request_id=_demo_uuid(f"{spec['key']}-req-{rev}"),
                    action=ev["action"],
                    status=ev["status"],
                    note=ev["note"],
                    blocker=ev.get("blocker"),
                    result=ev.get("result"),
                    actor_id=actor.id,
                    actor_name=actor.name,
                    created_at=now - timedelta(hours=ev["hours_ago"]),
                    phase=ev.get("phase") or ("ACTION" if dispatched else "CHECK"),
                    evidence_key=None,
                    request_signature=None,
                    action_assignee_id=action_officer.id if dispatched else None,
                    action_assignee_name=action_officer.name if dispatched else None,
                    action_due_at=action_due if dispatched else None,
                    action_instructions=spec.get("action_instructions") if dispatched else None,
                )
                db.add(update_row)

        db.commit()
        _SEED_CHECKED = True
        return True
    except (IntegrityError, SQLAlchemyError):
        db.rollback()
        _SEED_CHECKED = True
        return False
