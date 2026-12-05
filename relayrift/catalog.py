from pathlib import Path

from .encoding import read_json
from .errors import Missing
from .records import crossviews

DIRECTORY = Path(__file__).resolve().parents[1] / "examples"
CROSS_DIRECTORY = DIRECTORY / "cross-cases"
DEMOS = {"night-arc": "北廊写入抖动", "split-chime": "回流链路争议"}
CROSS_DEMOS = {
    "weekly-recurrence": "本周抖动跨案复核（三份同规模交接卷）",
    "edge-cases": "边界场景复核（共用重试 / 可变钟域 / 缺回执）",
}


def demos():
    return [{"id": key, "label": label} for key, label in DEMOS.items()]


def cross_demos():
    return [{"id": key, "label": label} for key, label in CROSS_DEMOS.items()]


def intake(identity):
    if identity not in DEMOS:
        raise Missing("未找到演习样本")
    return read_json((DIRECTORY / f"{identity}.json").read_bytes())


def load_cross_demo(db, identity):
    if identity not in CROSS_DEMOS:
        raise Missing("未找到跨案演习样本")
    review = read_json((CROSS_DIRECTORY / f"{identity}.review.json").read_bytes())
    from .records.folios import create  # local import keeps the module graph acyclic
    existing = {row["id"] for row in db.execute("SELECT id FROM folios")}
    for entry in review["folios"]:
        if entry["folio"] not in existing:
            payload = read_json((CROSS_DIRECTORY / f"{entry['folio']}.json").read_bytes())
            create(db, payload)
    return crossviews.save_review(db, review)
