"""One filtered analytics source for cards, charts, map, urgent list, and table."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
import json
import math

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from app.database.models import (
    ComplaintCase,
    HumanReview,
    IngestionRun,
    ModelHealthEvent,
    ModelPrediction,
    PredictionLocation,
    RawSignal,
)
from app.domain import VerificationStatus
from app.modules.intelligence.grounding import assess_fields
from app.presentation import CATEGORY_LABELS, URGENCY_LABELS, category_label, urgency_label


WIB = timezone(timedelta(hours=7))
URGENCY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


@dataclass(frozen=True)
class DashboardFilters:
    start_date: date | None = None
    end_date: date | None = None
    category: str | None = None
    urgency: str | None = None
    search: str | None = None
    quality: str = "all"
    page: int = 1
    per_page: int = 20


class AnalyticsService:
    def __init__(self, db: Session, active_prompt_version: str | None = None):
        self.db = db
        self.active_prompt_version = active_prompt_version

    # Kept for research/legacy API compatibility; the partner dashboard uses dashboard().
    def summary(self) -> dict:
        return {
            "raw_signals": self.db.scalar(select(func.count(RawSignal.id))) or 0,
            "predictions": self.db.scalar(select(func.count(ModelPrediction.id))) or 0,
            "review_queue": self.db.scalar(
                select(func.count(ModelPrediction.id))
                .outerjoin(HumanReview, HumanReview.prediction_id == ModelPrediction.id)
                .where(
                    HumanReview.id.is_(None),
                    ModelPrediction.selected_as_candidate.is_(True),
                    ModelPrediction.needs_human_review.is_(True),
                )
            ) or 0,
            "verified_complaints": self.db.scalar(
                select(func.count(ComplaintCase.id)).where(
                    ComplaintCase.verification_status == VerificationStatus.VERIFIED_COMPLAINT
                )
            ) or 0,
            "fallback_predictions": self.db.scalar(
                select(func.count(ModelPrediction.id)).where(ModelPrediction.fallback_used.is_(True))
            ) or 0,
        }

    def model_health(self) -> dict:
        latest = self.db.scalars(
            select(ModelHealthEvent).order_by(ModelHealthEvent.created_at.desc()).limit(50)
        ).all()
        latencies = [event.latency_ms for event in latest if event.latency_ms is not None]
        return {
            "events": len(latest),
            "fallbacks": sum(event.fallback_triggered for event in latest),
            "failures": sum(event.event_type == "inference_failure" for event in latest),
            "average_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
        }

    def dashboard(self, filters: DashboardFilters) -> dict:
        serialized_by_prediction: dict[int, dict] = {}

        def serialize_rows(rows) -> list[dict]:
            result: list[dict] = []
            for row in rows:
                prediction_id = row[0].id
                item = serialized_by_prediction.get(prediction_id)
                if item is None:
                    item = self._serialize_problem(*row)
                    serialized_by_prediction[prediction_id] = item
                result.append(item)
            return result

        rows = self._problem_rows(filters)
        items = serialize_rows(rows)

        # Category cards are faceted navigation. Ignore only the active category
        # while retaining time, urgency, search, and quality filters; otherwise
        # selecting one category makes every sibling card misleadingly become 0.
        category_facet_filters = replace(filters, category=None, page=1, per_page=100)
        facet_items = serialize_rows(self._problem_rows(category_facet_filters))
        all_category_facet_items = serialize_rows(
            self._problem_rows(replace(category_facet_filters, quality="all"))
        )
        # Quality is a separate facet. Ignore only the quality selection here,
        # preserving an active category so the "hidden old results" notice is
        # about the user's current slice rather than the entire database.
        all_quality_facet_items = serialize_rows(
            self._problem_rows(replace(filters, quality="all", page=1, per_page=100))
        )

        total = len(items)
        located = sum(item["location"]["status"] == "RESOLVED" for item in items)
        urgency_counts = Counter(item["urgency"] for item in items if item["urgency"])
        category_counts = Counter(item["category"] for item in facet_items if item["category"])
        quality_counts = Counter(item["analysis"]["quality_state"] for item in items)
        available_quality_counts = Counter(
            item["analysis"]["quality_state"] for item in all_quality_facet_items
        )
        category_quality_counts: dict[str, Counter] = defaultdict(Counter)
        for item in all_category_facet_items:
            if item["category"]:
                category_quality_counts[item["category"]][item["analysis"]["quality_state"]] += 1

        timeline_map: dict[str, dict] = {}
        for item in items:
            local_date = _local_date(item["timestamp"])
            if local_date is None:
                continue
            key = local_date.isoformat()
            bucket = timeline_map.setdefault(
                key,
                {"date": key, "total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0, "analyzed": 0},
            )
            bucket["total"] += 1
            bucket["analyzed"] += 1
            urgency = item["urgency"]
            if urgency in URGENCY_ORDER:
                bucket[urgency] += 1

        region_counts = Counter(
            _region_name(item["location"], item["location_mentions"])
            for item in items
            if _region_name(item["location"], item["location_mentions"])
        )
        urgent_items = sorted(
            (item for item in items if item["urgency"] in {"critical", "high"}),
            key=lambda item: (URGENCY_ORDER.get(item["urgency"], 9), _sort_timestamp(item["timestamp"])),
        )[:12]
        map_points = [item for item in items if item["location"]["status"] == "RESOLVED"]
        unique_location_count = len({
            (round(float(item["location"]["latitude"]), 5), round(float(item["location"]["longitude"]), 5))
            for item in map_points
            if item["location"]["latitude"] is not None and item["location"]["longitude"] is not None
        })
        location_status_counts = Counter(item["location"]["status"] for item in items)
        no_location_mention = sum(not item["location_mentions"] for item in items)
        unique_posts = len({item["post_url"] for item in items if item["post_url"]})

        start = (filters.page - 1) * filters.per_page
        table_items = items[start:start + filters.per_page]
        analyzed_count = self._analyzed_count(filters)
        strongly_grounded_count = sum(
            item["analysis"]["quality_state"] == "SAHABAT_VALID"
            and item["analysis"]["grounding"]["label"] == "strong"
            for item in items
        )
        return {
            "filters": {
                "start_date": filters.start_date.isoformat() if filters.start_date else None,
                "end_date": filters.end_date.isoformat() if filters.end_date else None,
                "category": filters.category,
                "urgency": filters.urgency,
                "search": filters.search,
                "quality": filters.quality,
            },
            "metrics": {
                "total_problems": total,
                "urgent": urgency_counts["critical"] + urgency_counts["high"],
                "critical": urgency_counts["critical"],
                "high": urgency_counts["high"],
                "medium": urgency_counts["medium"],
                "low": urgency_counts["low"],
                "analyzed_comments": analyzed_count,
                # Keep trusted_ai_problems for compatibility, but make it mean
                # what its name claims: current primary output with strong
                # deterministic source grounding. Schema/prompt currency alone
                # is exposed separately and is not an accuracy assertion.
                "trusted_ai_problems": strongly_grounded_count,
                "strongly_grounded_ai_problems": strongly_grounded_count,
                "current_ai_problems": quality_counts["SAHABAT_VALID"],
                "outdated_ai_problems": quality_counts["AI_OUTDATED"],
                "legacy_unverified_problems": quality_counts["HASIL_LAMA"],
                "fallback_review_problems": quality_counts["FALLBACK_PERLU_DIPERIKSA"],
                "located": located,
                "unlocated": total - located,
                "unique_locations": unique_location_count,
                "unique_posts": unique_posts,
                "location_coverage_percent": round((located / total) * 100, 1) if total else 0.0,
            },
            "category_distribution": [
                {
                    "key": key,
                    "label": label,
                    "count": category_counts[key],
                    "current_ai_count": category_quality_counts[key]["SAHABAT_VALID"],
                    "outdated_ai_count": category_quality_counts[key]["AI_OUTDATED"],
                    "legacy_count": category_quality_counts[key]["HASIL_LAMA"],
                    "fallback_count": category_quality_counts[key]["FALLBACK_PERLU_DIPERIKSA"],
                    "all_count": sum(category_quality_counts[key].values()),
                }
                for key, label in CATEGORY_LABELS.items()
            ],
            "urgency_distribution": [
                {"key": key, "label": label, "count": urgency_counts[key]}
                for key, label in URGENCY_LABELS.items()
            ],
            "timeline": [timeline_map[key] for key in sorted(timeline_map)],
            "regions": [{"name": name, "count": count} for name, count in region_counts.most_common(10)],
            "acquisition_activity": self._acquisition_activity(filters),
            "analysis_activity": self._analysis_activity(filters),
            "available_quality_counts": {
                "current": available_quality_counts["SAHABAT_VALID"],
                "outdated": available_quality_counts["AI_OUTDATED"],
                "legacy": available_quality_counts["HASIL_LAMA"],
                "fallback": available_quality_counts["FALLBACK_PERLU_DIPERIKSA"],
            },
            "location_funnel": {
                "no_mention": no_location_mention,
                "not_found": location_status_counts["NOT_FOUND"],
                "no_mention_status": location_status_counts["NO_MENTION"],
                "area_only": location_status_counts["AREA_ONLY"],
                "approximate_street": location_status_counts["APPROXIMATE_STREET"],
                "ambiguous": location_status_counts["AMBIGUOUS"],
                "geocoder_error": location_status_counts["GEOCODER_ERROR"],
                "resolved_records": located,
                "unique_locations": unique_location_count,
            },
            "dataset_range": self._dataset_range(),
            "filter_options": {
                "categories": [{"key": key, "label": label} for key, label in CATEGORY_LABELS.items()],
                "quality": ["current", "all", "legacy", "outdated", "fallback"],
            },
            "urgent_items": urgent_items,
            "map_points": map_points,
            "table": {
                "items": table_items,
                "page": filters.page,
                "per_page": filters.per_page,
                "total": total,
                "pages": max(1, math.ceil(total / filters.per_page)),
            },
        }

    def problem(self, prediction_id: int) -> dict | None:
        filters = DashboardFilters(search=None, page=1, per_page=1)
        latest = self._latest_prediction_subquery()
        row = self.db.execute(
            select(ModelPrediction, RawSignal, PredictionLocation)
            .join(latest, ModelPrediction.id == latest.c.prediction_id)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
            .where(ModelPrediction.id == prediction_id, ModelPrediction.is_complaint.is_(True))
        ).first()
        return self._serialize_problem(*row) if row else None

    def _problem_rows(self, filters: DashboardFilters):
        latest = self._latest_prediction_subquery()
        timestamp = func.coalesce(RawSignal.comment_created_at, RawSignal.created_at)
        query = (
            select(ModelPrediction, RawSignal, PredictionLocation)
            .join(latest, ModelPrediction.id == latest.c.prediction_id)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
            .where(ModelPrediction.is_complaint.is_(True))
        )
        query = self._apply_common_filters(query, timestamp, filters)
        return self.db.execute(
            query.order_by(timestamp.desc(), ModelPrediction.id.desc())
        ).all()

    @staticmethod
    def _latest_prediction_subquery():
        return (
            select(
                ModelPrediction.signal_id.label("signal_id"),
                func.max(ModelPrediction.id).label("prediction_id"),
            )
            .where(ModelPrediction.selected_as_candidate.is_(True))
            .group_by(ModelPrediction.signal_id)
            .subquery()
        )

    def _apply_common_filters(self, query, timestamp, filters: DashboardFilters):
        start_utc, end_utc = _utc_bounds(filters.start_date, filters.end_date)
        if start_utc is not None:
            query = query.where(timestamp >= start_utc)
        if end_utc is not None:
            query = query.where(timestamp < end_utc)
        return self._apply_dimension_filters(query, filters)

    def _apply_dimension_filters(self, query, filters: DashboardFilters):
        """Apply all dashboard dimensions except their event-time column."""
        if filters.category:
            query = query.where(ModelPrediction.category == filters.category)
        if filters.urgency:
            query = query.where(ModelPrediction.urgency == filters.urgency.casefold())
        if filters.search and filters.search.strip():
            pattern = f"%{filters.search.strip()}%"
            query = query.where(or_(
                RawSignal.raw_text.ilike(pattern),
                RawSignal.source_account.ilike(pattern),
                ModelPrediction.summary.ilike(pattern),
                ModelPrediction.location_mentions_json.ilike(pattern),
                PredictionLocation.display_name.ilike(pattern),
            ))
        quality_condition = _quality_condition(filters.quality, self.active_prompt_version)
        if quality_condition is not None:
            query = query.where(quality_condition)
        return query

    def _analyzed_count(self, filters: DashboardFilters) -> int:
        """Count ALL comments that have been through AI processing."""
        timestamp = func.coalesce(RawSignal.comment_created_at, RawSignal.created_at)
        query = (
            select(func.count(func.distinct(RawSignal.id)))
            .select_from(RawSignal)
            .join(ModelPrediction, ModelPrediction.signal_id == RawSignal.id)
        )
        start_utc, end_utc = _utc_bounds(filters.start_date, filters.end_date)
        if start_utc is not None:
            query = query.where(timestamp >= start_utc)
        if end_utc is not None:
            query = query.where(timestamp < end_utc)
        return int(self.db.scalar(query) or 0)

    def _analysis_activity(self, filters: DashboardFilters) -> list[dict]:
        """Count inference completion by prediction time, not comment time."""
        latest = self._latest_prediction_subquery()
        query = (
            select(ModelPrediction, RawSignal, PredictionLocation)
            .join(latest, ModelPrediction.id == latest.c.prediction_id)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        )
        start_utc, end_utc = _utc_bounds(filters.start_date, filters.end_date)
        if start_utc is not None:
            query = query.where(ModelPrediction.created_at >= start_utc)
        if end_utc is not None:
            query = query.where(ModelPrediction.created_at < end_utc)
        query = self._apply_dimension_filters(query, filters)
        counts: Counter[str] = Counter()
        for prediction, _signal, _location in self.db.execute(query):
            local = _local_date(prediction.created_at)
            if local is not None:
                counts[local.isoformat()] += 1
        return [{"date": key, "count": counts[key]} for key in sorted(counts)]

    def _dataset_range(self) -> dict[str, str | None]:
        timestamp = func.coalesce(RawSignal.comment_created_at, RawSignal.created_at)
        minimum, maximum = self.db.execute(select(func.min(timestamp), func.max(timestamp))).one()
        start = _local_date(minimum)
        end = _local_date(maximum)
        return {
            "start_date": start.isoformat() if start else None,
            "end_date": end.isoformat() if end else None,
        }

    def _acquisition_activity(self, filters: DashboardFilters) -> list[dict]:
        query = select(IngestionRun).order_by(IngestionRun.started_at)
        start_utc, end_utc = _utc_bounds(filters.start_date, filters.end_date)
        if start_utc is not None:
            query = query.where(IngestionRun.started_at >= start_utc)
        if end_utc is not None:
            query = query.where(IngestionRun.started_at < end_utc)
        buckets: dict[str, dict] = {}
        for run in self.db.scalars(query):
            local = _local_date(run.started_at)
            if local is None:
                continue
            key = local.isoformat()
            bucket = buckets.setdefault(key, {"date": key, "runs": 0, "posts": 0, "comments": 0, "api_calls": 0})
            bucket["runs"] += 1
            bucket["posts"] += int(run.discovered_count or 0)
            bucket["comments"] += int(run.comment_count or run.inserted_count or 0)
            bucket["api_calls"] += int(run.external_request_count or 0)
        return [buckets[key] for key in sorted(buckets)]

    def _serialize_problem(
        self,
        prediction: ModelPrediction,
        signal: RawSignal,
        location: PredictionLocation | None,
    ) -> dict:
        mentions = _json_list(prediction.location_mentions_json)
        evidence = _json_list(prediction.evidence_spans_json)
        grounding = assess_fields(
            raw_text=signal.raw_text,
            is_complaint=prediction.is_complaint,
            category=prediction.category,
            urgency=prediction.urgency,
            summary=prediction.summary,
            evidence_spans=(span for span in evidence if isinstance(span, str)),
            location_mentions=(mention for mention in mentions if isinstance(mention, dict)),
            schema_valid=prediction.schema_valid,
            fallback_used=prediction.fallback_used,
            provider=prediction.model_provider,
        )
        timestamp = signal.comment_created_at or signal.created_at
        location_payload = {
            "status": location.status if location else "NOT_FOUND",
            "raw_text": location.raw_location_text if location else next((m.get("text") for m in mentions if isinstance(m, dict)), None),
            "normalized_text": location.normalized_location_text if location else None,
            "display_name": location.display_name if location else None,
            "latitude": location.latitude if location and location.status == "RESOLVED" else None,
            "longitude": location.longitude if location and location.status == "RESOLVED" else None,
            "confidence": location.confidence if location else None,
            "provider": location.provider if location else None,
            "match_type": location.match_type if location else None,
            "administrative_boundary": location.administrative_boundary if location else None,
        }
        return {
            "id": prediction.id,
            "prediction_id": prediction.id,
            "signal_id": signal.id,
            "assignment_ref": "live:" + signal.signal_hash,
            "timestamp": timestamp.isoformat() if timestamp else None,
            "comment_created_at": signal.comment_created_at.isoformat() if signal.comment_created_at else None,
            "source_account": signal.source_account,
            "post_url": signal.post_url,
            "raw_text": signal.raw_text,
            "summary": prediction.summary,
            "category": prediction.category,
            "category_label": category_label(prediction.category),
            "urgency": prediction.urgency,
            "urgency_label": urgency_label(prediction.urgency),
            "evidence_spans": evidence,
            "location_mentions": mentions,
            "location": location_payload,
            "is_baseline": signal.is_baseline,
            "analysis": {
                "provider": prediction.model_provider,
                "fallback_used": prediction.fallback_used,
                "schema_valid": prediction.schema_valid,
                "prompt_version": prediction.prompt_version,
                "quality_state": _prediction_quality(prediction, self.active_prompt_version),
                "grounding": grounding.as_dict(),
                "created_at": prediction.created_at.isoformat() if prediction.created_at else None,
            },
        }


def _json_list(value: str | None) -> list:
    try:
        parsed = json.loads(value or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _prediction_quality(prediction: ModelPrediction, active_prompt_version: str | None = None) -> str:
    if (
        not prediction.schema_valid
        or (prediction.model_provider or "").casefold().startswith("legacy")
        or (prediction.prompt_version or "").casefold().startswith("legacy")
    ):
        return "HASIL_LAMA"
    if prediction.fallback_used:
        return "FALLBACK_PERLU_DIPERIKSA"
    if active_prompt_version and prediction.prompt_version != active_prompt_version:
        return "AI_OUTDATED"
    return "SAHABAT_VALID"


def _quality_condition(quality: str | None, active_prompt_version: str | None):
    mode = (quality or "all").casefold()
    provider = func.lower(ModelPrediction.model_provider)
    prompt = func.lower(ModelPrediction.prompt_version)
    legacy = or_(
        ModelPrediction.schema_valid.is_(False),
        provider.like("legacy%"),
        prompt.like("legacy%"),
    )
    modern_primary = and_(
        ModelPrediction.schema_valid.is_(True),
        ModelPrediction.fallback_used.is_(False),
        ~provider.like("legacy%"),
        ~prompt.like("legacy%"),
    )
    if mode == "all":
        return None
    if mode in {"current", "trusted"}:
        return and_(
            modern_primary,
            ModelPrediction.prompt_version == active_prompt_version,
        ) if active_prompt_version else modern_primary
    if mode == "outdated":
        return and_(
            modern_primary,
            ModelPrediction.prompt_version != active_prompt_version,
        ) if active_prompt_version else False
    if mode == "legacy":
        return legacy
    if mode == "fallback":
        return and_(
            ModelPrediction.schema_valid.is_(True),
            ModelPrediction.fallback_used.is_(True),
            ~provider.like("legacy%"),
            ~prompt.like("legacy%"),
        )
    raise ValueError(f"Unknown analytics quality filter: {quality}")


def _utc_bounds(start: date | None, end: date | None) -> tuple[datetime | None, datetime | None]:
    start_utc = datetime.combine(start, time.min, WIB).astimezone(timezone.utc).replace(tzinfo=None) if start else None
    end_utc = (
        datetime.combine(end + timedelta(days=1), time.min, WIB).astimezone(timezone.utc).replace(tzinfo=None)
        if end else None
    )
    return start_utc, end_utc


def _local_date(value: str | datetime | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(WIB).date()


def _sort_timestamp(value: str | None) -> float:
    if not value:
        return 0
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return -parsed.timestamp()
    except ValueError:
        return 0


def _region_name(location: dict, mentions: list) -> str | None:
    if location.get("display_name"):
        return str(location["display_name"]).split(",", 1)[0]
    for mention in mentions:
        if isinstance(mention, dict) and mention.get("text"):
            return str(mention["text"])
    return None
