"""Built-in acceptance drill and 18-probe handover exercise.

The acceptance volume has three unanchored clock domains A, B, C.  Evidence
bounds B−A and C−B inside [−1, 1], and C−A inside [−1, 1].  The two disputes
have time differences ``(C−A)+1`` and ``(C−A)−1``.  Two probes cost 1 each and
report integer tiers of ``B−A`` and ``C−B``; their first and last tiers are
open-ended so a reading beyond the measuring range is still expressible.

The handover exercise is ``examples/drill-swarm.json``: 18 probes (9 on related
clock domains, 9 on independent links), 4–6 tiers each, 10 disputes, budget 5.
"""

from .analysis import ReplyAnalysis
from .planner import plan

ACCEPT_DISPUTES = [["early", "late-early"], ["early", "late-late"]]
SWARM_ID = "drill-swarm"
SWARM_BUDGET = 5
SWARM_DISPUTES = [["av", "bv"], ["bv", "cv0"], ["av", "cvp"], ["av", "cvm"],
                  ["f0", "gp"], ["f0", "gm"], ["h0", "ip"], ["h0", "im"],
                  ["j0", "kp"], ["j0", "km"]]


def _tiers():
    return [
        {"code": "below", "low": None, "high": -2},
        {"code": "-1", "low": -1, "high": -1},
        {"code": "0", "low": 0, "high": 0},
        {"code": "+1", "low": 1, "high": 1},
        {"code": "above", "low": 2, "high": None},
    ]


def volume():
    return {
        "id": "drill-anchors",
        "title": "演习 · 未锚定三钟域",
        "facts": {
            "clocks": [{"id": "a", "label": "钟域 A"},
                       {"id": "b", "label": "钟域 B"},
                       {"id": "c", "label": "钟域 C"}],
            "events": [
                {"id": "early", "clock": "a", "label": "A 起点", "local": 0, "error": 0,
                 "source": "演习 / 起点"},
                {"id": "late-early", "clock": "c", "label": "争议一右端", "local": 1, "error": 0,
                 "source": "演习 / (C−A)+1"},
                {"id": "late-late", "clock": "c", "label": "争议二右端", "local": -1, "error": 0,
                 "source": "演习 / (C−A)−1"},
            ],
            "calibrations": [
                {"id": "ab", "left": "a", "right": "b", "low": -1, "high": 1, "source": "既有证据 / B−A"},
                {"id": "bc", "left": "b", "right": "c", "low": -1, "high": 1, "source": "既有证据 / C−B"},
                {"id": "ac", "left": "a", "right": "c", "low": -1, "high": 1, "source": "既有证据 / C−A"},
            ],
            "links": [],
            "probes": [
                {"id": "probe-ba", "left": "a", "right": "b", "cost": 1,
                 "source": "探针 / 测 B−A", "tiers": _tiers()},
                {"id": "probe-cb", "left": "b", "right": "c", "cost": 1,
                 "source": "探针 / 测 C−B", "tiers": _tiers()},
            ],
        },
    }


def drill():
    facts = volume()["facts"]
    report = {"volume": volume()["id"], "disputes": ACCEPT_DISPUTES,
              "probes": [{"id": row["id"], "cost": row["cost"],
                          "tiers": [entry["code"] for entry in row["tiers"]]}
                         for row in facts["probes"]]}
    for budget in (1, 2):
        report[f"budget-{budget}"] = plan(facts, [], budget, ACCEPT_DISPUTES)
    report["plus-one"] = combination(facts)
    report["verdicts"] = {
        "budget-1": _clauses(report["budget-1"], facts),
        "budget-2": _clauses(report["budget-2"], facts),
    }
    return report


def _clauses(result, facts):
    """Re-checkable summary: recommended set, worst open, and the +1 pair."""
    best = result["recommended"]
    return {"probes": best["probes"], "cost": best["cost"], "guaranteed": best["guaranteed"],
            "worlds": best["worlds"], "compatible": best["compatible"],
            "open": [item["pair"] for item in best["unresolved"]],
            "allowed_tie": {key: record["allowed_tie"] for key, record in best["basis"].items()},
            "budget": result["budget"], "checked": result["checked"]}


def combination(facts):
    """Can probe-ba and probe-cb both report +1?"""
    analysis = ReplyAnalysis(facts, [], facts["probes"])
    bounds_ba = analysis.bounds(analysis.base, "a", "b")
    bounds_cb = analysis.bounds(analysis.base, "b", "c")
    bounds_ca = analysis.bounds(analysis.base, "a", "c")
    jointly, total = [], 0
    for replies, _matrix in analysis.all_worlds(["probe-ba", "probe-cb"]):
        total += 1
        names = {key: entry["code"] for key, entry in replies}
        if names.get("probe-ba") == "+1" and names.get("probe-cb") == "+1":
            jointly.append(names)
    verdict = {
        "claims": {"probe-ba": "+1", "probe-cb": "+1"},
        "evidence": {"b-a": list(bounds_ba), "c-b": list(bounds_cb), "c-a": list(bounds_ca)},
        "individually_possible": True,
        "jointly_possible": jointly,
        "compatible_worlds": total,
        "can_occur": bool(jointly),
    }
    verdict["reason"] = (
        "两支探针各报 +1，C−A 变为 2，超出既有证据限定的 [−1,1]；"
        f"{total} 个相容回包世界里没有这一组合。"
        if not verdict["can_occur"] else
        "两支探针各报 +1 与原证据仍相容，该组合可以发生。")
    return verdict
