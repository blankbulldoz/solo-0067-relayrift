from .errors import Conflict, InputError
from .values import fields, integer, paired_bounds, sequence, text, token

CAPS = {"clocks": 24, "events": 80, "calibrations": 160, "links": 160}
SWITCHABLE = ("calibrations", "links")


def clock(row):
    return {"id": token(row["id"]), "label": text(row["label"])}


def event(row):
    return {"id": token(row["id"]), "clock": token(row["clock"]), "label": text(row["label"]),
            "local": integer(row["local"]), "error": integer(row["error"], 0), "source": text(row["source"])}


def evidence(row):
    low, high = paired_bounds(row["low"], row["high"])
    left, right = token(row["left"]), token(row["right"])
    if left == right:
        raise InputError("一条区间证据的两个端点须不同")
    return {"id": token(row["id"]), "left": left, "right": right, "low": low, "high": high,
            "source": text(row["source"])}


PARSERS = {
    "clocks": (clock, ("id", "label")),
    "events": (event, ("id", "clock", "label", "local", "error", "source")),
    **{kind: (evidence, ("id", "left", "right", "low", "high", "source")) for kind in SWITCHABLE},
}


def merge(old, incoming):
    fields(incoming, (), CAPS)
    result = {}
    for kind, maximum in CAPS.items():
        parser, keys = PARSERS[kind]
        indexed = {entry["id"]: entry for entry in old.get(kind, [])}
        for entry in sequence(incoming.get(kind, []), maximum):
            row = parser(fields(entry, keys))
            identity = row["id"]
            if identity in indexed and indexed[identity] != row:
                raise Conflict(f"证据 {identity} 与已有事实不一致", {
                    "conflict": "identity", "kind": kind, "id": identity,
                    "existing": indexed[identity], "incoming": row})
            indexed[identity] = row
        if len(indexed) > maximum:
            raise InputError(f"该卷的 {kind} 已超出容量 {maximum}")
        result[kind] = [indexed[key] for key in sorted(indexed)]
    check_references(result)
    return result


def additions(incoming):
    """Normalize the rows a request offers, without cross-referencing old facts."""
    fields(incoming, (), CAPS)
    result = {}
    for kind, maximum in CAPS.items():
        parser, keys = PARSERS[kind]
        result[kind] = [parser(fields(entry, keys)) for entry in sequence(incoming.get(kind, []), maximum)]
    return result


def check_references(facts):
    clocks = {row["id"] for row in facts["clocks"]}
    events = {row["id"] for row in facts["events"]}
    if "ref" in clocks:
        raise InputError("ref 是参考零点的保留钟域标识")
    for row in facts["events"]:
        if row["clock"] not in clocks:
            raise InputError(f"事件 {row['id']} 的采集钟域缺失")
    for kind, allowed in [("calibrations", clocks | {"ref"}), ("links", events)]:
        for row in facts[kind]:
            if not {row["left"], row["right"]} <= allowed:
                raise InputError(f"证据 {row['id']} 引用了缺失的端点")
