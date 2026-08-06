from __future__ import annotations

from collections import defaultdict


def classification_metrics(y_true: list[str], y_pred: list[str]) -> dict:
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have equal length")
    labels = sorted(set(y_true) | set(y_pred))
    per_class = {}
    f1_values = []
    for label in labels:
        tp = sum(t == label and p == label for t, p in zip(y_true, y_pred))
        fp = sum(t != label and p == label for t, p in zip(y_true, y_pred))
        fn = sum(t == label and p != label for t, p in zip(y_true, y_pred))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        f1_values.append(f1)
        per_class[label] = {"precision": precision, "recall": recall, "f1": f1, "support": sum(t == label for t in y_true)}
    return {"macro_f1": sum(f1_values) / len(f1_values) if f1_values else 0.0, "per_class": per_class}


def evidence_validity(raw_text: str, spans: list[str]) -> float:
    if not spans:
        return 1.0
    folded = raw_text.casefold()
    return sum(span.casefold() in folded for span in spans) / len(spans)

