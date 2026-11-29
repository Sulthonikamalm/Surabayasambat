"""Shared dashboard assignments across internal and snapshot deployments."""

import json
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.auth import get_current_user, require_roles, token_digest
from app.database.models import DeskReview, FieldVerification, FindingAssignment, ModelPrediction, RawSignal, StaffAccount, utcnow
from app.database.session import get_db
from app.domain import UserRole


class AssignmentCreate(BaseModel):
    finding_ref: str = Field(pattern=r"^(live|snapshot):[a-f0-9]{64}$")
    kind: Literal["CLARIFICATION", "FIELD_CHECK"]
    assignee_id: str = Field(min_length=1, max_length=36)
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    location_hint: Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)] | None = None
    due_at: AwareDatetime


def live_ref(signal_hash):
    return "live:" + signal_hash


def snapshot_ref(item):
    source = [item.get(key) for key in ("signal_id", "source_account", "post_url", "timestamp", "raw_text")]
    return "snapshot:" + token_digest(json.dumps(source, ensure_ascii=False, separators=(",", ":")))


def lock_signal(db, signal_id):
    db.execute(update(RawSignal).where(RawSignal.id == signal_id).values(id=RawSignal.id))


def context(item):
    return {
        "summary": item.get("summary") or "Indikasi masalah",
        "category": item.get("category_label"),
        "source_url": item.get("post_url"),
        "source_text": (item.get("raw_text") or "")[:4000],
        "source_at": item.get("timestamp"),
    }


def public(task, officer):
    return {"id": task.id, "kind": task.kind, "status": "ASSIGNED", "assignee_name": officer.name,
            "instructions": task.instructions, "location_hint": task.location_hint,
            "due_at": as_utc(task.due_at), "created_at": as_utc(task.created_at), **json.loads(task.context_json)}


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def legacy_rows():
    return (select(FieldVerification, RawSignal, ModelPrediction, DeskReview, StaffAccount)
            .join(ModelPrediction, ModelPrediction.id == FieldVerification.prediction_id)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .join(DeskReview, DeskReview.id == FieldVerification.desk_review_id)
            .outerjoin(StaffAccount, StaffAccount.id == FieldVerification.assigned_to))


def legacy_public(task, signal, prediction, desk, officer):
    return {"id": f"legacy-{task.id}", "kind": "FIELD_CHECK", "status": task.status,
            "assignee_name": officer.name if officer else task.assigned_team or task.assigned_to,
            "instructions": task.instructions, "location_hint": desk.corrected_location or task.actual_location,
            "due_at": as_utc(task.due_at), "created_at": as_utc(task.created_at),
            "summary": desk.corrected_summary or prediction.summary or "Indikasi masalah",
            "category": desk.corrected_category or prediction.category,
            "source_text": signal.raw_text[:4000], "source_url": signal.post_url,
            "source_at": as_utc(signal.comment_created_at)}


def enrich(db, items, *, hosted=False):
    if hosted:
        for item in items:
            item["assignment_ref"] = snapshot_ref(item) if item.get("signal_id") else None
    refs = [item["assignment_ref"] for item in items if item.get("assignment_ref")]
    assignments = {}
    if not hosted and items:
        rows = db.execute(legacy_rows().where(RawSignal.id.in_([item["signal_id"] for item in items]))
                          .order_by(FieldVerification.updated_at, FieldVerification.id))
        for row in rows:
            assignments[live_ref(row[1].signal_hash)] = legacy_public(*row)
    if refs:
        rows = db.execute(select(FindingAssignment, StaffAccount)
                          .join(StaffAccount, StaffAccount.id == FindingAssignment.assignee_id)
                          .where(FindingAssignment.finding_ref.in_(refs)))
        assignments.update((task.finding_ref, public(task, officer)) for task, officer in rows)
    for item in items:
        item["assignment"] = assignments.get(item.get("assignment_ref"))


def live_item(db, ref):
    from app.modules.analytics.service import AnalyticsService

    # The live reference is anchored to the source hash, not a prediction version.
    signal_hash = ref.removeprefix("live:")
    signal_id = db.scalar(select(RawSignal.id).where(RawSignal.signal_hash == signal_hash))
    if signal_id is None:
        return None
    lock_signal(db, signal_id)
    prediction = db.scalar(select(ModelPrediction.id)
                           .where(ModelPrediction.signal_id == signal_id, ModelPrediction.selected_as_candidate.is_(True))
                           .order_by(ModelPrediction.id.desc()).limit(1))
    if prediction is None:
        return None
    item = AnalyticsService(db).problem(prediction)
    if not item:
        return None
    if db.scalar(select(FieldVerification.id).join(ModelPrediction)
                 .where(ModelPrediction.signal_id == signal_id).limit(1)):
        raise HTTPException(409, "Temuan ini sudah memiliki penugasan pengecekan.")
    return item


def assignment_router(snapshot_lookup=None):
    router = APIRouter(prefix="/api/assignments")
    hosted = snapshot_lookup is not None

    @router.post("", status_code=201)
    def create(payload: AssignmentCreate, user=Depends(require_roles(UserRole.ADMIN)), db=Depends(get_db)):
        correct_scope = payload.finding_ref.startswith("snapshot:" if hosted else "live:")
        item = (snapshot_lookup(payload.finding_ref) if hosted else live_item(db, payload.finding_ref)) if correct_scope else None
        if item is None:
            raise HTTPException(404, "Temuan tidak tersedia.")
        if payload.due_at <= utcnow():
            raise HTTPException(422, "Tenggat harus setelah waktu saat ini.")
        location = item.get("location") or {}
        mapped = (location.get("status") == "RESOLVED" and location.get("latitude") is not None
                  and location.get("longitude") is not None)
        hint = payload.location_hint or (location.get("display_name") or location.get("raw_text") if mapped else None)
        if payload.kind == "FIELD_CHECK" and not hint:
            raise HTTPException(422, "Isi lokasi rujukan untuk cek lapangan.")
        active = db.execute(update(StaffAccount).where(
            StaffAccount.id == payload.assignee_id, StaffAccount.role == UserRole.FIELD_OFFICER,
            StaffAccount.active.is_(True)
        ).values(active=True))
        if active.rowcount != 1:
            raise HTTPException(422, "Pilih akun Petugas aktif.")
        officer = db.get(StaffAccount, payload.assignee_id)
        task = FindingAssignment(id=str(uuid4()), finding_ref=payload.finding_ref, kind=payload.kind,
                                 assignee_id=officer.id, created_by=user.id, instructions=payload.instructions,
                                 due_at=payload.due_at.astimezone(timezone.utc), location_hint=hint,
                                 context_json=json.dumps(context(item), ensure_ascii=False))
        db.add(task)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            if db.scalar(select(FindingAssignment.id).where(FindingAssignment.finding_ref == payload.finding_ref)):
                raise HTTPException(409, "Temuan ini sudah ditugaskan.") from exc
            raise
        return public(task, officer)

    @router.get("/mine")
    def mine(page: int = Query(1, ge=1), user=Depends(require_roles(UserRole.FIELD_OFFICER)), db=Depends(get_db)):
        rows = db.execute(select(FindingAssignment, StaffAccount)
                          .join(StaffAccount, StaffAccount.id == FindingAssignment.assignee_id)
                          .where(FindingAssignment.assignee_id == user.id))
        tasks = [public(*row) for row in rows]
        if not hosted:
            tasks.extend(legacy_public(*row) for row in db.execute(legacy_rows().where(FieldVerification.assigned_to == user.id)))
        tasks.sort(key=lambda item: (item["due_at"] or datetime.max.replace(tzinfo=timezone.utc), item["id"]))
        start = (page - 1) * 20
        return {"items": tasks[start:start + 20], "page": page, "has_next": len(tasks) > start + 20}

    @router.get("/{task_id}")
    def detail(task_id: str, user=Depends(get_current_user), db=Depends(get_db)):
        if not hosted and task_id.startswith("legacy-") and task_id[7:].isdigit() and len(task_id) <= 24:
            row = db.execute(legacy_rows().where(FieldVerification.id == int(task_id[7:]))).first()
            if row and (user.role == UserRole.ADMIN or row[0].assigned_to == user.id):
                return legacy_public(*row)
        else:
            row = db.execute(select(FindingAssignment, StaffAccount)
                             .join(StaffAccount, StaffAccount.id == FindingAssignment.assignee_id)
                             .where(FindingAssignment.id == task_id)).first()
            if row and (user.role == UserRole.ADMIN or row[0].assignee_id == user.id):
                return public(*row)
        raise HTTPException(404, "Penugasan tidak ditemukan.")

    return router


def enrich_dashboard(db, data, *, hosted=False):
    items = data["table"]["items"]
    try:
        enrich(db, items, hosted=hosted)
    except SQLAlchemyError:
        db.rollback()
        for item in items:
            item["assignment_unavailable"] = True
    return data
