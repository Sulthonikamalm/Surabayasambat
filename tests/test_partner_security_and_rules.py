from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain import WorkflowStatus, validate_workflow_transition
from app.modules.field_tasks.schemas import CompleteFieldTaskRequest
from app.modules.findings.schemas import DeskReviewRequest, FieldAssignmentRequest
from app.presentation import category_label, urgency_label, workflow_label


def test_partner_labels_are_indonesian() -> None:
    assert workflow_label("ASSIGNED") == "Diteruskan ke unit"
    assert urgency_label("critical") == "Kritis"
    assert category_label("Road and Transportation") == "Jalan dan transportasi"


def test_workflow_rejects_skipped_transitions() -> None:
    with pytest.raises(ValueError):
        validate_workflow_transition(WorkflowStatus.UNASSIGNED, WorkflowStatus.CLOSED)
    validate_workflow_transition(WorkflowStatus.UNASSIGNED, WorkflowStatus.ASSIGNED)


def test_assignment_requires_person_or_team() -> None:
    with pytest.raises(ValidationError):
        FieldAssignmentRequest(assigned_unit="Dinas terkait")


def test_desk_decisions_require_reasons_and_explicit_admin_evidence() -> None:
    with pytest.raises(ValidationError):
        DeskReviewRequest(action="NOT_RELEVANT")
    with pytest.raises(ValidationError):
        DeskReviewRequest(
            action="DESK_VERIFIED",
            corrected_category="Administrative Services",
            corrected_urgency="medium",
            corrected_summary="Status layanan telah diperiksa.",
        )


def test_field_result_validates_location_and_url() -> None:
    with pytest.raises(ValidationError):
        CompleteFieldTaskRequest(result="CONFIRMED", notes="Terlihat")
    with pytest.raises(ValidationError):
        CompleteFieldTaskRequest(
            result="CONFIRMED",
            notes="Terlihat",
            actual_location="Jalan Ngagel",
            location_source="DEVICE",
            evidence_url="javascript:alert(1)",
        )
    with pytest.raises(ValidationError):
        CompleteFieldTaskRequest(
            result="CONFIRMED",
            notes="Terlihat",
            actual_location="Jalan Ngagel",
            location_source="UNCERTAIN",
        )
    with pytest.raises(ValidationError):
        CompleteFieldTaskRequest(
            result="INCONCLUSIVE",
            notes="Belum pasti",
            latitude=-7.2,
        )


def test_frontend_does_not_assign_untrusted_html(project_root: Path) -> None:
    static_dir = project_root / "app" / "web" / "static"
    javascript = "\n".join(path.read_text(encoding="utf-8") for path in static_dir.rglob("*.js"))
    assert ".innerHTML =" not in javascript
    assert ".outerHTML =" not in javascript
