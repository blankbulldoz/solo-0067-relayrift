from .errors import InputError
from .values import fields, integer, paired_bounds, sequence, text, token

CAPS = {"clocks": 24, "events": 80, "calibrations": 160, "links": 160, "jumps": 32}
SWITCHABLE = ("calibrations", "links")
SEGMENT_PHASES = ("pre", "post")


def segment_phase(value):
    if value not in SEGMENT_PHASES:
        raise InputError("采集段标识只能是 pre（跳变前段）或 post（跳变新段）")
    return value


def clock(row):
    return {"id": token(row["id"]), "label": text(row["label"])}


def jump(row):
    return {"id": token(row["id"]), "clock": token(row["clock"]),
            "seq": integer(row["seq"], 0), "source": text(row["source"])}


def event(row):
    result = {"id": token(row["id"]), "clock": token(row["clock"]), "label": text(row["label"]),
              "local": integer(row["local"]), "error": integer(row["error"], 0),
              "source": text(row["source"])}
    if "seq" in row:
        result["seq"] = integer(row["seq"], 0)
    return result


def evidence(row):
    low, high = paired_bounds(row["low"], row["high"])
    left, right = token(row["left"]), token(row["right"])
    if left == right:
        raise InputError("一条区间证据的两个端点须不同")
    return {"id": token(row["id"]), "left": left, "right": right, "low": low, "high": high,
            "source": text(row["source"])}


def calibration(row):
    low, high = paired_bounds(row["low"], row["high"])
    left, right = token(row["left"]), token(row["right"])
    left_segment = segment_phase(row["left_segment"]) if "left_segment" in row else None
    right_segment = segment_phase(row["right_segment"]) if "right_segment" in row else None
    if (left == "ref" and left_segment is not None) or (right == "ref" and right_segment is not None):
        raise InputError("参考零点不属于任何采集段，不能为 ref 端点标注段")
    if left == right and left_segment == right_segment:
        raise InputError("一条区间证据的两个端点须不同（跨段校时须用 left_segment/right_segment 区分）")
    result = {"id": token(row["id"]), "left": left, "right": right, "low": low, "high": high,
              "source": text(row["source"])}
    if left_segment is not None:
        result["left_segment"] = left_segment
    if right_segment is not None:
        result["right_segment"] = right_segment
    return result


PARSERS = {
    "clocks": (clock, ("id", "label"), ()),
    "jumps": (jump, ("id", "clock", "seq", "source"), ()),
    "events": (event, ("id", "clock", "label", "local", "error", "source"), ("seq",)),
    "calibrations": (calibration,
                     ("id", "left", "right", "low", "high", "source"),
                     ("left_segment", "right_segment")),
    "links": (evidence, ("id", "left", "right", "low", "high", "source"), ()),
}


def merge(old, incoming):
    fields(incoming, (), CAPS)
    result = {}
    # 只保留材料实际携带的数组：旧卷只有四类事实，归一化后必须与基线逐键一致，
    # 这样旧封存交接件才能通过快照规范化与整包复算。
    kinds = [kind for kind in CAPS if kind in old or kind in incoming]
    for kind in kinds:
        maximum = CAPS[kind]
        parser, required, optional = PARSERS[kind]
        indexed = {entry["id"]: entry for entry in old.get(kind, [])}
        for entry in sequence(incoming.get(kind, []), maximum):
            row = parser(fields(entry, required, optional))
            identity = row["id"]
            if identity in indexed and indexed[identity] != row:
                raise InputError(f"证据 {identity} 与已有事实不一致")
            indexed[identity] = row
        if len(indexed) > maximum:
            raise InputError(f"该卷的 {kind} 已超出容量 {maximum}")
        result[kind] = [indexed[key] for key in sorted(indexed)]
    check_references(result)
    return result


def check_references(facts):
    clocks = {row["id"] for row in facts.get("clocks", [])}
    events = {row["id"] for row in facts.get("events", [])}
    if "ref" in clocks:
        raise InputError("ref 是参考零点的保留钟域标识")
    for row in facts.get("events", []):
        if row["clock"] not in clocks:
            raise InputError(f"事件 {row['id']} 的采集钟域缺失")
    for kind, allowed in [("calibrations", clocks | {"ref"}), ("links", events)]:
        for row in facts.get(kind, []):
            if not {row["left"], row["right"]} <= allowed:
                raise InputError(f"证据 {row['id']} 引用了缺失的端点")
    for row in facts.get("jumps", []):
        if row["clock"] not in clocks:
            raise InputError(f"跳变证据 {row['id']} 引用了缺失的采集钟域")
    check_segment_marks(facts, clocks)


def check_segment_marks(facts, clocks):
    """段标记是合约的一部分：标注的段必须落在有跳变边界的钟域上。"""
    jumped_clocks = {row["clock"] for row in facts.get("jumps", [])}
    for row in facts["calibrations"]:
        for side, segment_key in (("left", "left_segment"), ("right", "right_segment")):
            phase = row.get(segment_key)
            clock_id = row[side]
            if phase is None:
                continue
            if clock_id == "ref":
                raise InputError(f"校时 {row['id']} 的参考零点端不能标注采集段")
            if clock_id not in jumped_clocks:
                raise InputError(
                    f"校时 {row['id']} 为钟域 {clock_id} 标注了 {phase} 段，"
                    "但该钟域没有跳变起始序号（jumps）证据，无法定义采集段")
        left_key = (row["left"], row.get("left_segment"))
        right_key = (row["right"], row.get("right_segment"))
        if left_key == right_key:
            raise InputError(f"校时 {row['id']} 的两个端点解析到同一钟域同一采集段")
