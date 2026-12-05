"""同一可能时序内的半开窗口联合计数。

值班人选定修订与事件集合后，本模块在整卷仍参与的差分约束（钟域偏移、
事件误差、校时、链路、已搁置过滤后的同一批证据）上，求所选事件在
``[start, end)`` 内可同时出现的最少 / 最多条数，并为每个极值给出一份
满足全部在用证据的整数时间排布。

搜索是带预算的三元判定 DFS：每个自由事件的窗口状态取 ``in`` /
``out-before`` / ``out-after``，每个前缀都用差分约束可行性求解核验。
达到可配置检查上限时停止，已由全局界证明的极值仍标记为已证明，其余
在 ``unproven`` 中列明。
"""
import os
import re

from ..chronology.edges import REF, Edge, clock as clock_node, event as event_node
from ..errors import InputError
from ..values import paired_bounds, token

INSIDE = "in"
OUT_BEFORE = "out-before"
OUT_AFTER = "out-after"
STATUSES = (INSIDE, OUT_BEFORE, OUT_AFTER)
STATUS_LABELS = {
    INSIDE: "窗口内",
    OUT_BEFORE: "窗口起点之前",
    OUT_AFTER: "恰在终点或其后（半开排除终点）",
}

DEFAULT_LIMIT = 4096
MAX_LIMIT = 1_000_000
SELECTION_CAP = 80

LIMIT_KEYS = ("limit", "max_nodes", "budget", "search_limit")
JOINT_VIEWS = ("joint-window", "window-count", "joint-count", "window-joint", "joint")


def parse_selection(raw):
    """把查询串重复参数 / 逗号列表 / JSON 数组归一为去重的事件标识序列。"""
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list):
        items = []
        for item in raw:
            if isinstance(item, str):
                items.extend(item.split(","))
            else:
                raise InputError("事件集合须为事件标识数组")
    else:
        raise InputError("事件集合须为事件标识数组或以逗号分隔的标识")
    selected = []
    for item in items:
        item = item.strip()
        if item:
            selected.append(token(item))
    if not selected:
        raise InputError("请至少选择一个事件")
    if len(selected) > SELECTION_CAP:
        raise InputError(f"单次联合计数最多选择 {SELECTION_CAP} 个事件")
    seen, result = set(), []
    for identity in selected:
        if identity not in seen:
            seen.add(identity)
            result.append(identity)
    return result


def parse_limit_text(text):
    if text is None:
        return None
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,7}", text):
        raise InputError("搜索上限需要一个非负整数")
    return int(text)


def resolve_limit(value):
    if value is None:
        raw = os.environ.get("RELAYRIFT_JOINT_LIMIT")
        if raw is None or raw.strip() == "":
            return DEFAULT_LIMIT
        try:
            value = int(raw.strip())
        except ValueError:
            return DEFAULT_LIMIT
    if type(value) is not int or value < 0 or value > MAX_LIMIT:
        raise InputError(f"搜索上限须为 0 至 {MAX_LIMIT} 的整数")
    return value


def window_state(time, start, end):
    """整数毫秒下的半开归属；``time == end`` 归为终点外。"""
    if time < start:
        return OUT_BEFORE
    if time >= end:
        return OUT_AFTER
    return INSIDE


def status_edges(event_id, status, start, end, fact_prefix="窗口联合计数"):
    """把一种窗口状态翻译成相对参考零点 REF 的差分边。

    边 ``u -> v, w`` 表示 ``t_v - t_u <= w``，与 chronology.edges 同口径。
    """
    node = event_node(event_id)
    if status == INSIDE:
        # start <= T <= end-1（整数）：T-REF <= end-1 且 REF-T <= -start
        return [
            Edge(REF, node, end - 1, f"{fact_prefix}/{event_id}:in-upper"),
            Edge(node, REF, -start, f"{fact_prefix}/{event_id}:in-lower"),
        ]
    if status == OUT_BEFORE:
        # T <= start-1
        return [Edge(REF, node, start - 1, f"{fact_prefix}/{event_id}:out-before")]
    if status == OUT_AFTER:
        # T >= end
        return [Edge(node, REF, -end, f"{fact_prefix}/{event_id}:out-after")]
    raise InputError(f"未知窗口状态 {status}")


def assignment(nodes, edges):
    """求一组差分约束的整数势函数。

    以全零为超级源距离做 Bellman-Ford 松弛；收敛后把整体平移使 REF=0。
    若存在负环（模式不可行）返回 ``None``。
    """
    best = {node: 0 for node in nodes}
    count = len(nodes)
    for _ in range(count):
        changed = False
        for edge in edges:
            candidate = best[edge.start] + edge.weight
            if candidate < best[edge.end]:
                best[edge.end] = candidate
                changed = True
        if not changed:
            break
    else:
        for edge in edges:
            if best[edge.start] + edge.weight < best[edge.end]:
                return None
    shift = best[REF] if REF in best else 0
    return {node: value - shift for node, value in best.items()}


def _classification(bounds, start, end):
    low, high = bounds
    if low is not None and high is not None:
        if low >= start and high < end:
            return INSIDE
        if high < start:
            return OUT_BEFORE
        if low >= end:
            return OUT_AFTER
    return "free"


def _evaluate(values, selected, start, end):
    flags, times = {}, {}
    for event_id in selected:
        time = values[event_node(event_id)]
        times[event_id] = time
        flags[event_id] = window_state(time, start, end)
    count = sum(state == INSIDE for state in flags.values())
    return count, flags, times


def _arrangement(candidate, chronology, selected, start, end, classification):
    values = candidate["values"]
    facts = chronology.snapshot["facts"]
    offsets = {"ref": 0}
    for row in facts["clocks"]:
        offsets[row["id"]] = values[clock_node(row["id"])]
    times = {row["id"]: values[event_node(row["id"])] for row in facts["events"]}

    selected_rows = []
    for event_id in selected:
        row = chronology.events[event_id]
        time = times[event_id]
        state = window_state(time, start, end)
        selected_rows.append({
            "id": event_id,
            "label": row["label"],
            "clock": row["clock"],
            "local": row["local"],
            "error": row["error"],
            "reference_time": time,
            "window_state": state,
            "state_label": STATUS_LABELS[state],
            "in_window": state == INSIDE,
            "at_endpoint": time == end,
            "at_start": time == start,
            "classification": classification[event_id],
        })

    satisfied = 0
    violations = []
    for edge in chronology.edges:
        ok = values[edge.end] <= values[edge.start] + edge.weight
        if ok:
            satisfied += 1
        else:
            violations.append(edge.record())
    return {
        "count": candidate["count"],
        "pattern": candidate["flags"],
        "pattern_labels": {key: STATUS_LABELS[value] for key, value in candidate["flags"].items()},
        "times": times,
        "offsets": offsets,
        "selected": selected_rows,
        "evidence_check": {
            "constraints": len(chronology.edges),
            "satisfied": satisfied,
            "valid": not violations,
            "violations": violations[:5],
        },
    }


def _search(nodes, base_edges, selected, free, classification, start, end, limit):
    base_values = assignment(nodes, base_edges)
    if base_values is None:  # 顶层 Chronology 已排除矛盾，这里仅为防御
        raise InputError("当前修订的在用证据互相矛盾，无法排布")

    def observe(values):
        count, flags, _ = _evaluate(values, selected, start, end)
        return {"count": count, "values": values, "flags": flags, "decisions": {}}

    best_min = observe(base_values)
    best_max = observe(base_values)

    forced_inside = sum(1 for eid in selected if classification[eid] == INSIDE)
    upper_bound = forced_inside + len(free)
    checks = 0
    truncated = False

    class BudgetStop(Exception):
        pass

    def consider(values, decisions):
        nonlocal best_min, best_max
        candidate = observe(values)
        candidate["decisions"] = dict(decisions)
        if candidate["count"] < best_min["count"]:
            best_min = candidate
        if candidate["count"] > best_max["count"]:
            best_max = candidate

    def dfs(index, in_free, decisions, extra_edges):
        nonlocal checks
        remaining = len(free) - index
        total_inside_floor = forced_inside + in_free
        min_cut = total_inside_floor >= best_min["count"]
        max_cut = forced_inside + in_free + remaining <= best_max["count"]
        if min_cut and max_cut:
            return
        if index == len(free):
            return
        event_id = free[index]
        for status in STATUSES:  # in 优先，便于尽早取得上界证书
            if checks >= limit:
                raise BudgetStop
            edges = base_edges + extra_edges + status_edges(event_id, status, start, end)
            values = assignment(nodes, edges)
            checks += 1
            if values is None:
                continue  # 该状态前缀与全部在用证据不相容
            decisions[event_id] = status
            consider(values, decisions)
            dfs(index + 1, in_free + (1 if status == INSIDE else 0), decisions,
                extra_edges + status_edges(event_id, status, start, end))
            del decisions[event_id]

    exhausted = True
    try:
        dfs(0, 0, {}, [])
    except BudgetStop:
        exhausted = False
        truncated = True

    min_proven = exhausted or best_min["count"] == forced_inside
    max_proven = exhausted or best_max["count"] == upper_bound
    return {
        "best_min": best_min,
        "best_max": best_max,
        "checks": checks,
        "truncated": truncated,
        "exhausted": exhausted,
        "forced_inside": forced_inside,
        "upper_bound": upper_bound,
        "min_proven": min_proven,
        "max_proven": max_proven,
    }


def joint_impact(chronology, start, end, selected, limit=None):
    start, end = paired_bounds(start, end)
    if start == end:
        raise InputError("影响窗口须有正长度")
    selected = parse_selection(selected) if isinstance(selected, (str, list)) else list(selected)
    limit = resolve_limit(limit)

    report = chronology.report()
    if report["status"] == "conflict":
        return {
            "status": "conflict",
            "cycle": report["cycle"],
            "total": report["total"],
            "start": start,
            "end": end,
            "selection": selected,
        }

    missing = [event_id for event_id in selected if event_id not in chronology.events]
    if missing:
        raise InputError(f"指定事件不在此修订中：{'、'.join(missing)}")

    bounds_by_id = {row["id"]: (row["min"], row["max"]) for row in report["events"]}
    classification = {
        event_id: _classification(bounds_by_id[event_id], start, end)
        for event_id in selected
    }
    free = [event_id for event_id in selected if classification[event_id] == "free"]

    search = _search(chronology.nodes, chronology.edges, selected, free,
                     classification, start, end, limit)

    min_payload = _arrangement(search["best_min"], chronology, selected, start, end, classification)
    max_payload = _arrangement(search["best_max"], chronology, selected, start, end, classification)
    min_proven, max_proven = search["min_proven"], search["max_proven"]
    unproven = [name for name, proven in (("minimum", min_proven), ("maximum", max_proven))
                if not proven]
    labels = {"minimum": "最少条数", "maximum": "最多条数"}
    if not unproven:
        notice = (f"搜索已穷尽 {search['checks']} 次约束检查：同一可能时序内，"
                  f"所选事件在 [{start},{end}) 中最少 {min_payload['count']} 条、"
                  f"最多 {max_payload['count']} 条，两个极值均已证明；两份排布都满足本修订全部在用证据。")
    else:
        pending = "、".join(labels[name] for name in unproven)
        notice = (f"搜索达到配置上限 {limit}（已执行 {search['checks']} 次约束检查），"
                  f"{pending}尚未被证明；下列排布是已找到且逐条满足在用证据的可行时间安排，"
                  f"但不能排除更极端的条数。可调高搜索上限后重试。")

    result = {
        "status": "ready",
        "folio": chronology.snapshot["folio"],
        "title": chronology.snapshot["title"],
        "revision": chronology.snapshot["revision"],
        "start": start,
        "end": end,
        "half_open": True,
        "selection": selected,
        "classification": classification,
        "search": {
            "limit": limit,
            "checks": search["checks"],
            "truncated": search["truncated"],
            "exhausted": search["exhausted"],
            "free_events": len(free),
            "forced_inside": search["forced_inside"],
        },
        "minimum": {
            "count": min_payload["count"],
            "proven": min_proven,
            "basis": ("exhaustive-search" if search["exhausted"]
                      else "attained-lower-bound" if min_proven else "best-found-under-cap"),
            "arrangement": min_payload,
        },
        "maximum": {
            "count": max_payload["count"],
            "proven": max_proven,
            "basis": ("exhaustive-search" if search["exhausted"]
                      else "attained-upper-bound" if max_proven else "best-found-under-cap"),
            "arrangement": max_payload,
        },
        "unproven": unproven,
        "unproven_labels": [labels[name] for name in unproven],
        "notice": notice,
    }
    # 短别名，便于不同调用方按 min/max 读取同一结论
    result["min"] = result["minimum"]
    result["max"] = result["maximum"]
    result["min_count"] = result["minimum"]["count"]
    result["max_count"] = result["maximum"]["count"]
    result["min_proven"] = min_proven
    result["max_proven"] = max_proven
    return result
