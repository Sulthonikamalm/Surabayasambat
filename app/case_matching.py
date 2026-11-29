"""Suggest case links and preserve human decisions about recurring findings."""

import json
from datetime import datetime, timedelta
from math import asin, cos, isfinite, radians, sin, sqrt
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.assignments import (AssignmentCreate, as_utc, context, create_assignment_record,
                             legacy_rows, lock_signal, new_rows)
from app.auth import require_roles
from app.database.models import (CaseEvent, CaseMatchLink, CaseOfficialTicket, ComplaintCase, FieldVerification,
                                 FindingAssignment, FindingAssignmentUpdate, ModelPrediction, PredictionLocation,
                                 RawSignal, utcnow)
from app.database.session import get_db
from app.domain import UserRole, VerificationStatus
from app.modules.analytics.service import AnalyticsService
from app.modules.geospatial.service import normalize_location_text

POINT_TYPES = {"address", "house", "house_number", "building", "entrance", "point", "landmark", "monument",
               "school", "hospital", "bridge", "clinic", "marketplace", "place_of_worship", "station", "field_pin"}
TIME_WINDOW = timedelta(days=90)
NORMAL_RADIUS = 150
RECURRENCE_RADIUS = 30
READERS = (UserRole.ADMIN, UserRole.OPERATOR)
Ref = Annotated[str, StringConstraints(pattern=r"^(live|snapshot):[a-f0-9]{64}$")]
CaseRef = Annotated[str, StringConstraints(pattern=r"^(assignment:[a-f0-9-]{36}|case:[0-9]{1,16})$")]


class LinkRequest(BaseModel):
    case_ref: CaseRef


class TicketRequest(LinkRequest):
    number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class RecurrenceRequest(LinkRequest):
    decision: Literal["RECHECK", "DISMISSED"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    assignment: AssignmentCreate | None = None


def instant(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return as_utc(value) if isinstance(value, datetime) else None


def named_location(location):
    return (normalize_location_text(location.get("normalized_text") or location.get("raw_text") or
                                    location.get("display_name") or "") or "").casefold()


def precision_point(location):
    lat, lon = location.get("latitude"), location.get("longitude")
    if (location.get("status") != "RESOLVED" or (location.get("match_type") or "").casefold() not in POINT_TYPES or
            not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or
            not isfinite(lat) or not isfinite(lon) or abs(lat) > 90 or abs(lon) > 180):
        return None
    return lat, lon


def distance(a, b):
    lat1, lon1 = map(radians, a)
    lat2, lon2 = map(radians, b)
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * asin(sqrt(min(1, h)))


def compare(item, case):
    if not item.get("category") or item["category"] != case["category"]:
        return None
    first, second = item.get("location") or {}, case["location"]
    a, b = precision_point(first), precision_point(second)
    metres = distance(a, b) if a and b else None
    same_name = (named_location(first) and named_location(first) == named_location(second) and
                 first.get("administrative_boundary") and
                 first["administrative_boundary"].strip().casefold() == (second.get("administrative_boundary") or "").strip().casefold())
    precise_match = metres is not None and metres <= NORMAL_RADIUS
    if not precise_match and (metres is not None or not same_name):
        return None
    comment_time = instant(item.get("comment_created_at"))
    published = comment_time or instant(item.get("timestamp"))
    reported = case["reported_at"]
    gap = abs(published - reported) if published and reported else None
    recurrence = bool(case["closed_at"] and comment_time and comment_time > case["closed_at"] and
                      metres is not None and metres <= RECURRENCE_RADIUS)
    if not recurrence and (gap is None or gap > TIME_WINDOW):
        return None
    reasons = ["Kategori sama"]
    reasons.append(f"Jarak titik {metres:.0f} m" if precise_match else "Nama lokasi dan wilayah sama")
    if gap is not None:
        reasons.append(f"Selisih {gap.days} hari dari laporan awal")
    if not comment_time:
        reasons.append("Waktu terbit asli belum diketahui")
    if recurrence:
        reasons.append("Komentar terbit setelah kasus ditutup")
    return {"distance_m": round(metres, 1) if precise_match else None, "location_review": not precise_match,
            "time_gap_seconds": gap.total_seconds() if gap is not None else None,
            "recurrence": recurrence, "reasons": reasons}


def live_source(db, finding_ref):
    signal = db.scalar(select(RawSignal).where(RawSignal.signal_hash == finding_ref.removeprefix("live:")))
    if signal is None:
        return None
    prediction = db.scalar(select(ModelPrediction.id).where(ModelPrediction.signal_id == signal.id,
                           ModelPrediction.selected_as_candidate.is_(True)).order_by(ModelPrediction.id.desc()).limit(1))
    return AnalyticsService(db).problem(prediction) if prediction is not None else None


def source_from_context(task):
    data = json.loads(task.context_json)
    return {"category": data.get("category_key"), "location": data.get("match_location"),
            "timestamp": data.get("source_at"), "comment_created_at": data.get("comment_created_at")}


def assignment_cases(db, source, *, closed_only=False):
    eligible = (FindingAssignmentUpdate.status == "APPROVED") if closed_only else (
        (FindingAssignmentUpdate.status == "AWAITING_DISPATCH") |
        FindingAssignmentUpdate.action_assignee_id.is_not(None)
    )
    for task, _, latest in db.execute(new_rows().where(eligible)):
        stored = source_from_context(task)
        if not stored["category"] or not stored["location"]:
            stored = source(db, task.finding_ref) or stored
        yield {"case_ref": f"assignment:{task.id}", "source_ref": task.finding_ref,
               "summary": json.loads(task.context_json)["summary"], "status": latest.status,
               "category": stored.get("category"), "location": stored.get("location") or {},
               "reported_at": instant(stored.get("comment_created_at") or stored.get("timestamp")),
               "closed_at": as_utc(latest.created_at) if latest.status == "APPROVED" else None}


def legacy_cases(db, category, *, closed_only=False):
    query = (select(ComplaintCase, RawSignal, PredictionLocation, FieldVerification)
                      .join(RawSignal, RawSignal.id == ComplaintCase.signal_id)
                      .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ComplaintCase.prediction_id)
                      .outerjoin(FieldVerification, FieldVerification.case_id == ComplaintCase.id)
                      .where(ComplaintCase.verification_status == VerificationStatus.VERIFIED_COMPLAINT,
                             ComplaintCase.verified_category == category))
    if closed_only:
        query = query.where(ComplaintCase.workflow_status == "CLOSED")
    for case, signal, location, field in db.execute(query):
        closed_at = None
        if case.workflow_status == "CLOSED":
            transitions = db.scalars(select(CaseEvent).where(
                CaseEvent.case_id == case.id, CaseEvent.event_type == "WORKFLOW_TRANSITION"
            ).order_by(CaseEvent.id.desc()))
            closed_at = next((as_utc(event.created_at) for event in transitions
                              if json.loads(event.new_state or "{}").get("workflow_status") == "CLOSED"), None)
        field_pin = (case.location_provider or "").upper() in {"PIN", "DEVICE"}
        data = {"display_name": case.verified_location, "raw_text": case.verified_location,
                "administrative_boundary": case.administrative_boundary or (location.administrative_boundary if location else None),
                "latitude": case.latitude, "longitude": case.longitude,
                "status": "RESOLVED" if field_pin else (location.status if location else None),
                "match_type": "field_pin" if field_pin else (location.match_type if location and
                    (case.latitude, case.longitude) == (location.latitude, location.longitude) else None)}
        yield {"case_ref": f"case:{case.id}", "source_ref": "live:" + signal.signal_hash,
               "summary": case.verified_summary or "Kasus terverifikasi", "status": case.workflow_status,
               "category": case.verified_category, "location": data,
               "reported_at": as_utc(signal.comment_created_at or signal.created_at),
               "closed_at": closed_at, "legacy_evidence_url": field.evidence_url if field else None}


def flag_recurrences(db, items, snapshot_lookup=None):
    plausible = [item for item in items if item.get("assignment_ref") and
                 precision_point(item.get("location") or {}) and instant(item.get("comment_created_at"))]
    if not plausible:
        return
    cases = [case for case in assignment_cases(
        db, lambda session, ref: snapshot_lookup(ref) if snapshot_lookup else live_source(session, ref), closed_only=True
    ) if case["closed_at"] is not None]
    if snapshot_lookup is None:
        for category in {item.get("category") for item in plausible} - {None}:
            cases.extend(case for case in legacy_cases(db, category, closed_only=True) if case["closed_at"] is not None)
    handled = {(ref, case_ref) for ref, case_ref in db.execute(
        select(CaseMatchLink.finding_ref, CaseMatchLink.case_ref).where(
            CaseMatchLink.kind == "RECURRENCE",
            CaseMatchLink.finding_ref.in_([item["assignment_ref"] for item in plausible]),
        )
    )}
    for item in plausible:
        ref = item["assignment_ref"]
        item["suspected_recurrence"] = any(
            case["source_ref"] != ref and (ref, case["case_ref"]) not in handled and
            bool((compare(item, case) or {}).get("recurrence"))
            for case in cases
        )


def evidence_for(db, case):
    if case["case_ref"].startswith("case:"):
        return ([{"label": "Bukti pengecekan lama", "url": case["legacy_evidence_url"]}]
                if case.get("legacy_evidence_url") else [])
    task_id = case["case_ref"].split(":")[1]
    query = select(FindingAssignmentUpdate).where(FindingAssignmentUpdate.assignment_id == task_id)
    approved = db.scalars(query.where(FindingAssignmentUpdate.action == "APPROVE").order_by(FindingAssignmentUpdate.revision))
    evidence = []
    for review in approved:
        report = db.scalar(query.where(FindingAssignmentUpdate.revision == review.revision - 1))
        if report and report.evidence_key:
            label = "Bukti tindakan lama" if review.phase == "ACTION" else "Bukti pengecekan lama"
            evidence.append({"label": label, "url": f"/api/assignments/{task_id}/evidence/{report.revision}"})
    return evidence


def link_public(link):
    if link is None:
        return None
    return {"decision": link.decision, "note": link.note, "assignment_ref": link.assignment_ref,
            "actor_name": link.actor_name, "created_at": as_utc(link.created_at)}


def matching_router(snapshot_lookup=None):
    router = APIRouter(prefix="/api/case-matching")
    hosted = snapshot_lookup is not None

    def source(db, ref):
        if hosted and ref.startswith("snapshot:"):
            return snapshot_lookup(ref)
        if not hosted and ref.startswith("live:"):
            return live_source(db, ref)
        return None

    def find_candidates(db, item, finding_ref, case_ref=None, recorded=None):
        cases = list(assignment_cases(db, source))
        if not hosted and item.get("category"):
            cases.extend(legacy_cases(db, item["category"]))
        for case in cases:
            if case["source_ref"] == finding_ref or (case_ref and case_ref != case["case_ref"]):
                continue
            match = compare(item, case)
            if match:
                yield case, match
            elif recorded and case["case_ref"] in recorded:
                yield case, {"distance_m": None, "time_gap_seconds": None, "location_review": True,
                             "recurrence": "RECURRENCE" in recorded[case["case_ref"]],
                             "reasons": ["Hubungan tercatat sebelumnya"]}

    def item_or_fail(db, ref):
        item = source(db, ref)
        if not item:
            raise HTTPException(404, "Temuan tidak tersedia.")
        return item

    def validate_pair(db, item, ref, case_ref):
        match = next(find_candidates(db, item, ref, case_ref), None)
        if not match:
            raise HTTPException(409, "Kasus ini sudah tidak cocok dengan temuan.")
        return match

    def find_link(db, ref, case_ref, kind):
        return db.scalar(select(CaseMatchLink).where(CaseMatchLink.finding_ref == ref,
                         CaseMatchLink.case_ref == case_ref, CaseMatchLink.kind == kind))

    def write_link(db, user, item, ref, case_ref, kind, decision, *, note=None, assignment_ref=None):
        record = CaseMatchLink(id=str(uuid4()), finding_ref=ref, case_ref=case_ref, kind=kind, decision=decision,
                               assignment_ref=assignment_ref, note=note, actor_id=user.id, actor_name=user.name,
                               comment_json=json.dumps(context(item), ensure_ascii=False))
        db.add(record)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            prior = find_link(db, ref, case_ref, kind)
            if prior and prior.decision == decision:
                return link_public(prior)
            raise HTTPException(409, "Temuan sudah diproses. Muat ulang detail untuk melihat keputusan terbaru.") from exc
        return link_public(record)

    @router.get("/{ref}")
    def match_detail(ref: Ref, db=Depends(get_db), user=Depends(require_roles(*READERS))):
        item = item_or_fail(db, ref)
        recorded = {}
        for linked_case, kind in db.execute(select(CaseMatchLink.case_ref, CaseMatchLink.kind)
                                           .where(CaseMatchLink.finding_ref == ref)):
            recorded.setdefault(linked_case, set()).add(kind)
        candidates = list(find_candidates(db, item, ref, recorded=recorded))
        candidates.sort(key=lambda pair: (
            not pair[1]["recurrence"], pair[0]["case_ref"] not in recorded, pair[1]["location_review"],
            pair[1]["distance_m"] if pair[1]["distance_m"] is not None else float("inf"),
            pair[1]["time_gap_seconds"] if pair[1]["time_gap_seconds"] is not None else float("inf"),
            pair[0]["case_ref"],
        ))
        results = []
        for case, match in candidates[:5]:
            case_ref = case["case_ref"]
            ticket = db.get(CaseOfficialTicket, case_ref)
            linked = db.scalars(select(CaseMatchLink).where(
                CaseMatchLink.case_ref == case_ref, CaseMatchLink.kind == "EVIDENCE"
            ).order_by(CaseMatchLink.created_at.desc())).all()
            recurrence = find_link(db, ref, case_ref, "RECURRENCE")
            results.append({**match, "case_ref": case_ref, "summary": case["summary"], "status": case["status"],
                            "location": case["location"].get("display_name") or case["location"].get("raw_text"),
                            "reported_at": case["reported_at"], "closed_at": case["closed_at"],
                            "official_ticket": ticket.number if ticket else None,
                            "linked": any(link.finding_ref == ref for link in linked),
                            "linked_comments": [{"text": json.loads(link.comment_json).get("source_text"), **link_public(link)}
                                                for link in linked[:10]],
                            "recurrence_decision": link_public(recurrence),
                            "evidence": evidence_for(db, case) if user.role == UserRole.ADMIN else []})
        return {"items": results, "known_time": instant(item.get("comment_created_at")) is not None,
                "precise_location": precision_point(item.get("location") or {}) is not None}

    @router.post("/{ref}/links")
    def link_evidence(ref: Ref, payload: LinkRequest, db=Depends(get_db), user=Depends(require_roles(*READERS))):
        item = item_or_fail(db, ref)
        previous = find_link(db, ref, payload.case_ref, "EVIDENCE")
        if previous:
            return link_public(previous)
        _, match = validate_pair(db, item, ref, payload.case_ref)
        if match["recurrence"]:
            raise HTTPException(409, "Indikasi muncul kembali perlu ditinjau oleh superadmin.")
        return write_link(db, user, item, ref, payload.case_ref, "EVIDENCE", "LINKED")

    @router.put("/{ref}/ticket")
    def save_ticket(ref: Ref, payload: TicketRequest, db=Depends(get_db), user=Depends(require_roles(*READERS))):
        item = item_or_fail(db, ref)
        validate_pair(db, item, ref, payload.case_ref)
        values = {"number": payload.number, "actor_id": user.id, "actor_name": user.name, "updated_at": utcnow()}
        changed = db.execute(update(CaseOfficialTicket).where(CaseOfficialTicket.case_ref == payload.case_ref).values(**values))
        if not changed.rowcount:
            db.add(CaseOfficialTicket(case_ref=payload.case_ref, **values))
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, "Nomor tiket baru saja diperbarui. Muat ulang detail.") from exc
        return {"number": payload.number}

    @router.post("/{ref}/recurrence")
    def decide(ref: Ref, payload: RecurrenceRequest, db=Depends(get_db), user=Depends(require_roles(UserRole.ADMIN))):
        item = item_or_fail(db, ref)
        if not hosted:
            signal = db.scalar(select(RawSignal).where(RawSignal.signal_hash == ref.removeprefix("live:")))
            lock_signal(db, signal.id)
        previous = find_link(db, ref, payload.case_ref, "RECURRENCE")
        if previous:
            if previous.decision == payload.decision:
                return link_public(previous)
            raise HTTPException(409, "Indikasi sudah ditinjau.")
        _, match = validate_pair(db, item, ref, payload.case_ref)
        if not match["recurrence"]:
            raise HTTPException(409, "Temuan ini tidak memenuhi syarat cek ulang.")
        if payload.decision == "DISMISSED":
            if not payload.note or payload.assignment is not None:
                raise HTTPException(422, "Isi alasan untuk mengabaikan indikasi.")
            return write_link(db, user, item, ref, payload.case_ref, "RECURRENCE", "DISMISSED", note=payload.note)
        task = db.scalar(select(FindingAssignment).where(FindingAssignment.finding_ref == ref))
        legacy_id = None
        if not task and not hosted:
            row = db.execute(legacy_rows().where(RawSignal.id == signal.id)
                             .order_by(FieldVerification.updated_at.desc(), FieldVerification.id.desc())).first()
            if row:
                legacy_id = f"legacy-{row[0].id}"
        if task and task.kind != "FIELD_CHECK":
            raise HTTPException(409, "Temuan ini sudah memiliki penugasan klarifikasi.")
        if not task and not legacy_id:
            assignment = payload.assignment
            if not assignment or assignment.finding_ref != ref or assignment.kind != "FIELD_CHECK":
                raise HTTPException(422, "Isi petugas, instruksi, dan tenggat cek ulang.")
            task, _ = create_assignment_record(db, item, assignment, user)
        return write_link(db, user, item, ref, payload.case_ref, "RECURRENCE", "RECHECK",
                          note=payload.note or None, assignment_ref=task.id if task else legacy_id)

    return router
