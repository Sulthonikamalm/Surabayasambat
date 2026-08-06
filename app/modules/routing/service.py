from pathlib import Path

import yaml


class RoutingService:
    def __init__(self, config_dir: Path):
        payload = yaml.safe_load((config_dir / "department_routing.yaml").read_text(encoding="utf-8"))
        self.version = str(payload["version"])
        self.routes = dict(payload["routes"])

    def suggest(self, category: str | None) -> dict:
        return {
            "category": category,
            "suggested_unit": self.routes.get(category) if category else None,
            "routing_version": self.version,
            "requires_human_confirmation": True,
        }

