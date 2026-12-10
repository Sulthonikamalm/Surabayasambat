"""Shared dashboard assignments across internal and snapshot deployments."""

import json
import os
from hashlib import sha256
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import aliased

from app.assignment_evidence import EvidenceStorage, MAX_BYTES, sanitize_photo
from app.auth import require_roles, token_digest
from app.database.models import (DeskReview, FieldVerification, FindingAssignment, FindingAssignmentUpdate, FindingEvent,
                                 ModelPrediction, RawSignal, StaffAccount, utcnow)
from app.database.session import get_db
from app.domain import UserRole
from app.public_tracking import (
    allocate_unique_tracking_code,
    build_ig_reply_template,
    default_ig_reply_state,
    parse_context,
    resolve_tracking_code,
    tracking_url_for,
)


class AssignmentCreate(BaseModel):
    finding_ref: str = Field(pattern=r"^(live|snapshot):[a-f0-9]{64}$")
    kind: Literal["CLARIFICATION", "FIELD_CHECK"]
    assignee_id: str = Field(min_length=1, max_length=36)
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    location_hint: Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)] | None = None
    due_at: AwareDatetime


class IgReplyUpdate(BaseModel):
    replied: bool = True
    mode: Literal["manual_assist", "graph_api"] = "manual_assist"


Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Submission(BaseModel):
    request_id: UUID
    revision: int = Field(ge=0)


class ProgressCreate(Submission):
    action: Literal["PROGRESS", "BLOCK", "UNBLOCK", "REPORT_RESULT"]
    note: Note
    result: Literal["CONFIRMED", "NOT_CONFIRMED", "NOT_FOUND", "INCONCLUSIVE", "WRONG_LOCATION"] | None = None


class ReportCreate(Submission):
    phase: Literal["CHECK", "ACTION"]
    note: Note
    result: str | None = None


class ReviewCreate(Submission):
    decision: Literal["APPROVE", "RETURN", "CLOSE"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


class DispatchCreate(Submission):
    assignee_id: str = Field(min_length=1, max_length=36)
    instructions: Note
    due_at: AwareDatetime


OPEN_STATES = {"ASSIGNED", "IN_PROGRESS"}
REVIEW_STATES = {"REPORTED", "ACTION_REVIEW", "AWAITING_DISPATCH"}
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
            "result": event.result, "created_at": as_utc(event.created_at), "phase": event.phase or "CHECK",
            "has_evidence": event.evidence_key is not None}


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


def context(item, *, tracking_code: str | None = None):
    data = {
        "summary": item.get("summary") or "Indikasi masalah",
        "category": item.get("category_label"),
        "urgency": item.get("urgency"),
        "urgency_label": item.get("urgency_label"),
        "source_url": item.get("post_url"),
        "source_text": (item.get("raw_text") or "")[:4000],
        "source_at": item.get("timestamp"),
        "comment_created_at": item.get("comment_created_at"),
        "category_key": item.get("category"),
        "match_location": item.get("location"),
        "ig_reply": {
            "mode": "manual_assist",
            "status": "PENDING",
            "replied_at": None,
            "replied_by": None,
        },
    }
    if tracking_code:
        data["tracking_code"] = tracking_code
    if item.get("simulation_demo") is True:
        data["simulation_demo"] = True
    return data


def public(task, officer, latest=None):
    ctx = parse_context(task.context_json)
    status = latest.status if latest else "ASSIGNED"
    action_id = latest.action_assignee_id if latest else None
    due_at = latest.action_due_at if action_id else task.due_at
    code = resolve_tracking_code(task, ctx)
    ig_reply = default_ig_reply_state(ctx)
    reply_template = build_ig_reply_template(
        code=code,
        summary=ctx.get("summary"),
        location_hint=task.location_hint,
        status=status,
    )
    return {**ctx, "id": task.id, "kind": task.kind, "status": status,
            "tracking_code": code, "tracking_url": tracking_url_for(code),
            "ig_reply": ig_reply, "ig_reply_template": reply_template,
            "assignee_name": latest.action_assignee_name if action_id else officer.name,
            "assignee_id": action_id or officer.id, "instructions": task.instructions,
            "location_hint": task.location_hint, "due_at": as_utc(due_at), "created_at": as_utc(task.created_at),
            "check_due_at": as_utc(task.due_at), "check_assignee_name": officer.name,
            "action_due_at": as_utc(latest.action_due_at) if action_id else None,
            "action_assignee_name": latest.action_assignee_name if action_id else None,
            "action_instructions": latest.action_instructions if action_id else None,
            "phase": "ACTION" if action_id else "CHECK",
            "revision": latest.revision if latest else 0, "latest_update": journal_entry(latest) if latest else None,
            "blocker": latest.blocker if latest else None, "result": latest.result if latest else None,
            "legacy": False, "overdue": overdue(status, due_at)}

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


def create_assignment_record(db, item, payload, user):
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
    task_id = str(uuid4())
    tracking_code = allocate_unique_tracking_code(db, task_id)
    task = FindingAssignment(id=task_id, finding_ref=payload.finding_ref, kind=payload.kind,
                             assignee_id=officer.id, created_by=user.id, instructions=payload.instructions,
                             due_at=payload.due_at.astimezone(timezone.utc), location_hint=hint,
                             context_json=json.dumps(context(item, tracking_code=tracking_code), ensure_ascii=False))
    db.add(task)
    return task, officer


def assignment_router(snapshot_lookup=None):
    router = APIRouter(prefix="/api/assignments")
    hosted = snapshot_lookup is not None

    @router.post("", status_code=201)
    def create(payload: AssignmentCreate, user=Depends(require_roles(UserRole.ADMIN)), db=Depends(get_db)):
        correct_scope = payload.finding_ref.startswith("snapshot:" if hosted else "live:")
        item = (snapshot_lookup(payload.finding_ref) if hosted else live_item(db, payload.finding_ref)) if correct_scope else None
        if item is None:
            raise HTTPException(404, "Temuan tidak tersedia.")
        task, officer = create_assignment_record(db, item, payload, user)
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
            query = query.where(or_(FindingAssignment.assignee_id == assignee_id,
                                    FindingAssignmentUpdate.action_assignee_id == assignee_id))
            if legacy_query is not None:
                legacy_query = legacy_query.where(FieldVerification.assigned_to == assignee_id)
        tasks = [public(*row) for row in db.execute(query)]
        if legacy_query is not None:
            tasks.extend(legacy_public(*row) for row in db.execute(legacy_query))
        return tasks

    def paginate(tasks, page, owner=None):
        tasks.sort(key=lambda item: (item["status"] not in OPEN_STATES
                                     or (owner is not None and item["assignee_id"] != owner),
                                     item["due_at"] or datetime.max.replace(tzinfo=timezone.utc), item["id"]))
        start = (page - 1) * 20
        return {"items": tasks[start:start + 20], "page": page, "has_next": len(tasks) > start + 20}

    def officer_queue(task, user):
        if task["assignee_id"] != user.id:
            return "archive"
        if task["status"] in OPEN_STATES:
            return "active"
        return "review" if task["status"] in REVIEW_STATES else "archive"

    @router.get("/mine")
    def mine(page: int = Query(1, ge=1), queue: Literal["all", "active", "late", "review", "archive"] = "all",
             search: str = Query("", max_length=120), user=Depends(require_roles(UserRole.FIELD_OFFICER)), db=Depends(get_db)):
        tasks = list_tasks(db, user.id)
        buckets = {key: [] for key in ("active", "review", "archive")}
        for task in tasks:
            buckets[officer_queue(task, user)].append(task)
        buckets["late"] = [task for task in buckets["active"] if task["overdue"]]
        next_task = min((task for task in buckets["active"] if task["due_at"]),
                        key=lambda task: (task["due_at"], task["id"]), default=None)
        selection = tasks if queue == "all" else buckets[queue]
        terms = search.casefold().split()
        if terms:
            selection = [task for task in selection if all(term in " ".join(
                task.get(key) or "" for key in ("summary", "location_hint", "category")
            ).casefold() for term in terms)]
        return {**paginate(selection, page, user.id), "counts": {key: len(items) for key, items in buckets.items()},
                "next_due": {key: next_task[key] for key in ("id", "summary", "due_at", "overdue")} if next_task else None}

    @router.get("/activity")
    def activity(page: int = Query(1, ge=1), user=Depends(require_roles(UserRole.FIELD_OFFICER)), db=Depends(get_db)):
        # Once a task is handed off, both of its officers can see its existing journal.
        handed_off = select(FindingAssignmentUpdate.assignment_id).where(FindingAssignmentUpdate.action_assignee_id == user.id)
        owned = select(FindingAssignment).where(or_(FindingAssignment.assignee_id == user.id,
                                                   FindingAssignment.id.in_(handed_off)))
        limit = page * 20 + 1
        journal_rows = db.execute(select(FindingAssignmentUpdate, FindingAssignment)
                                  .join(FindingAssignment, FindingAssignment.id == FindingAssignmentUpdate.assignment_id)
                                  .where(FindingAssignment.id.in_(owned.with_only_columns(FindingAssignment.id)))
                                  .order_by(FindingAssignmentUpdate.created_at.desc(),
                                            FindingAssignmentUpdate.assignment_id, FindingAssignmentUpdate.revision.desc())
                                  .limit(limit))
        activity_items = [{**journal_entry(event), "task_id": task.id, "summary": json.loads(task.context_json)["summary"]}
                          for event, task in journal_rows]
        creator = aliased(StaffAccount)
        created = db.execute(owned.add_columns(creator.name).join(creator, creator.id == FindingAssignment.created_by)
                             .order_by(FindingAssignment.created_at.desc(), FindingAssignment.id)
                             .limit(limit))
        activity_items.extend({**assignment_entry(name, task.created_at, task.instructions), "task_id": task.id,
                               "summary": json.loads(task.context_json)["summary"]} for task, name in created)
        if not hosted:
            for row in db.execute(legacy_rows().where(FieldVerification.assigned_to == user.id)):
                task = legacy_public(*row)
                activity_items.extend({**event, "task_id": task["id"], "summary": task["summary"]}
                                      for event in legacy_history(db, row[0]))
        activity_items.sort(key=lambda entry: (-entry["created_at"].timestamp(), entry["task_id"],
                                              -entry.get("revision", 0)))
        start = (page - 1) * 20
        return {"items": activity_items[start:start + 20], "page": page, "has_next": len(activity_items) > start + 20}

    @router.get("/all", dependencies=[Depends(require_roles(UserRole.ADMIN))])
    def all_tasks(page: int = Query(1, ge=1), assignee_id: str | None = None,
                  status: Literal["ASSIGNED", "IN_PROGRESS", "REPORTED", "ACTION_REVIEW", "AWAITING_DISPATCH",
                                  "CLOSED_NO_ACTION", "APPROVED", "COMPLETED", "CANCELLED"] | None = None,
                  review: bool = False,
                  blocked: bool = False, late: bool = False,
                  ig_pending: bool = False, db=Depends(get_db)):
        all_items = list_tasks(db)
        counts = {
            "total": len(all_items),
            "active": sum(1 for task in all_items if task["status"] in OPEN_STATES),
            "review": sum(1 for task in all_items if task["status"] in REVIEW_STATES),
            "done": sum(1 for task in all_items if task["status"] in {"APPROVED", "COMPLETED", "CLOSED_NO_ACTION"}),
            "blocked": sum(1 for task in all_items if task["blocker"]),
            "late": sum(1 for task in all_items if task["overdue"]),
            "ig_pending": sum(
                1 for task in all_items
                if not task.get("legacy") and (task.get("ig_reply") or {}).get("status") != "REPLIED"
            ),
        }
        tasks = [task for task in all_items if
                 (status is None or task["status"] == status) and
                 (not review or task["status"] in {"REPORTED", "ACTION_REVIEW"}) and
                 (assignee_id is None or task["assignee_id"] == assignee_id) and
                 (not blocked or task["blocker"]) and (not late or task["overdue"]) and
                 (not ig_pending or (not task.get("legacy") and (task.get("ig_reply") or {}).get("status") != "REPLIED"))]
        return {**paginate(tasks, page), "counts": counts, "total_filtered": len(tasks)}

    @router.post("/{task_id}/ig-reply")
    def mark_ig_reply(task_id: str, payload: IgReplyUpdate, user=Depends(require_roles(UserRole.ADMIN)), db=Depends(get_db)):
        row = db.execute(new_rows().where(FindingAssignment.id == task_id)).first()
        if not row:
            raise HTTPException(404, "Penugasan tidak ditemukan.")
        task, officer, latest = row
        ctx = parse_context(task.context_json)
        ctx["tracking_code"] = resolve_tracking_code(task, ctx)
        if payload.replied:
            ctx["ig_reply"] = {
                "mode": payload.mode,
                "status": "REPLIED",
                "replied_at": utcnow().isoformat(),
                "replied_by": user.name,
            }
        else:
            ctx["ig_reply"] = {
                "mode": payload.mode,
                "status": "PENDING",
                "replied_at": None,
                "replied_by": None,
            }
        task.context_json = json.dumps(ctx, ensure_ascii=False)
        db.commit()
        return public(task, officer, latest)

    @router.get("/{task_id}")
    def detail(task_id: str, user=Depends(require_roles(UserRole.ADMIN, UserRole.FIELD_OFFICER)), db=Depends(get_db)):
        if not hosted and task_id.startswith("legacy-") and task_id[7:].isdigit() and len(task_id) <= 23:
            row = db.execute(legacy_rows().where(FieldVerification.id == int(task_id[7:]))).first()
            if row and (user.role == UserRole.ADMIN or row[0].assigned_to == user.id):
                return {**legacy_public(*row), "history": legacy_history(db, row[0])}
        else:
            row = db.execute(new_rows().where(FindingAssignment.id == task_id)).first()
            if row and can_read(row[0], row[2], user):
                task = row[0]
                creator = db.get(StaffAccount, task.created_by)
                events = db.scalars(select(FindingAssignmentUpdate).where(FindingAssignmentUpdate.assignment_id == task_id)
                                    .order_by(FindingAssignmentUpdate.revision.desc())).all()
                # Keep the summary and timeline consistent if a concurrent update arrived after the first read.
                return {**public(task, row[1], events[0] if events else None),
                        "history": [*(journal_entry(event) for event in events),
                                    assignment_entry(creator.name, task.created_at, task.instructions)]}
        raise HTTPException(404, "Penugasan tidak ditemukan.")

    def journal(task_id):
        return select(FindingAssignmentUpdate).where(FindingAssignmentUpdate.assignment_id == task_id)

    def latest_event(db, task_id):
        return db.scalar(journal(task_id).order_by(FindingAssignmentUpdate.revision.desc()).limit(1))

    def can_read(task, latest, user):
        return user.role == UserRole.ADMIN or user.id in {
            task.assignee_id, latest.action_assignee_id if latest else None,
        }

    def load_task(db, task_id, user):
        task = db.get(FindingAssignment, task_id)
        latest = latest_event(db, task_id) if task else None
        if not task or not can_read(task, latest, user):
            raise HTTPException(404, "Penugasan tidak ditemukan.")
        return task, latest

    def is_current_officer(task, latest, user):
        owner = (latest.action_assignee_id if latest else None) or task.assignee_id
        if user.id != owner:
            raise HTTPException(403, "Pembaruan hanya dapat dikirim oleh petugas tahap aktif.")

    def signature(payload, raw=None):
        return sha256(payload.model_dump_json().encode() + b"\x00" + (raw or b"")).hexdigest()

    def find_retry(db, task_id, user, payload, digest):
        event = db.scalar(journal(task_id).where(FindingAssignmentUpdate.request_id == str(payload.request_id)))
        if event:
            legacy_retry = (event.request_signature is None and isinstance(payload, ProgressCreate) and
                            (payload.revision + 1, payload.action, payload.note, payload.result) ==
                            (event.revision, event.action, event.note, event.result))
            if event.actor_id != user.id or (event.request_signature != digest and not legacy_retry):
                raise HTTPException(409, "ID kiriman sudah digunakan untuk pembaruan lain.")
            return journal_entry(event)
        return None

    def require_revision(latest, payload):
        if (latest.revision if latest else 0) != payload.revision:
            raise HTTPException(409, "Penugasan telah berubah. Periksa riwayat terbaru.")

    def save(db, task, latest, user, payload, digest, *, action, status, note, result=None, blocker=None,
             evidence=None, officer=None, storage=None):
        event = FindingAssignmentUpdate(
            id=str(uuid4()), assignment_id=task.id, revision=payload.revision + 1,
            request_id=str(payload.request_id), request_signature=digest, action=action, status=status,
            note=note, result=result, blocker=blocker, actor_id=user.id, actor_name=user.name,
            evidence_key=evidence, phase="ACTION" if officer or (latest and latest.action_assignee_id) else "CHECK",
            action_assignee_id=officer.id if officer else latest.action_assignee_id if latest else None,
            action_assignee_name=officer.name if officer else latest.action_assignee_name if latest else None,
            action_due_at=payload.due_at.astimezone(timezone.utc) if officer else latest.action_due_at if latest else None,
            action_instructions=payload.instructions if officer else latest.action_instructions if latest else None,
        )
        db.add(event)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            if evidence:
                storage.discard(evidence)
            existing = find_retry(db, task.id, user, payload, digest)
            if existing:
                return existing
            if db.scalar(journal(task.id).where(FindingAssignmentUpdate.revision == payload.revision + 1)):
                raise HTTPException(409, "Penugasan telah berubah. Periksa riwayat terbaru.") from exc
            raise
        return journal_entry(event)

    @router.post("/{task_id}/updates")
    def add_update(task_id: str, payload: ProgressCreate, user=Depends(require_roles(UserRole.FIELD_OFFICER)),
                   db=Depends(get_db)):
        task, latest = load_task(db, task_id, user)
        digest = signature(payload)
        existing = find_retry(db, task_id, user, payload, digest)
        if existing:
            return existing
        is_current_officer(task, latest, user)
        require_revision(latest, payload)
        if payload.action == "REPORT_RESULT" or payload.result is not None:
            raise HTTPException(422, "Gunakan formulir laporan hasil untuk mengirim hasil dan foto.")
        if latest and latest.status not in OPEN_STATES:
            raise HTTPException(409, "Tahap ini sedang ditinjau atau sudah ditutup.")
        blocker = latest.blocker if latest else None
        if payload.action == "BLOCK":
            blocker = payload.note
        if payload.action == "UNBLOCK":
            if not blocker:
                raise HTTPException(422, "Tidak ada hambatan aktif.")
            blocker = None
        return save(db, task, latest, user, payload, digest, action=payload.action,
                    status="IN_PROGRESS", note=payload.note, blocker=blocker)

    @router.post("/{task_id}/reports")
    def report_result(
        task_id: str, request_id: Annotated[UUID, Form()], revision: Annotated[int, Form(ge=0)],
        phase: Annotated[Literal["CHECK", "ACTION"], Form()],
        note: Annotated[str, Form()], result: Annotated[str | None, Form()] = None,
        photo: UploadFile | None = File(None), user=Depends(require_roles(UserRole.FIELD_OFFICER)), db=Depends(get_db),
    ):
        task, latest = load_task(db, task_id, user)
        try:
            payload = ReportCreate(request_id=request_id, revision=revision, phase=phase, note=note, result=result)
        except ValidationError as exc:
            raise HTTPException(422, "Isi catatan laporan dalam 1–2.000 karakter.") from exc
        raw = photo.file.read(MAX_BYTES + 1) if photo else None
        digest = signature(payload, raw)
        existing = find_retry(db, task_id, user, payload, digest)
        if existing:
            return existing
        is_current_officer(task, latest, user)
        require_revision(latest, payload)
        action_phase = bool(latest and latest.action_assignee_id)
        if (latest and latest.status not in OPEN_STATES) or action_phase != (phase == "ACTION"):
            raise HTTPException(409, "Tahap ini tidak menerima laporan.")
        if not action_phase and result not in RESULTS[task.kind]:
            raise HTTPException(422, "Pilih hasil pengecekan yang sesuai.")
        if action_phase and result is not None:
            raise HTTPException(422, "Isi hasil tindakan dalam catatan laporan.")
        if raw is None and (action_phase or (task.kind == "FIELD_CHECK" and result == "CONFIRMED")):
            raise HTTPException(422, "Lampirkan foto bukti untuk laporan ini.")
        storage = EvidenceStorage(hosted and os.getenv("VERCEL") == "1")
        key = None
        if raw is not None:
            image = sanitize_photo(raw)
            key = str(uuid4())
            storage.put(key, image)
        return save(db, task, latest, user, payload, digest, action="REPORT_ACTION" if action_phase else "REPORT_RESULT",
                    status="ACTION_REVIEW" if action_phase else "REPORTED", note=payload.note, result=result,
                    blocker=latest.blocker if latest else None, evidence=key, storage=storage)

    @router.post("/{task_id}/reviews")
    def review_result(task_id: str, payload: ReviewCreate, user=Depends(require_roles(UserRole.ADMIN)), db=Depends(get_db)):
        task, latest = load_task(db, task_id, user)
        digest = signature(payload)
        existing = find_retry(db, task_id, user, payload, digest)
        if existing:
            return existing
        require_revision(latest, payload)
        if not latest or latest.status not in {"REPORTED", "ACTION_REVIEW"}:
            raise HTTPException(409, "Tidak ada laporan yang sedang menunggu tinjauan.")
        is_action = latest.status == "ACTION_REVIEW"
        if payload.decision != "APPROVE" and not payload.note:
            raise HTTPException(422, "Isi alasan keputusan.")
        if payload.decision == "RETURN":
            state = "IN_PROGRESS"
            default = ""
        elif payload.decision == "CLOSE":
            if is_action or latest.result == "CONFIRMED":
                raise HTTPException(422, "Penutupan tanpa tindakan hanya untuk temuan yang tidak terkonfirmasi.")
            state = "CLOSED_NO_ACTION"
            default = ""
        elif is_action:
            state = "APPROVED"
            default = "Hasil tindakan disetujui."
        else:
            if latest.result != "CONFIRMED":
                raise HTTPException(422, "Pilih cek ulang atau tutup tanpa tindakan dengan alasan.")
            if task.kind == "FIELD_CHECK" and not latest.evidence_key:
                raise HTTPException(422, "Minta petugas melengkapi foto sebelum menyetujui.")
            state = "AWAITING_DISPATCH"
            default = "Hasil pengecekan disetujui."
        return save(db, task, latest, user, payload, digest, action=payload.decision, status=state,
                    note=payload.note or default, blocker=latest.blocker if state == "IN_PROGRESS" else None)

    @router.post("/{task_id}/dispatch")
    def dispatch(task_id: str, payload: DispatchCreate, user=Depends(require_roles(UserRole.ADMIN)), db=Depends(get_db)):
        task, latest = load_task(db, task_id, user)
        digest = signature(payload)
        existing = find_retry(db, task_id, user, payload, digest)
        if existing:
            return existing
        require_revision(latest, payload)
        if not latest or latest.status != "AWAITING_DISPATCH":
            raise HTTPException(409, "Setujui pengecekan sebelum menugaskan tindakan.")
        if payload.due_at <= utcnow():
            raise HTTPException(422, "Tenggat harus setelah waktu saat ini.")
        active = db.execute(update(StaffAccount).where(
            StaffAccount.id == payload.assignee_id, StaffAccount.role == UserRole.FIELD_OFFICER,
            StaffAccount.active.is_(True)
        ).values(active=True))
        if active.rowcount != 1:
            raise HTTPException(422, "Pilih akun Petugas aktif.")
        officer = db.get(StaffAccount, payload.assignee_id)
        return save(db, task, latest, user, payload, digest, action="DISPATCH", status="ASSIGNED",
                    note=f"Tindakan ditugaskan kepada {officer.name}. {payload.instructions}", officer=officer)

    @router.get("/{task_id}/evidence/{revision}")
    def get_evidence(task_id: str, revision: int, user=Depends(require_roles(UserRole.ADMIN, UserRole.FIELD_OFFICER)),
                     db=Depends(get_db)):
        load_task(db, task_id, user)
        event = db.scalar(journal(task_id).where(FindingAssignmentUpdate.revision == revision))
        if not event or not event.evidence_key:
            raise HTTPException(404, "Foto tidak ditemukan.")
        data = EvidenceStorage(hosted and os.getenv("VERCEL") == "1").get(event.evidence_key)
        return Response(data, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})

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
