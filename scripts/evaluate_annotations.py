"""Compute only metrics supported by reviewed annotation rows; never invent gold labels."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.modules.evaluation.metrics import classification_metrics, evidence_validity


def _boolean(value: str) -> str:
    return "complaint" if value.strip().lower() in {"true", "1"} else "not_complaint"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="CSV exported from /api/evaluation/annotations.csv")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    with args.input.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    reviewed = [
        row for row in rows
        if row.get("selected_as_candidate", "").lower() in {"true", "1"}
        and row.get("review_status") in {"VERIFIED_COMPLAINT", "REJECTED"}
    ]
    result: dict = {
        "rows_total": len(rows),
        "reviewed_candidates": len(reviewed),
        "warning": None if reviewed else "No reviewed candidates; accuracy metrics are not computed.",
    }
    if reviewed:
        result["complaint_detection"] = classification_metrics(
            [_boolean(row["human_is_complaint"]) for row in reviewed],
            [_boolean(row["predicted_is_complaint"]) for row in reviewed],
        )
        confirmed = [row for row in reviewed if row["review_status"] == "VERIFIED_COMPLAINT"]
        for task, human, predicted in (
            ("category", "human_category", "predicted_category"),
            ("urgency", "human_urgency", "predicted_urgency"),
        ):
            valid = [row for row in confirmed if row.get(human) and row.get(predicted)]
            result[task] = classification_metrics(
                [row[human] for row in valid], [row[predicted] for row in valid]
            ) if valid else {"warning": f"No reviewed rows with both {human} and {predicted}."}
        result["evidence_validity_mean"] = sum(
            evidence_validity(row["raw_text"], json.loads(row.get("evidence_spans") or "[]")) for row in reviewed
        ) / len(reviewed)
        result["fallback_rate"] = sum(row.get("fallback_used", "").lower() in {"true", "1"} for row in reviewed) / len(reviewed)
        latencies = [int(row["latency_ms"]) for row in reviewed if row.get("latency_ms")]
        result["latency_ms_mean"] = sum(latencies) / len(latencies) if latencies else None

    content = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
    print(content, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
