from pathlib import Path

from .encoding import read_json
from .errors import Missing
from .values import fields

DIRECTORY = Path(__file__).resolve().parents[1] / "examples"
DEMOS = {"night-arc": "北廊写入抖动", "split-chime": "回流链路争议"}
REHEARSAL_DEMOS = {"rehearsal-duet": "双环共享束处置预演", "rehearsal-duet-locked": "必保受限处置预演",
                   "rehearsal-merged": "合并事故卷处置预演"}


def demos():
    return [{"id": key, "label": label} for key, label in DEMOS.items()]


def intake(identity):
    if identity not in DEMOS:
        raise Missing("未找到演习样本")
    return read_json((DIRECTORY / f"{identity}.json").read_bytes())


def rehearsal_demos():
    return [{"id": key, "label": label} for key, label in REHEARSAL_DEMOS.items()]


def rehearsal_intake(identity):
    if identity not in REHEARSAL_DEMOS:
        raise Missing("未找到预演示例")
    return fields(read_json((DIRECTORY / f"{identity}.json").read_bytes()), ("folio", "plan"))
