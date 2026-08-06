from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from app.modules.intelligence.schemas import ComplaintPrediction


@dataclass(frozen=True)
class TaxonomyRegistry:
    version: str
    categories: frozenset[str]
    urgency_levels: frozenset[str]

    @classmethod
    def load(cls, config_dir: Path) -> "TaxonomyRegistry":
        taxonomy = yaml.safe_load((config_dir / "taxonomy.yaml").read_text(encoding="utf-8"))
        urgency = yaml.safe_load((config_dir / "urgency.yaml").read_text(encoding="utf-8"))
        return cls(
            version=str(taxonomy["version"]),
            categories=frozenset(str(item) for item in taxonomy["categories"]),
            urgency_levels=frozenset(str(item) for item in urgency["levels"].keys()),
        )

    def validate(self, prediction: ComplaintPrediction, raw_text: str) -> None:
        if prediction.category is not None and prediction.category not in self.categories:
            raise ValueError(f"Category is not in active taxonomy: {prediction.category}")
        if prediction.urgency is not None and prediction.urgency not in self.urgency_levels:
            raise ValueError(f"Urgency is not in active rubric: {prediction.urgency}")
        folded = raw_text.casefold()
        for span in prediction.evidence_spans:
            if span.casefold() not in folded:
                raise ValueError(f"Evidence span does not occur in raw text: {span!r}")
        for mention in prediction.location_mentions:
            if mention.text.casefold() not in folded:
                raise ValueError(f"Location mention does not occur in raw text: {mention.text!r}")
            if mention.evidence_span.casefold() not in folded:
                raise ValueError("Location evidence does not occur in raw text")

