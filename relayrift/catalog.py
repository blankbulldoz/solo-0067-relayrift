from pathlib import Path

from .encoding import read_json
from .errors import Missing

DIRECTORY = Path(__file__).resolve().parents[1] / "examples"
DEMOS = {
    "night-arc": "北廊写入抖动",
    "split-chime": "回流链路争议",
    "joint-window": "联合窗口计数验收",
}


def demos():
    return [{"id": key, "label": label} for key, label in DEMOS.items()]


def intake(identity):
    if identity not in DEMOS:
        raise Missing("未找到演习样本")
    return read_json((DIRECTORY / f"{identity}.json").read_bytes())
