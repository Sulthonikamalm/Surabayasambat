"""Shared dashboard assignments across internal and snapshot deployments."""

import json
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy import and_, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.auth import require_roles, token_digest
from app.database.models import (DeskReview, FieldVerification, FindingAssignment, FindingAssignmentUpdate, FindingEvent,
                                 ModelPrediction, RawSignal, StaffAccount, utcnow)
from app.database.session import get_db
from app.domain import UserRole


class AssignmentCreate(BaseModel):
    finding_ref: str = Field(pattern=r"^(live|snapshot):[a-f0-9]{64}$")
    kind: Literal["CLARIFICATION", "FIELD_CHECK"]
    assignee_id: str = Field(min_length=1, max_length=36)
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    location_hint: Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)] | None = None
    due_at: AwareDatetime



class ProgressCreate(BaseModel):
    request_id: UUID
    revision: int = Field(ge=0)
    action: Literal["PROGRESS", "BLOCK", "UNBLOCK", "REPORT_RESULT"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    result: Literal["CONFIRMED", "NOT_CONFIRMED", "NOT_FOUND", "INCONCLUSIVE", "WRONG_LOCATION"] | None = None


OPEN_STATES = {"ASSIGNED", "IN_PROGRESS"}
LEGACY_EVENTS = {
    "FIELD_TASK_ASSIGNED": "ASSIGNED", "FIELD_TASK_STARTED": "PROGRESS", "FIELD_TASK_COMPLETED": "REPORT_RESULT",
}
RESULTS = {
    "CLARIFICATION": {"CONFIRMED", "NOT_CONFIRMED", "INCONCLUSIVE"},
    "FIELD_CHECK": {"CONFIRMED", "NOT_FOUND", "INCONCLUSIVE", "WRONG_LOCATION"},
}


def new_rows():
    latest = (select(FindingAssignmentUpdate.assignment_id, func.max(FindingAssignmentUpdate.revision).label("revision"))
              .group_by(FindingAssignmentUpdate.assignment_id).subquery())
    return (select(FindingAssignment, StaffAccount, FindingAssignmentUpdate)
            .join(StaffAccount, StaffAccount.id == FindingAssignment.assignee_id)
            .outerjoin(latest, latest.c.assignment_id == FindingAssignment.id)
            .outerjoin(FindingAssignmentUpdate, and_(FindingAssignmentUpdate.assignment_id == latest.c.assignment_id,
                                                     FindingAssignmentUpdate.revision == latest.c.revision)))


def journal_entry(event):
    return {"revision": event.revision, "action": event.action, "status": event.status,
            "actor_name": event.actor_name, "note": event.note, "blocker": event.blocker,
            "result": event.result, "created_at": as_utc(event.created_at)}


def assignment_entry(name, created_at, note):
    return {"revision": 0, "action": "ASSIGNED", "status": "ASSIGNED",
            "actor_name": name, "note": note, "created_at": as_utc(created_at)}


def legacy_history(db, task):
    history = []
    events = db.scalars(select(FindingEvent).where(
        FindingEvent.prediction_id == task.prediction_id, FindingEvent.event_type.in_(LEGACY_EVENTS)
    ).order_by(FindingEvent.id.desc()))
    for event in events:
        if json.loads(event.metadata_json).get("task_id") != task.id:
            continue
        action = LEGACY_EVENTS[event.event_type]
        history.append({"action": action, "actor_name": event.actor_name, "created_at": as_utc(event.created_at),
                        "note": (task.notes or event.description) if action == "REPORT_RESULT" else event.description,
                        "result": task.result if action == "REPORT_RESULT" else None})
    return history or [assignment_entry(task.assigned_by, task.created_at, task.instructions)]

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


def public(task, officer, latest=None):
    return {**json.loads(task.context_json), "id": task.id, "kind": task.kind,
            "status": latest.status if latest else "ASSIGNED", "assignee_name": officer.name,
            "assignee_id": officer.id, "instructions": task.instructions, "location_hint": task.location_hint,
            "due_at": as_utc(task.due_at), "created_at": as_utc(task.created_at),
            "revision": latest.revision if latest else 0, "latest_update": journal_entry(latest) if latest else None,
            "blocker": latest.blocker if latest else None, "result": latest.result if latest else None,
            "legacy": False, "overdue": overdue(latest.status if latest else "ASSIGNED", task.due_at)}


def overdue(status, due_at):
    return status in OPEN_STATES and due_at is not None and as_utc(due_at) < utcnow()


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
            "assignee_id": task.assigned_to, "legacy": True, "blocker": None, "result": task.result,
            "overdue": overdue(task.status, task.due_at),
            "latest_update": {"note": task.notes or ("Pengecekan dimulai." if task.started_at else "Tugas dibuat."),
                              "created_at": as_utc(task.completed_at or task.updated_at)},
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
        rows = db.execute(new_rows().where(FindingAssignment.finding_ref.in_(refs)))
        assignments.update((task.finding_ref, public(task, officer, latest)) for task, officer, latest in rows)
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

    def list_tasks(db, assignee_id=None):
        query = new_rows()
        legacy_query = legacy_rows() if not hosted else None
        if assignee_id is not None:
            query = query.where(FindingAssignment.assignee_id == assignee_id)
            if legacy_query is not None:
                legacy_query = legacy_query.where(FieldVerification.assigned_to == assignee_id)
        tasks = [public(*row) for row in db.execute(query)]
        if legacy_query is not None:
            tasks.extend(legacy_public(*row) for row in db.execute(legacy_query))
        return tasks

    def paginate(tasks, page):
        tasks.sort(key=lambda item: (item["status"] not in OPEN_STATES,
                                     item["due_at"] or datetime.max.replace(tzinfo=timezone.utc), item["id"]))
        start = (page - 1) * 20
        return {"items": tasks[start:start + 20], "page": page, "has_next": len(tasks) > start + 20}

    @router.get("/mine")
    def mine(page: int = Query(1, ge=1), user=Depends(require_roles(UserRole.FIELD_OFFICER)), db=Depends(get_db)):
        return paginate(list_tasks(db, user.id), page)

    @router.get("/all", dependencies=[Depends(require_roles(UserRole.ADMIN))])
    def all_tasks(page: int = Query(1, ge=1), assignee_id: str | None = None,
                  status: Literal["ASSIGNED", "IN_PROGRESS", "REPORTED", "COMPLETED", "CANCELLED"] | None = None,
                  blocked: bool = False, late: bool = False, db=Depends(get_db)):
        tasks = [task for task in list_tasks(db, assignee_id) if
                 (status is None or task["status"] == status) and
                 (not blocked or task["blocker"]) and (not late or task["overdue"])]
        return paginate(tasks, page)

    @router.get("/{task_id}")
    def detail(task_id: str, user=Depends(require_roles(UserRole.ADMIN, UserRole.FIELD_OFFICER)), db=Depends(get_db)):
        if not hosted and task_id.startswith("legacy-") and task_id[7:].isdigit() and len(task_id) <= 24:
            row = db.execute(legacy_rows().where(FieldVerification.id == int(task_id[7:]))).first()
            if row and (user.role == UserRole.ADMIN or row[0].assigned_to == user.id):
                return {**legacy_public(*row), "history": legacy_history(db, row[0])}
        else:
            row = db.execute(new_rows().where(FindingAssignment.id == task_id)).first()
            if row and (user.role == UserRole.ADMIN or row[0].assignee_id == user.id):
                task = row[0]
                creator = db.get(StaffAccount, task.created_by)
                events = db.scalars(select(FindingAssignmentUpdate).where(FindingAssignmentUpdate.assignment_id == task_id)
                                    .order_by(FindingAssignmentUpdate.revision.desc())).all()
                # Keep the summary and timeline consistent if a concurrent update arrived after the first read.
                return {**public(task, row[1], events[0] if events else None),
                        "history": [*(journal_entry(event) for event in events),
                                    assignment_entry(creator.name, task.created_at, task.instructions)]}
        raise HTTPException(404, "Penugasan tidak ditemukan.")

    @router.post("/{task_id}/updates")
    def add_update(task_id: str, payload: ProgressCreate, user=Depends(require_roles(UserRole.FIELD_OFFICER)),
                   db=Depends(get_db)):
        task = db.get(FindingAssignment, task_id)
        if not task or task.assignee_id != user.id:
            raise HTTPException(404, "Penugasan tidak ditemukan.")
        query = select(FindingAssignmentUpdate).where(FindingAssignmentUpdate.assignment_id == task_id)
        request_id = str(payload.request_id)

        def repeated():
            event = db.scalar(query.where(FindingAssignmentUpdate.request_id == request_id))
            if event:
                if (event.revision, event.action, event.note, event.result) != (
                    payload.revision + 1, payload.action, payload.note, payload.result
                ):
                    raise HTTPException(409, "ID kiriman sudah digunakan untuk pembaruan lain.")
                return journal_entry(event)
            return None

        existing = repeated()
        if existing:
            return existing
        latest = db.scalar(query.order_by(FindingAssignmentUpdate.revision.desc()).limit(1))
        if (latest.revision if latest else 0) != payload.revision:
            existing = repeated()
            if existing:
                return existing
            raise HTTPException(409, "Progres telah berubah. Periksa riwayat terbaru sebelum mengirim ulang.")
        if latest and latest.status == "REPORTED":
            raise HTTPException(409, "Hasil tugas sudah dilaporkan.")
        blocker = latest.blocker if latest else None
        if payload.action == "BLOCK":
            blocker = payload.note
        if payload.action == "UNBLOCK":
            if not blocker:
                raise HTTPException(422, "Tidak ada hambatan aktif.")
            blocker = None
        if payload.action == "REPORT_RESULT":
            if payload.result not in RESULTS[task.kind]:
                raise HTTPException(422, "Pilih hasil yang sesuai dengan jenis tugas.")
        elif payload.result is not None:
            raise HTTPException(422, "Hasil hanya dapat dikirim lewat Lapor hasil.")

        event = FindingAssignmentUpdate(
            id=str(uuid4()), assignment_id=task_id, revision=payload.revision + 1,
            request_id=request_id, action=payload.action, note=payload.note, result=payload.result,
            status="REPORTED" if payload.action == "REPORT_RESULT" else "IN_PROGRESS",
            blocker=blocker, actor_id=user.id, actor_name=user.name,
        )
        db.add(event)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            existing = repeated()
            if existing:
                return existing
            if db.scalar(query.where(FindingAssignmentUpdate.revision == payload.revision + 1)):
                raise HTTPException(409, "Progres telah berubah. Periksa riwayat terbaru sebelum mengirim ulang.") from exc
            raise
        return journal_entry(event)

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
