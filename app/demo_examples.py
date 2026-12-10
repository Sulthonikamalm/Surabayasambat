"""Public presentation metadata for synthetic reports."""

from uuid import NAMESPACE_DNS, uuid5


def demo_uuid(tag: str) -> str:
    return str(uuid5(NAMESPACE_DNS, f"surabayasambat.demo.{tag}"))


_CATEGORIES_BY_TASK = {
    "task-active-01": "Road and Transportation",
    "task-active-02": "Drainage and Flooding",
    "task-done-04": "Waste and Environmental Cleanliness",
}
DEMO_SHOWCASE_IDS = tuple(demo_uuid(key) for key in _CATEGORIES_BY_TASK)
_FEATURED_CATEGORIES = dict(zip(DEMO_SHOWCASE_IDS, _CATEGORIES_BY_TASK.values()))
_DEMO_TASK_IDS = frozenset(
    demo_uuid(f"task-{group}-{number:02d}")
    for group, total in (("active", 5), ("review", 2), ("done", 5))
    for number in range(1, total + 1)
)
_ILLUSTRATIONS = {
    "Road and Transportation": (
        "jalan-berlubang.webp", "Jalan berlubang", "Genangan kecil mengisi lubang aspal di jalan permukiman.",
    ),
    "Drainage and Flooding": (
        "genangan.webp", "Genangan di jalan permukiman", "Air hujan menutup permukaan jalan dan mencapai sisi trotoar.",
    ),
    "Waste and Environmental Cleanliness": (
        "sampah.webp", "Sampah di saluran tepi jalan", "Sampah plastik dan daun menumpuk di saluran drainase terbuka.",
    ),
}


def is_simulated(task_id: str, context: dict) -> bool:
    return task_id in _DEMO_TASK_IDS or context.get("simulation_demo") is True


def demo_illustration(task_id: str, context: dict) -> dict[str, str] | None:
    category = _FEATURED_CATEGORIES.get(task_id)
    if context.get("simulation_demo") is True:
        category = context.get("category_key")
    illustration = _ILLUSTRATIONS.get(category)
    if illustration is None:
        return None
    filename, title, alt = illustration
    return {"src": f"/static/demo/{filename}", "title": title, "alt": alt}
