from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.assignments import live_ref, lock_signal
from app.auth import CurrentUser
from app.database.models import (
    ComplaintCase,
    DeskReview,
    FieldVerification,
    FindingEvent,
    FindingAssignment,
    ModelPrediction,
    RawSignal,
    StaffAccount,
)
from app.domain import DeskReviewDecision, FieldTaskStatus, UserRole, VerificationStatus, WorkflowStatus
from app.modules.findings.schemas import DeskReviewRequest, FieldAssignmentRequest
from app.modules.intelligence.taxonomy import TaxonomyRegistry
from app.presentation import CATEGORY_LABELS, FINDING_STATUS_LABELS, category_label, indonesia_time, urgency_label, workflow_label


URGENCY_WEIGHT = {"critical": 4, "high": 3, "medium": 2, "low": 1}


def _json_list(value: str | None) -> list:
    try:
        loaded = json.loads(value or "[]")
        return loaded if isinstance(loaded, list) else []
    except (TypeError, json.JSONDecodeError):
        return []


def _location_text(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        for key in ("name", "text", "location", "mention"):
            if value.get(key):
                return str(value[key]).strip()
    return None


class FindingService:
    def __init__(self, db: Session, taxonomy: TaxonomyRegistry):
        self.db = db
        self.taxonomy = taxonomy

    def _rows(self, *, search: str | None = None, urgency: str | None = None, category: str | None = None):
        query = (
            select(ModelPrediction, RawSignal, DeskReview, FieldVerification, ComplaintCase)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .outerjoin(DeskReview, DeskReview.prediction_id == ModelPrediction.id)
            .outerjoin(FieldVerification, FieldVerification.prediction_id == ModelPrediction.id)
            .outerjoin(ComplaintCase, ComplaintCase.prediction_id == ModelPrediction.id)
            .where(ModelPrediction.selected_as_candidate.is_(True))
        )
        if search:
            needle = f"%{search.strip().lower()}%"
            query = query.where(
                or_(
                    func.lower(RawSignal.raw_text).like(needle),
                    func.lower(func.coalesce(ModelPrediction.summary, "")).like(needle),
                    func.lower(func.coalesce(RawSignal.source_account, "")).like(needle),
                )
            )
        if urgency:
            query = query.where(ModelPrediction.urgency == urgency.lower())
        if category:
            query = query.where(ModelPrediction.category == category)
        return list(self.db.execute(query.order_by(ModelPrediction.created_at.desc())).all())

    def list_findings(
        self,
        *,
        page: int = 1,
        per_page: int = 20,
        search: str | None = None,
        status: str | None = None,
        urgency: str | None = None,
        category: str | None = None,
    ) -> dict:
        summaries = [self._summary(*row) for row in self._rows(search=search, urgency=urgency, category=category)]
        if status:
            summaries = [item for item in summaries if item["status_code"] == status.upper()]
        total = len(summaries)
        start = (page - 1) * per_page
        return {
            "items": summaries[start:start + per_page],
            "page": page,
            "per_page": per_page,
            "total": total,
            "pages": max(1, (total + per_page - 1) // per_page),
        }

    def detail(self, finding_id: int) -> dict:
        row = self.db.execute(
            select(ModelPrediction, RawSignal, DeskReview, FieldVerification, ComplaintCase)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .outerjoin(DeskReview, DeskReview.prediction_id == ModelPrediction.id)
            .outerjoin(FieldVerification, FieldVerification.prediction_id == ModelPrediction.id)
            .outerjoin(ComplaintCase, ComplaintCase.prediction_id == ModelPrediction.id)
            .where(ModelPrediction.id == finding_id, ModelPrediction.selected_as_candidate.is_(True))
        ).one_or_none()
        if row is None:
            raise LookupError("Finding not found")
        prediction, signal, desk, task, case = row
        summary = self._summary(prediction, signal, desk, task, case)
        locations = [_location_text(item) for item in _json_list(prediction.location_mentions_json)]
        locations = [item for item in locations if item]
        uncertainty = _json_list(prediction.uncertainty_reasons_json)
        safe_uncertainty = []
        if uncertainty or not prediction.schema_valid:
            safe_uncertainty.append("Informasi awal belum lengkap dan perlu diperiksa manusia.")
        if prediction.is_complaint is False:
            safe_uncertainty.append("Sistem belum yakin bahwa isi ini merupakan keluhan layanan kota.")
        summary.update({
            "raw_text": signal.raw_text,
            "source": {
                "account": signal.source_account or "Sumber publik",
                "published_at": signal.comment_created_at,
                "post_url": signal.post_url if (signal.post_url or "").startswith(("http://", "https://")) else None,
            },
            "initial_assessment": {
                "summary": prediction.summary or signal.raw_text[:500],
                "category": prediction.category,
                "category_label": category_label(prediction.category),
                "urgency": prediction.urgency,
                "urgency_label": urgency_label(prediction.urgency),
                "location_mentions": locations,
                "uncertainty": safe_uncertainty,
            },
            "desk_review": desk_public(desk) if desk else None,
            "field_task": field_assignment_public(task) if task else None,
            "case": case_summary_public(case) if case else None,
            "timeline": self.timeline(finding_id),
            "similar_findings": self._similar(prediction),
            "available_actions": self._available_actions(desk, task, case),
        })
        return summary

    def review(self, finding_id: int, payload: DeskReviewRequest, user: CurrentUser) -> dict:
        prediction = self.db.get(ModelPrediction, finding_id)
        if not prediction or not prediction.selected_as_candidate:
            raise LookupError("Finding not found")
        if payload.corrected_category and payload.corrected_category not in self.taxonomy.categories:
            raise ValueError("Category is not in the active taxonomy")
        if payload.corrected_urgency and payload.corrected_urgency not in self.taxonomy.urgency_levels:
            raise ValueError("Urgency is not in the active rubric")
        if payload.action == DeskReviewDecision.MERGED:
            target = self.db.get(ModelPrediction, payload.merged_into_finding_id)
            if not target or not target.selected_as_candidate or target.id == prediction.id:
                raise ValueError("Merge target is not a valid different finding")
        existing_task = self.db.scalar(select(FieldVerification).where(FieldVerification.prediction_id == finding_id))
        existing_case = self.db.scalar(select(ComplaintCase).where(ComplaintCase.prediction_id == finding_id))
        if existing_task or existing_case:
            raise ValueError("A finding with field or case activity can no longer be re-reviewed")
        desk = self.db.scalar(select(DeskReview).where(DeskReview.prediction_id == finding_id))
        new_values = (
            str(payload.action), payload.corrected_category, payload.corrected_urgency,
            payload.corrected_summary, payload.corrected_location, payload.reason,
            payload.merged_into_finding_id,
        )
        if desk:
            old_values = (
                str(desk.decision), desk.corrected_category, desk.corrected_urgency,
                desk.corrected_summary, desk.corrected_location, desk.reason,
                desk.merged_into_prediction_id,
            )
            if old_values == new_values:
                return {"desk_review": desk_public(desk), "case": None, "idempotent": True}
        else:
            desk = DeskReview(prediction_id=finding_id, reviewer_id=user.id, reviewer_name=user.name, reviewer_role=str(user.role))
            self.db.add(desk)
        desk.reviewer_id = user.id
        desk.reviewer_name = user.name
        desk.reviewer_role = str(user.role)
        desk.decision = payload.action
        desk.corrected_category = payload.corrected_category
        desk.corrected_urgency = payload.corrected_urgency
        desk.corrected_summary = payload.corrected_summary
        desk.corrected_location = payload.corrected_location
        desk.reason = payload.reason
        desk.merged_into_prediction_id = payload.merged_into_finding_id
        desk.review_duration_ms = payload.review_duration_ms
        desk.updated_at = datetime.now(timezone.utc)
        self.db.flush()
        case = None
        if payload.action == DeskReviewDecision.DESK_VERIFIED:
            case = ComplaintCase(
                signal_id=prediction.signal_id,
                prediction_id=prediction.id,
                verification_status=VerificationStatus.VERIFIED_COMPLAINT,
                verified_is_complaint=True,
                verified_category=payload.corrected_category,
                verified_urgency=payload.corrected_urgency,
                verified_summary=payload.corrected_summary,
                verified_location=payload.corrected_location,
                workflow_status=WorkflowStatus.UNASSIGNED,
                verification_method="DESK",
                verified_by=user.id,
                verified_at=datetime.now(timezone.utc),
            )
            self.db.add(case)
            self.db.flush()
        description = _review_description(payload.action, user.name)
        self._event(prediction.id, user, "DESK_REVIEW", description, {
            "decision": str(payload.action), "reason": payload.reason, "case_id": case.id if case else None,
        })
        self.db.commit()
        self.db.refresh(desk)
        if case:
            self.db.refresh(case)
        return {"desk_review": desk_public(desk), "case": case_summary_public(case) if case else None, "idempotent": False}

    def assign(self, finding_id: int, payload: FieldAssignmentRequest, user: CurrentUser) -> dict:
        desk = self.db.scalar(select(DeskReview).where(DeskReview.prediction_id == finding_id))
        if not desk or desk.decision != DeskReviewDecision.SENT_FOR_FIELD_CHECK:
            raise ValueError("The finding must first be sent for a field check")
        if payload.assigned_to and not user.development_context:
            account = self.db.get(StaffAccount, payload.assigned_to)
            if not account or not account.active or account.role != UserRole.FIELD_OFFICER:
                raise ValueError("Penugasan harus menunjuk akun petugas aktif")
        signal = self.db.scalar(select(RawSignal).join(ModelPrediction, ModelPrediction.signal_id == RawSignal.id)
                                .where(ModelPrediction.id == finding_id))
        lock_signal(self.db, signal.id)
        if self.db.scalar(select(FindingAssignment.id).where(FindingAssignment.finding_ref == live_ref(signal.signal_hash))):
            raise ValueError("Temuan ini sudah ditugaskan dari dashboard")
        task = self.db.scalar(select(FieldVerification).where(FieldVerification.prediction_id == finding_id))
        values = (payload.assigned_to, payload.assigned_team, payload.assigned_unit, payload.priority, payload.instructions)
        if task:
            if task.result or task.status in {FieldTaskStatus.COMPLETED, FieldTaskStatus.CANCELLED}:
                raise ValueError("A completed field task cannot be reassigned")
            old = (task.assigned_to, task.assigned_team, task.assigned_unit, task.priority, task.instructions)
            if old == values and _same_datetime(task.due_at, payload.due_at):
                return {"field_task": field_assignment_public(task), "idempotent": True}
        else:
            task = FieldVerification(
                prediction_id=finding_id,
                desk_review_id=desk.id,
                assigned_by=user.id,
                assigned_unit=payload.assigned_unit,
            )
            self.db.add(task)
        task.assigned_to = payload.assigned_to
        task.assigned_team = payload.assigned_team
        task.assigned_by = user.id
        task.assigned_unit = payload.assigned_unit
        task.priority = payload.priority
        task.instructions = payload.instructions
        task.due_at = payload.due_at
        task.status = FieldTaskStatus.ASSIGNED
        task.updated_at = datetime.now(timezone.utc)
        self.db.flush()
        assignee = payload.assigned_team or payload.assigned_to
        self._event(finding_id, user, "FIELD_TASK_ASSIGNED", f"{user.name} menugaskan pengecekan kepada {assignee}.", {
            "task_id": task.id, "assigned_unit": payload.assigned_unit, "due_at": payload.due_at,
        })
        self.db.commit()
        self.db.refresh(task)
        return {"field_task": field_assignment_public(task), "idempotent": False}

    def timeline(self, finding_id: int) -> list[dict]:
        events = list(self.db.scalars(
            select(FindingEvent).where(FindingEvent.prediction_id == finding_id).order_by(FindingEvent.created_at)
        ))
        if not events:
            prediction = self.db.get(ModelPrediction, finding_id)
            return [{
                "id": "created",
                "type": "FINDING_CREATED",
                "actor": "Sistem",
                "actor_role": "SYSTEM",
                "description": "Sistem menambahkan temuan untuk dinilai operator.",
                "created_at": prediction.created_at if prediction else None,
                "created_at_label": indonesia_time(prediction.created_at if prediction else None),
            }]
        return [{
            "id": event.id,
            "type": event.event_type,
            "actor": event.actor_name,
            "actor_role": event.actor_role,
            "description": event.description,
            "created_at": event.created_at,
            "created_at_label": indonesia_time(event.created_at),
        } for event in events]

    def dashboard(self) -> dict:
        items = [self._summary(*row) for row in self._rows()]
        now = datetime.now(timezone.utc)
        tasks = list(self.db.scalars(select(FieldVerification)))
        overdue = sum(
            bool(task.due_at and task.due_at.replace(tzinfo=task.due_at.tzinfo or timezone.utc) < now and task.status not in {FieldTaskStatus.COMPLETED, FieldTaskStatus.CANCELLED})
            for task in tasks
        )
        priorities = sorted(
            [item for item in items if item["status_code"] in {"NEW", "SENT_FOR_FIELD_CHECK", "ASSIGNED", "IN_PROGRESS"}],
            key=lambda item: (URGENCY_WEIGHT.get(item["urgency"] or "", 0), item["created_at"] or datetime.min.replace(tzinfo=timezone.utc)),
            reverse=True,
        )[:5]
        recent = list(self.db.scalars(select(FindingEvent).order_by(FindingEvent.created_at.desc()).limit(6)))
        return {
            "cards": [
                {"key": "new", "label": "Temuan baru", "value": sum(item["status_code"] == "NEW" for item in items)},
                {"key": "waiting", "label": "Menunggu pengecekan", "value": sum(item["status_code"] in {"SENT_FOR_FIELD_CHECK", "ASSIGNED"} for item in items)},
                {"key": "active", "label": "Tugas aktif", "value": sum(task.status == FieldTaskStatus.IN_PROGRESS for task in tasks)},
                {"key": "overdue", "label": "Lewat tenggat", "value": overdue},
            ],
            "priorities": priorities,
            "recent_activity": [{
                "id": event.id,
                "finding_id": event.prediction_id,
                "description": event.description,
                "actor": event.actor_name,
                "created_at": event.created_at,
                "created_at_label": indonesia_time(event.created_at),
            } for event in recent],
            "map_summary": self.map_points(),
        }

    def history(self, page: int, per_page: int) -> dict:
        total = self.db.scalar(select(func.count(FindingEvent.id))) or 0
        rows = list(self.db.scalars(
            select(FindingEvent).order_by(FindingEvent.created_at.desc()).offset((page - 1) * per_page).limit(per_page)
        ))
        return {
            "items": [{
                "id": event.id, "finding_id": event.prediction_id, "type": event.event_type,
                "actor": event.actor_name, "actor_role": event.actor_role,
                "description": event.description, "created_at": event.created_at,
                "created_at_label": indonesia_time(event.created_at),
            } for event in rows],
            "page": page, "per_page": per_page, "total": total,
            "pages": max(1, (total + per_page - 1) // per_page),
        }

    def map_points(self) -> dict:
        cases = list(self.db.scalars(select(ComplaintCase).where(ComplaintCase.latitude.is_not(None), ComplaintCase.longitude.is_not(None))))
        points = [{
            "case_id": case.id, "finding_id": case.prediction_id,
            "latitude": case.latitude, "longitude": case.longitude,
            "label": case.verified_location or case.verified_summary or f"Kasus {case.id}",
            "urgency": case.verified_urgency, "urgency_label": urgency_label(case.verified_urgency),
            "location_status": "Terverifikasi",
        } for case in cases]
        return {"points": points, "located": len(points), "unlocated": max(0, len(self._rows()) - len(points))}

    def _summary(self, prediction: ModelPrediction, signal: RawSignal, desk: DeskReview | None, task: FieldVerification | None, case: ComplaintCase | None) -> dict:
        status_code = _status_code(desk, task, case)
        category = (desk.corrected_category if desk else None) or prediction.category
        urgency = (desk.corrected_urgency if desk else None) or prediction.urgency
        summary = (desk.corrected_summary if desk else None) or prediction.summary or signal.raw_text
        locations = [_location_text(item) for item in _json_list(prediction.location_mentions_json)]
        location = (desk.corrected_location if desk else None) or next((item for item in locations if item), None)
        created_at = signal.comment_created_at or prediction.created_at
        return {
            "id": prediction.id,
            "reference": f"TMN-{prediction.id:05d}",
            "summary": summary[:500],
            "excerpt": signal.raw_text[:240],
            "category": category,
            "category_label": category_label(category),
            "urgency": urgency,
            "urgency_label": urgency_label(urgency),
            "location": location,
            "location_label": location or "Lokasi belum disebutkan",
            "status_code": status_code,
            "status_label": FINDING_STATUS_LABELS.get(status_code, status_code.replace("_", " ").title()),
            "created_at": created_at,
            "source_account": signal.source_account or "Sumber publik",
            "field_task_id": task.id if task else None,
            "case_id": case.id if case else None,
            "action_required": status_code in {"NEW", "SENT_FOR_FIELD_CHECK", "ASSIGNED", "IN_PROGRESS"},
        }

    def _similar(self, prediction: ModelPrediction) -> list[dict]:
        if not prediction.category:
            return []
        rows = self.db.execute(
            select(ModelPrediction, RawSignal)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .where(
                ModelPrediction.id != prediction.id,
                ModelPrediction.selected_as_candidate.is_(True),
                ModelPrediction.category == prediction.category,
            )
            .order_by(ModelPrediction.created_at.desc())
            .limit(3)
        ).all()
        return [{
            "id": item.id, "reference": f"TMN-{item.id:05d}",
            "summary": (item.summary or signal.raw_text)[:180],
            "category_label": category_label(item.category),
        } for item, signal in rows]

    @staticmethod
    def _available_actions(desk, task, case) -> list[str]:
        if case or (task and task.result):
            return []
        if task:
            return ["VIEW_FIELD_TASK"]
        if desk and desk.decision == DeskReviewDecision.SENT_FOR_FIELD_CHECK:
            return ["ASSIGN_FIELD_CHECK"]
        return ["SEND_FOR_FIELD_CHECK", "NOT_RELEVANT", "NEEDS_INFORMATION", "MONITORING", "DESK_VERIFIED"]

    def _event(self, prediction_id: int, user: CurrentUser, event_type: str, description: str, metadata: dict) -> None:
        self.db.add(FindingEvent(
            prediction_id=prediction_id,
            actor_id=user.id,
            actor_name=user.name,
            actor_role=str(user.role),
            event_type=event_type,
            description=description,
            metadata_json=json.dumps(metadata, ensure_ascii=False, default=str),
        ))


def _status_code(desk: DeskReview | None, task: FieldVerification | None, case: ComplaintCase | None) -> str:
    if case:
        return "VERIFIED_CASE"
    if task:
        if task.result:
            return str(task.result)
        return str(task.status)
    if desk:
        return str(desk.decision)
    return "NEW"


def _same_datetime(left: datetime | None, right: datetime | None) -> bool:
    if left is None or right is None:
        return left is right
    if left.tzinfo is None:
        left = left.replace(tzinfo=timezone.utc)
    if right.tzinfo is None:
        right = right.replace(tzinfo=timezone.utc)
    return left.astimezone(timezone.utc) == right.astimezone(timezone.utc)


def desk_public(desk: DeskReview) -> dict:
    return {
        "id": desk.id,
        "decision": str(desk.decision),
        "decision_label": FINDING_STATUS_LABELS.get(str(desk.decision), str(desk.decision)),
        "reviewer": desk.reviewer_name,
        "corrected_category": desk.corrected_category,
        "corrected_category_label": category_label(desk.corrected_category) if desk.corrected_category else None,
        "corrected_urgency": desk.corrected_urgency,
        "corrected_urgency_label": urgency_label(desk.corrected_urgency) if desk.corrected_urgency else None,
        "corrected_summary": desk.corrected_summary,
        "corrected_location": desk.corrected_location,
        "reason": desk.reason,
        "merged_into_finding_id": desk.merged_into_prediction_id,
        "reviewed_at": desk.updated_at,
    }


def field_assignment_public(task: FieldVerification) -> dict:
    status_code = str(task.result or task.status)
    return {
        "id": task.id,
        "assigned_to": task.assigned_to,
        "assigned_team": task.assigned_team,
        "assigned_unit": task.assigned_unit,
        "priority": task.priority,
        "instructions": task.instructions,
        "due_at": task.due_at,
        "status_code": status_code,
        "status_label": FINDING_STATUS_LABELS.get(status_code, status_code),
        "result": task.result,
        "case_id": task.case_id,
    }


def case_summary_public(case: ComplaintCase | None) -> dict | None:
    if not case:
        return None
    return {
        "id": case.id,
        "workflow_status": str(case.workflow_status),
        "workflow_status_label": workflow_label(str(case.workflow_status)),
        "verification_method": case.verification_method,
        "summary": case.verified_summary,
        "category_label": category_label(case.verified_category),
        "urgency_label": urgency_label(case.verified_urgency),
    }


def _review_description(action: DeskReviewDecision, actor_name: str) -> str:
    verbs = {
        DeskReviewDecision.SENT_FOR_FIELD_CHECK: "meneruskan temuan untuk pengecekan",
        DeskReviewDecision.NOT_RELEVANT: "menandai temuan tidak relevan",
        DeskReviewDecision.NEEDS_INFORMATION: "menandai informasi temuan belum cukup",
        DeskReviewDecision.MONITORING: "menempatkan temuan dalam pemantauan",
        DeskReviewDecision.MERGED: "menggabungkan temuan dengan temuan utama",
        DeskReviewDecision.DESK_VERIFIED: "memverifikasi temuan secara administratif",
    }
    return f"{actor_name} {verbs.get(action, 'memperbarui keputusan meja')}."
