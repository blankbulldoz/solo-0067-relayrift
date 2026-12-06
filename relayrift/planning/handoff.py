"""Assemble a handover-ready plan for one folio revision.

At handover the duty operator needs one order they can issue immediately: the
recommended probe combination, the worst-case disputes still open after it, and
the candidates still being compared.  Each entry keeps the reply worlds and the
evidence paths that let a successor recheck the verdict, and the incomplete
notice names the disputes that could still change the recommendation.
"""

from ..errors import InputError
from ..records import revisions
from .drills import drill
from .planner import plan


def accepted():
    """Built-in acceptance report for the A/B/C drill at budgets 1 and 2."""
    return drill()


def from_folio(db, identity, revision, budget, disputed, limit=None):
    if not disputed:
        raise InputError("需要至少一条待分辨争议：plan?budget=N&dispute=left~right")
    snapshot = revisions.find(db, identity, revision)
    facts = snapshot["facts"]
    if not facts.get("probes"):
        raise InputError("本卷没有候选探针，无法给出采证计划")
    result = plan(facts, set(snapshot["held"]), budget, disputed, limit=limit)
    return {
        "folio": identity,
        "revision": snapshot["revision"],
        "budget": budget,
        "recommended": result["recommended"],
        "pending": [row for row in result["candidates"] if not row["recommended"]][:12],
        "rejected": result["rejected"],
        "frontier": result["frontier"],
        "baseline": result["baseline"],
        "checked": result["checked"],
        "examined": result["examined"],
        "complete": result["complete"],
        "total": result["total"],
        "worlds_examined": result["worlds_examined"],
        "probe_count": result["probe_count"],
        "disputes": result["disputes"],
        "swing": result["swing"],
        "candidates": result["candidates"][1:13],
        "candidate_count": len(result["candidates"]),
        "same_cost": result["same_cost"],
        "summary": summary(result),
    }


def summary(result):
    """Short issue text; never hides what is still open."""
    best = result.get("recommended")
    if not best:
        return "没有满足预算的组合，只能先交出现有证据。"
    prefix = "" if result.get("complete", True) else (
        f"尚未算完（已检视 {result.get('examined', 0)}/{result.get('total', '?')} 组，"
        "以下为当前候选的最坏值）：")
    text = (f"{prefix}预算 {result['budget']}：建议发出 {'、'.join(best['probes'])}（花费 {best['cost']}），"
            f"最坏保证解决 {best['guaranteed']} 条争议。")
    if best["unresolved"]:
        text += "仍未解：" + "、".join("/".join(item["pair"]) for item in best["unresolved"]) + "。"
    if result["rejected"]:
        text += f"已排除 {len(result['rejected'])} 组与原证据矛盾的组合。"
    return text


def swarm(budget=None, limit=None):
    """Run the 18-probe exercise and split verified vs pending candidates."""
    from ..catalog import DIRECTORY
    from ..encoding import read_json
    from ..intake import merge
    from .drills import SWARM_BUDGET, SWARM_DISPUTES
    volume = read_json((DIRECTORY / "drill-swarm.json").read_bytes())
    result = plan(merge({}, volume["facts"]), [], SWARM_BUDGET if budget is None else budget,
                  SWARM_DISPUTES, limit=limit)
    return {"volume": volume["id"], "budget": result["budget"],
            "recommended": result["recommended"],
            "pending": result["candidates"][1:12],
            "frontier": result["frontier"],
            "baseline": result["baseline"],
            "checked": result["checked"],
        "examined": result["examined"],
        "complete": result["complete"],
        "total": result["total"],
            "worlds_examined": result["worlds_examined"],
            "swing": result["swing"],
            "same_cost": result["same_cost"],
            "summary": summary(result),
            "probe_count": result["probe_count"],
            "candidate_count": len(result["candidates"])}
