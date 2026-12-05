"""处置预演：计划校验、预演单签发与同事复核。

预演基于明确修订只读进行，不改动卷的当前修订。值班人提交处置计划
（可停用束、代价与必保约定），得到一份自包含的预演单；另一位同事可
将预演单提交复核入口，以同一修订重算，确认处置一致且没有更便宜的
组合。单次预演的交接窗口为 10 秒。
"""
import time

from ..chronology.analysis import Chronology
from ..chronology.edges import edge_set
from ..encoding import digest
from ..errors import InputError
from ..records.snapshot import allowed_holds, checked_snapshot, fingerprint
from ..values import fields, integer, sequence, text, token
from . import disposal

FORMAT = "relayrift-rehearsal/1"
WINDOW_MS = disposal.WINDOW_MS
MAX_BUNDLES = 320
MAX_COST = 10**9
STATUSES = {"optimal", "feasible_unproven", "no_feasible_within_window", "infeasible"}


def validate_plan(snapshot, raw):
    """把值班人的处置计划规范化，并核对它适用于指定修订。"""
    fields(raw, ("bundles",), ("keep",))
    allowed = allowed_holds(snapshot["facts"])
    held = set(snapshot["held"])
    bundles = {}
    for entry in sequence(raw["bundles"], MAX_BUNDLES):
        fields(entry, ("id", "cost", "items"), ("note",))
        bid = token(entry["id"])
        if bid in bundles:
            raise InputError(f"束 {bid} 重复登记")
        cost = integer(entry["cost"], 1, MAX_COST)
        items = sequence(entry["items"], MAX_BUNDLES)
        if not items:
            raise InputError(f"束 {bid} 至少需要一个条目")
        seen = set()
        for item in items:
            if type(item) is not str or item not in allowed:
                raise InputError(f"束 {bid} 的条目须为本修订已登记的校时或链路证据")
            if item in seen or any(item in known["items"] for known in bundles.values()):
                raise InputError(f"条目 {item} 被重复约定到多个束")
            seen.add(item)
        note = text(entry["note"]) if "note" in entry else None
        bundles[bid] = {"cost": cost, "items": sorted(seen), "note": note}
    keep = []
    for item in sequence(raw.get("keep", []), MAX_BUNDLES):
        if type(item) is not str or item not in allowed:
            raise InputError("必保条目须为本修订已登记的校时或链路证据")
        if item in held:
            raise InputError(f"必保条目 {item} 已处于搁置状态")
        if item in keep:
            raise InputError(f"必保条目 {item} 重复登记")
        keep.append(item)
    return {"bundles": [{"id": bid, "cost": spec["cost"], "items": spec["items"],
                         **({"note": spec["note"]} if spec["note"] else {})}
                        for bid, spec in sorted(bundles.items())],
            "keep": sorted(keep)}


def describe(fact, keep, bundles):
    owner = next((bid for bid, (cost, items) in bundles.items() if fact in items), None)
    return {"fact": fact, "must_keep": fact in keep, "bundle": owner,
            "structural": not fact.startswith(("calibrations/", "links/"))}


def run_rehearsal(snapshot, plan, budget_ms, clock=time.monotonic):
    """在指定修订的快照上执行处置预演，返回结论（不写入任何存储）。"""
    nodes, edges = edge_set(snapshot)
    keep = set(plan["keep"])
    bundles = {entry["id"]: (entry["cost"], tuple(entry["items"])) for entry in plan["bundles"]}
    disableable = {bid: spec for bid, spec in bundles.items() if not keep.intersection(spec[1])}
    result = disposal.solve(nodes, edges, disableable, integer(budget_ms, 0, WINDOW_MS), clock)
    blocking = [{"total": sum(edge.weight for edge in cycle),
                 "cycle": [edge.record() for edge in cycle],
                 "items": [describe(fact, keep, bundles) for fact in sorted({edge.fact for edge in cycle})]}
                for cycle in result["blocking"]]
    return {"status": result["status"], "disable": result["disable"], "cost": result["cost"],
            "lower_bound": result["lower_bound"], "cost_proven": result["cost_proven"],
            "components": result["components"], "sources": result["sources"],
            "sources_complete": result["sources_complete"], "blocking": blocking}


def rehearse(snapshot, plan_raw, budget_ms, clock=time.monotonic):
    """签发预演单：基于明确修订只读预演，产物可交同事复核。"""
    plan = validate_plan(snapshot, plan_raw)
    started = clock()
    outcome = run_rehearsal(snapshot, plan, budget_ms, clock)
    outcome["elapsed_ms"] = int((clock() - started) * 1000)
    payload = {"format": FORMAT, "snapshot": snapshot, "snapshot_digest": fingerprint(snapshot),
               "plan": plan, "window_ms": integer(budget_ms, 0, WINDOW_MS), "outcome": outcome}
    return {"digest": digest(payload), "payload": payload}


def check_outcome(raw):
    fields(raw, ("status", "disable", "cost", "lower_bound", "cost_proven", "components",
                 "sources", "sources_complete", "blocking", "elapsed_ms"))
    if raw["status"] not in STATUSES:
        raise InputError("预演单结论状态不受支持")
    disable = sequence(raw["disable"], MAX_BUNDLES)
    if any(type(bid) is not str for bid in disable):
        raise InputError("预演单处置束标识格式无效")
    if raw["cost"] is not None and type(raw["cost"]) is not int:
        raise InputError("预演单代价格式无效")
    return {"status": raw["status"], "disable": list(disable), "cost": raw["cost"]}


def verify_ticket(data, clock=time.monotonic):
    """同事复核：以同一修订重算，核对处置一致性与最优性。"""
    fields(data, ("digest", "payload"))
    payload = fields(data["payload"], ("format", "snapshot", "snapshot_digest", "plan", "window_ms", "outcome"))
    if payload["format"] != FORMAT:
        raise InputError("预演单格式不受支持")
    try:
        matches = data["digest"] == digest(payload)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InputError("预演单无法规范编码") from exc
    if not matches:
        raise InputError("预演单摘要不一致")
    snapshot = checked_snapshot(payload["snapshot"])
    if fingerprint(snapshot) != payload["snapshot_digest"]:
        raise InputError("预演单快照摘要不一致")
    plan = validate_plan(snapshot, payload["plan"])
    claimed = check_outcome(payload["outcome"])
    bundles = {entry["id"]: entry for entry in plan["bundles"]}
    keep = set(plan["keep"])
    problems = []
    claims_feasible = claimed["status"] in {"optimal", "feasible_unproven"}
    if not claims_feasible and (claimed["disable"] or claimed["cost"] is not None):
        problems.append("无解或未竟的预演单不应携带处置与代价")
    for bid in claimed["disable"]:
        if bid not in bundles:
            problems.append(f"束 {bid} 未在计划中登记")
        elif keep.intersection(bundles[bid]["items"]):
            problems.append(f"束 {bid} 含必保条目，不可停用")
    consistent = None
    if not problems and claims_feasible:
        actual = sum(bundles[bid]["cost"] for bid in claimed["disable"])
        if actual != claimed["cost"]:
            problems.append(f"处置代价与束约定不符（申报 {claimed['cost']}，核算 {actual}）")
        held = set(snapshot["held"])
        for bid in claimed["disable"]:
            held.update(bundles[bid]["items"])
        consistent = not Chronology({**snapshot, "held": sorted(held)}).cycle
        if not consistent:
            problems.append("处置后仍存在矛盾环")
    recomputed = run_rehearsal(snapshot, plan, WINDOW_MS, clock)
    verdict, reason = decide(claimed, recomputed, problems)
    return {"verdict": verdict, "reason": reason, "consistent": consistent,
            "optimal": recomputed["status"] == "optimal",
            "recomputed": {"status": recomputed["status"], "cost": recomputed["cost"],
                           "lower_bound": recomputed["lower_bound"], "disable": recomputed["disable"]},
            "digest": data["digest"], "folio": snapshot["folio"], "revision": snapshot["revision"]}


def decide(claimed, recomputed, problems):
    if problems:
        return "rejected", "；".join(problems)
    if claimed["status"] == "optimal":
        if recomputed["status"] == "optimal":
            if recomputed["cost"] == claimed["cost"] and recomputed["disable"] == claimed["disable"]:
                return "confirmed", "复核通过：处置一致，且没有更便宜或同等更优先的组合"
            return "rejected", f"复核发现更优组合（最低代价 {recomputed['cost']}），预演单结论不成立"
        return "open", "处置一致性已确认，但复核窗口内未能重证最优性"
    if claimed["status"] == "infeasible":
        if recomputed["status"] == "infeasible":
            return "confirmed", "复核通过：必保限制下确实无法处置"
        if recomputed["status"] in {"optimal", "feasible_unproven"}:
            return "rejected", "复核找到了可行处置，预演单的无解结论不成立"
        return "open", "复核窗口内未能确认无解结论"
    if recomputed["status"] == "optimal" and claimed["disable"] and recomputed["disable"] == claimed["disable"]:
        return "confirmed", "复核窗口内补足最优性证明，处置可签收"
    if recomputed["status"] == "optimal":
        return "open", f"复核已证最低代价 {recomputed['cost']}，与预演单处置不同，请按复核结果签收"
    return "open", "处置一致性已确认，最优性仍未闭合"
