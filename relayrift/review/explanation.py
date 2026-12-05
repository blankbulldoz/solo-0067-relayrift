"""Hypothetical threshold explanations between two fixed revisions.

The engine never writes a folio: it starts from the old revision, applies a
subset of the changes observed in the new revision, and checks whether the
resulting snapshot stays consistent and proves a strict lower bound.
"""
from itertools import combinations

from ..chronology.analysis import Chronology
from ..errors import InputError

KINDS = ("clocks", "events", "calibrations", "links")
DEFAULT_BUDGET = 64
MAX_BUDGET = 4096


def _index(facts):
    return {kind: {row["id"]: row for row in facts[kind]} for kind in KINDS}


def _describe(atom, old_index, new_index):
    kind, key, change = atom["evidence_kind"], atom["key"], atom["change"]
    if atom["kind"] == "participation":
        evidence_id = key.split("/", 1)[1]
        row = new_index[kind].get(evidence_id) or old_index[kind][evidence_id]
        if change == "held":
            return f"搁置 {key}（{row['source']}）"
        return f"恢复 {key}（{row['source']}）"
    identity = key.split("/", 1)[1]
    row = new_index[kind].get(identity) or old_index[kind][identity]
    if change == "absent":
        label = row.get("label", row.get("source", identity))
        if kind in ("clocks", "events"):
            noun = "钟域" if kind == "clocks" else "事件"
            return f"缺少{noun} {key}（{label}）"
        noun = "校时" if kind == "calibrations" else "链路"
        return f"缺少{noun} {key}（{row['source']}）"
    label = row.get("label", row.get("source", identity))
    if kind in ("clocks", "events"):
        noun = "钟域" if kind == "clocks" else "事件"
        return f"新增{noun} {key}（{label}）"
    noun = "校时" if kind == "calibrations" else "链路"
    return f"新增{noun} {key}（{row['source']}）"


def derive_changes(old, new):
    """Every atom that turns the old revision into the new revision."""
    old_index, new_index = _index(old["facts"]), _index(new["facts"])
    atoms = []
    for kind in KINDS:
        old_rows, new_rows = old_index[kind], new_index[kind]
        for key in sorted(set(new_rows) - set(old_rows)):
            atoms.append({"key": f"{kind}/{key}", "kind": "evidence", "evidence_kind": kind,
                          "change": "added", "row": new_rows[key]})
        for key in sorted(set(old_rows) - set(new_rows)):
            atoms.append({"key": f"{kind}/{key}", "kind": "evidence", "evidence_kind": kind,
                          "change": "absent", "row": old_rows[key]})
    held_old, held_new = set(old["held"]), set(new["held"])
    for key in sorted(held_new - held_old):
        atoms.append({"key": key, "kind": "participation", "evidence_kind": key.split("/", 1)[0],
                      "change": "held"})
    for key in sorted(held_old - held_new):
        atoms.append({"key": key, "kind": "participation", "evidence_kind": key.split("/", 1)[0],
                      "change": "restored"})
    for atom in atoms:
        atom["summary"] = _describe(atom, old_index, new_index)
    return atoms


def _apply(old, atoms):
    facts = {kind: [dict(row) for row in old["facts"][kind]] for kind in KINDS}
    held = set(old["held"])
    for atom in atoms:
        if atom["kind"] == "participation":
            key = atom["key"]
            if atom["change"] == "held":
                if not key.startswith(("calibrations/", "links/")):
                    raise InputError("只有校时或链路证据可以搁置")
                held.add(key)
            else:
                held.discard(key)
            continue
        kind, identity = atom["evidence_kind"], atom["key"].split("/", 1)[1]
        if atom["change"] == "added":
            facts[kind].append(dict(atom["row"]))
        else:
            facts[kind] = [row for row in facts[kind] if row["id"] != identity]
            held.discard(atom["key"])
    return {**old, "facts": facts, "held": sorted(held)}


def _evaluate(snapshot, left, right, threshold):
    known = {f"clock/{row['id']}" for row in snapshot["facts"]["clocks"]}
    known.update(f"event/{row['id']}" for row in snapshot["facts"]["events"])
    for kind in ("calibrations", "links"):
        prefix = "clock/" if kind == "calibrations" else "event/"
        for row in snapshot["facts"][kind]:
            if f"{prefix}{row['left']}" not in known or f"{prefix}{row['right']}" not in known:
                return {"ok": False, "dangling": f"{kind}/{row['id']}"}
    chronology = Chronology(snapshot)
    if chronology.cycle:
        return {"ok": False, "conflict": [edge.record() for edge in chronology.cycle],
                "total": sum(edge.weight for edge in chronology.cycle)}
    result = chronology.pair(left, right, missing=True)
    if result["status"] == "missing":
        return {"ok": False, "missing": True}
    lower = result["min"]
    proven = lower is not None and lower > threshold
    return {"ok": proven, "lower": lower, "upper": result["max"], "status": result["status"],
            "lower_proof": result["lower_proof"]}


def explain(old, new, left, right, threshold, budget):
    if left == right:
        raise InputError("比对需要两个不同事件")
    if not (1 <= budget <= MAX_BUDGET):
        raise InputError(f"工作量上限需要 1 至 {MAX_BUDGET} 之间的整数")
    atoms = derive_changes(old, new)
    if not atoms:
        raise InputError("两个修订之间没有可应用的变动")
    if left not in {row["id"] for row in new["facts"]["events"]} or \
            right not in {row["id"] for row in new["facts"]["events"]}:
        raise InputError("指定事件不在对比修订中")
    baseline = _evaluate(old, left, right, threshold)
    explanations, conflicts, dangling = [], [], []
    spent = 0
    exhausted = True
    found_keys = set()
    smallest_hit = None
    for size in range(0, len(atoms) + 1):
        level = list(combinations(atoms, size))
        if spent >= budget:
            exhausted = False
            break
        if smallest_hit is not None and size > smallest_hit + 1:
            break
        prunable = 0
        interrupted = False
        for combo in level:
            if spent >= budget:
                exhausted = False
                interrupted = True
                break
            spent += 1
            selected = tuple(sorted(atom["key"] for atom in combo))
            if any(set(hit) <= set(selected) for hit in found_keys):
                prunable += 1
                continue
            snapshot = _apply(old, combo)
            verdict = _evaluate(snapshot, left, right, threshold)
            if verdict.get("dangling"):
                dangling.append({"changes": list(selected), "evidence": verdict["dangling"]})
                continue
            if verdict.get("conflict"):
                conflicts.append({"changes": list(selected), "cycle": verdict["conflict"],
                                  "total": verdict["total"]})
                continue
            if verdict["ok"]:
                found_keys.add(selected)
                if smallest_hit is None:
                    smallest_hit = size
                explanations.append({
                    "changes": list(selected),
                    "size": len(selected),
                    "lower": verdict["lower"],
                    "upper": verdict["upper"],
                    "status": verdict["status"],
                    "lower_proof": verdict["lower_proof"],
                })
        if interrupted:
            break
        if prunable == len(level):
            break
        if smallest_hit is not None and size == smallest_hit + 1:
            break
    if exhausted:
        status = "proven" if explanations else "none"
    else:
        status = "partial" if explanations else "unsolved"
    return {
        "folio": old["folio"],
        "before_revision": old["revision"],
        "after_revision": new["revision"],
        "left": left,
        "right": right,
        "threshold": threshold,
        "budget": budget,
        "used": spent,
        "exhausted": exhausted,
        "status": status,
        "atoms": [{"key": atom["key"], "change": atom["change"], "kind": atom["evidence_kind"],
                   "summary": atom["summary"]} for atom in atoms],
        "baseline": baseline,
        "explanations": sorted(explanations, key=lambda item: (item["size"], item["changes"])),
        "conflicts": conflicts,
        "dangling": dangling,
    }
