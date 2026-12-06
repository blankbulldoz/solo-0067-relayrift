"""Budgeted probe planning.

Planning is exact: every subset of the candidate catalogue that fits the budget
is evaluated, and the ranking is fixed for review:

1. selections containing an *impossible* probe (one every reply of which the
   evidence contradicts) are rejected, listed, and never ranked;
2. more guaranteed disputes first — a dispute counts only when every compatible
   reply world keeps it strictly one way;
3. then lower total cost;
4. then probe-id order, so a rerun always names the same set.

The catalogue is capped at 18 probes because the exhaustive walk has to finish
inside the handover window; the drill volume uses that cap exactly.
"""

from itertools import combinations

from ..errors import InputError
from ..values import sequence, token
from .analysis import ReplyAnalysis

PROBE_CAP = 18
BUDGET_CAP = 10 ** 6


def catalogue(facts):
    probes = facts.get("probes", [])
    if len(probes) > PROBE_CAP:
        raise InputError(f"候选探针最多 {PROBE_CAP} 支，以便在交接窗口内穷举预算组合")
    return probes


def disputed_pairs(raw):
    pairs = []
    for item in sequence(raw, 24):
        values = sequence(item, 2)
        if len(values) != 2:
            raise InputError("每条争议需要两个事件标识")
        left, right = token(values[0]), token(values[1])
        if left == right:
            raise InputError("争议的两个事件不能相同")
        if (left, right) not in pairs:
            pairs.append((left, right))
    if not pairs:
        raise InputError("至少登记一条待分辨的争议")
    return pairs


def selections(probes, budget):
    rows = [(row["id"], row["cost"]) for row in probes]
    for size in range(1, len(rows) + 1):
        for picked in combinations(rows, size):
            total = sum(cost for _key, cost in picked)
            if total <= budget:
                yield [key for key, _cost in picked], total


def plan(facts, held, budget, disputed, limit=None):
    """Rank every budget-feasible selection; `limit` stops early for a preview.

    The preview keeps only the combinations examined so far, marks the result
    incomplete, and names the disputes the best-so-far recommendation still
    leaves open — those are what a still-running search can change.
    """
    if type(budget) is not int or not 0 <= budget <= BUDGET_CAP:
        raise InputError("采集预算须为 0 至 1e6 的整数")
    if limit is not None and (type(limit) is not int or not 1 <= limit <= BUDGET_CAP):
        raise InputError("预览上限须为正整数")
    probes = catalogue(facts)
    disputes = disputed_pairs(disputed)
    analysis = ReplyAnalysis(facts, held, probes)
    analysis.validate(disputes)
    ranked, rejected, examined = [], [], 0
    for selected, total in selections(probes, budget):
        if limit is not None and examined >= limit:
            break
        examined += 1
        impossible = [key for key in selected if not analysis.feasible[key]]
        if impossible:
            rejected.append({"probes": selected, "cost": total, "impossible": impossible,
                             "detail": "探针与原证据矛盾"})
            continue
        verdict = analysis.evaluate(selected, disputes)
        if verdict["compatible"] == 0:
            rejected.append({"probes": selected, "cost": total, "inconsistent": True,
                             "detail": "所选探针的全部回包组合都与原证据矛盾"})
            continue
        ranked.append({"probes": selected, "cost": total, "guaranteed": verdict["guaranteed"],
                       "worlds": verdict["worlds"], "compatible": verdict["compatible"],
                       "unresolved": verdict["unresolved"], "basis": verdict["basis"]})
    ranked.sort(key=lambda row: (-row["guaranteed"], row["cost"], row["probes"]))
    for number, row in enumerate(ranked):
        row["rank"] = number + 1
        row["recommended"] = number == 0
    frontier = []
    for row in ranked:
        if frontier and frontier[-1]["guaranteed"] == row["guaranteed"]:
            continue
        frontier.append({"guaranteed": row["guaranteed"], "cost": row["cost"], "probes": row["probes"]})
    baseline = analysis.evaluate([], disputes)
    recommended = ranked[0] if ranked else None
    swing = _swing(ranked, recommended) if recommended else []
    return {
        "budget": budget,
        "disputes": [list(pair) for pair in disputes],
        "probe_count": len(probes),
        "checked": len(ranked),
        "examined": examined,
        "complete": limit is None or examined >= _total(probes, budget),
        "total": _total(probes, budget),
        "worlds_examined": sum(row["compatible"] for row in ranked),
        "frontier": frontier,
        "candidates": [_present(row) for row in ranked],
        "recommended": _present(ranked[0]) if ranked else None,
        "rejected": rejected[:12],
        "baseline": {"guaranteed": baseline["guaranteed"], "unresolved": baseline["unresolved"]},
        "swing": swing,
        "same_cost": _same_cost(ranked),
    }


def _total(probes, budget):
    rows = [(row["id"], row["cost"]) for row in probes]
    count = 0
    for size in range(1, len(rows) + 1):
        count += sum(1 for picked in combinations(rows, size)
                     if sum(cost for _key, cost in picked) <= budget)
    return count


def _swing(ranked, best):
    """Disputes that a still-compared candidate decides but the recommendation does not."""
    chose = {tuple(item["pair"]) for item in best["unresolved"]}
    changed = {}
    for row in ranked[1:]:
        for item in row["basis"]:
            if item in chose:
                changed.setdefault(item, []).append({"probes": row["probes"]})
    return [{"pair": list(pair), "decided_by": len(rows),
             "examples": [row["probes"] for row in rows[:3]]}
            for pair, rows in sorted(changed.items())]


def _same_cost(ranked):
    """Same-spend contrast: the best and the least guaranteeing combination."""
    if not ranked:
        return []
    best = ranked[0]
    same = [row for row in ranked if row["cost"] == best["cost"]]
    lowest = min(same, key=lambda row: (row["guaranteed"], row["probes"]))
    if lowest["probes"] == best["probes"]:
        return []
    return [{"cost": best["cost"],
             "best": {"guaranteed": best["guaranteed"], "probes": best["probes"]},
             "worst": {"guaranteed": lowest["guaranteed"], "probes": lowest["probes"]},
             "same_spend_options": len(same)}]


def _present(row):
    return {"rank": row["rank"], "probes": row["probes"], "cost": row["cost"],
            "guaranteed": row["guaranteed"], "worlds": row["worlds"],
            "compatible": row["compatible"], "recommended": row["recommended"],
            "unresolved": row["unresolved"], "basis": _basis(row["basis"])}


def _basis(basis):
    return {f"{left}/{right}": value for (left, right), value in basis.items()}
