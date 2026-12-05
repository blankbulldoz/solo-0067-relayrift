"""独立于生产闭包的有限域整数判定器（语义核验的对照基准）。

本模块刻意不导入 ``relayrift.chronology`` 下的任何实现，只使用 Python
标准库。判定思路是把整卷证据翻译成变量上的差分约束，然后在**按连通分量
导出的有限域**内穷举全部整数指派：

* 一个连通分量无论是否锚定到参考零点，其内部的相对时差只取决于约束。
  令分量含 :math:`n` 个变量、单条边最大绝对权为 :math:`W`，沿简单路径
  最多 n-1 条边、每条边两侧偏差合计不超过 :math:`2W`，故只要分量可行，
  就存在一组解，其中每个变量相对分量代表点的偏移不超过
  :math:`2(n-1)W`（见 :func:`component_envelope`）。
* 因此把每个分量的代表点钉在 0（锚定分量的代表点本来就是参考零点；
  未锚定分量利用整体平移不变性），再在由约束松弛导出的逐节点整数域内
  穷举，既完备又不会把"没有绝对时间"的未锚定分量误判成无解。
* 域是**按分量、按约束导出**的，而不是给参考时间套一个固定绝对界；
  固定绝对界会把钟域漂移很大但内部可行的浮动分量误判为无解。

松弛加带回剪的深度优先穷举；超出预算时抛出 :class:`ScopeExceeded`
而不是给出任何结论，由上层把该材料改走变形核验路径。
"""
from dataclasses import dataclass

REF = "clock/ref"
# 小规模判定的两道硬闸门：
# 1. 单个连通分量的变量数上限（长链材料在入口即被挡下，改走变形核验）；
# 2. 带回剪 DFS 的实际访问量上限（防止小而松的分量穷举失控）。
MAX_COMPONENT_NODES = 8
VISIT_BUDGET = 1_000_000
# 放大复算（域宽加倍）只用于证伪"界给小了"的实现错误。
WIDEN_FACTOR = 2


class ScopeExceeded(Exception):
    """材料超出小规模穷举范围，调用方应改走变形核验。"""


@dataclass(frozen=True)
class Edge:
    """一条差分约束 ``value(end) - value(start) <= weight``。

    weight 为 None 表示该方向没有边（真正的单侧约束，仅自检用例使用）。
    """

    start: str
    end: str
    weight: int | None
    fact: str
    kind: str  # "event" | "calibration" | "link"


def clock_node(identity):
    return f"clock/{identity}"


def event_node(identity):
    return f"event/{identity}"


def build_edges(facts, held=()):
    """把规范化 facts 翻译成差分边，口径与生产 edges.py 对齐但独立实现。

    held 中的 ``calibrations/<id>``、``links/<id>`` 证据被搁置。
    事件观测误差给出闭区间
    ``local-error <= t(event) - O(clock) <= local+error``。
    """
    held = set(held)
    edges = []

    def add_interval(start, end, low, high, fact, kind):
        edges.append(Edge(start, end, high, fact, kind))
        if low is not None:
            edges.append(Edge(end, start, -low, fact, kind))

    for row in facts["events"]:
        node = event_node(row["id"])
        add_interval(clock_node(row["clock"]), node,
                     row["local"] - row["error"], row["local"] + row["error"], node, "event")
    for kind, node_of in (("calibrations", clock_node), ("links", event_node)):
        for row in facts[kind]:
            key = f"{kind}/{row['id']}"
            if key in held:
                continue
            add_interval(node_of(row["left"]), node_of(row["right"]),
                         row.get("low"), row.get("high"), key, kind)
    return edges


def components(nodes, edges):
    """按无向连通性拆分变量（None 边在物理上仍连接两个端点）。"""
    adjacency = {node: set() for node in nodes}
    for edge in edges:
        adjacency[edge.start].add(edge.end)
        adjacency[edge.end].add(edge.start)
    seen, groups = set(), []
    for node in nodes:
        if node in seen:
            continue
        stack, group = [node], []
        seen.add(node)
        while stack:
            current = stack.pop()
            group.append(current)
            for neighbor in adjacency[current]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        groups.append(sorted(group))
    return groups


def component_envelope(group, edges):
    """健全性包络半径 ``2(n-1)W``，只用于证明逐节点域没有裁掉可行解。

    每条区间证据翻译成两条边，最大绝对权为 W；沿简单路径最多 n-1 条边、
    每条边两侧偏差合计不超过 2W。因此可行分量中每个变量相对代表点的偏
    移必在该包络内；穷举域若由约束松弛得到且不触及包络，便是完备的。
    """
    incident = [edge for edge in edges if edge.start in group]
    weights = [abs(edge.weight) for edge in incident if edge.weight is not None]
    width = max(weights, default=0)
    return 2 * (len(group) - 1) * width


def relax_domains(group, internal, representative, envelope, extra_rounds):
    """从代表点出发做差分约束松弛，逐节点给出初始整数域。

    这不是生产 Floyd-Warshall 闭包的复用，而是独立的 Bellman-Ford 风格
    区间传播：每轮按全部边收窄上下界，稳定后再做 extra_rounds 轮，用于
    核验"继续松弛也不会改变域"（即域已稳定，等价于旧的放大复算见证）。
    无法从代表点到达的方向保持 None（无界），绝不拿健全性包络去夹，
    否则会把真正无界的单侧约束误判成有限时差。
    """
    low = {node: None for node in group}
    high = {node: None for node in group}
    low[representative] = high[representative] = 0
    active = [edge for edge in internal if edge.weight is not None]
    rounds = len(group) - 1 + extra_rounds
    for _ in range(rounds):
        changed = False
        for edge in active:
            # x_end - x_start <= weight  =>  high[end] <= high[start] + weight
            if high[edge.start] is not None:
                candidate = high[edge.start] + edge.weight
                if high[edge.end] is None or candidate < high[edge.end]:
                    high[edge.end], changed = candidate, True
            # 反向：x_start - x_end <= -weight => low[start] >= low[end] - weight
            if low[edge.end] is not None:
                candidate = low[edge.end] - edge.weight
                if low[edge.start] is None or candidate > low[edge.start]:
                    low[edge.start], changed = candidate, True
        if not changed:
            break
    # 健全性见证：凡是被约束界住的方向，都必须落在包络之内；越界说明
    # 该分量的规模已不适合小规模穷举，应转变形核验而不是悄悄裁剪。
    for node in group:
        if low[node] is not None and low[node] < -envelope:
            raise ScopeExceeded("松弛下界越过健全性包络，约束规模超出小规模判定范围")
        if high[node] is not None and high[node] > envelope:
            raise ScopeExceeded("松弛上界越过健全性包络，约束规模超出小规模判定范围")
    return low, high


class Feasibility:
    """一次有限域穷举的结果。"""

    def __init__(self, feasible, assignments, budget_used, scope):
        self.feasible = feasible
        self.assignments = assignments  # 可行指派列表（已平移到代表点为 0）
        self.budget_used = budget_used
        self.scope = scope  # 每个变量实际使用的整数域

    def __bool__(self):
        return self.feasible


def _enumerate(group, edges):
    """在松弛得到的逐节点域内穷举分量的全部可行整数指派。"""
    if len(group) > MAX_COMPONENT_NODES:
        raise ScopeExceeded(
            f"分量含 {len(group)} 个变量，超过小规模上限 {MAX_COMPONENT_NODES}，改走变形核验")
    group = set(group)
    internal = [edge for edge in edges if edge.start in group and edge.end in group]
    representative = REF if REF in group else min(group)
    envelope = component_envelope(group, edges)
    # 松弛时直接多做 WIDEN_FACTOR 轮作为域稳定见证：再松弛也不变才采信。
    low, high = relax_domains(group, internal, representative, envelope, WIDEN_FACTOR)
    low_base, high_base = relax_domains(group, internal, representative, envelope, 0)
    domains_stable = low == low_base and high == high_base

    # 先放代表点，再按度数从高到低排列，让约束尽早参与剪枝。
    order = [representative] + sorted((node for node in group if node != representative),
                                      key=lambda item: -sum(1 for edge in internal
                                                            if item in (edge.start, edge.end)))
    outgoing = {}
    incoming = {}
    for edge in internal:
        outgoing.setdefault(edge.start, []).append(edge)
        incoming.setdefault(edge.end, []).append(edge)
    values = {representative: 0}
    assignments, visits = [], 0
    # 记录每个非代表变量在全部可行指派中触及的极值，用于域壁见证。
    extremes = {node: [envelope, -envelope] for node in group}
    # 与任何带权边相邻的变量才是"受约束变量"；孤立变量（例如完全没有
    # 校时、仅承载事件的钟域）天然能取到包络壁，不能据此误判界给小了。
    constrained = set()
    for edge in internal:
        if edge.weight is not None:
            constrained.update((edge.start, edge.end))

    def feasible_window(node):
        """在松弛域基础上，按已指派邻居进一步收窄 node 的可行整数域。

        松弛域为 None 的方向保持无界（None），穷举时由代表点约束逐步收
        窄；健全性包络只在最终见证里校验，不参与夹值，避免把真正无界的
        单侧约束误判成有限时差。
        """
        node_low, node_high = low[node], high[node]
        for edge in outgoing.get(node, ()):
            if edge.weight is None or edge.end not in values:
                continue
            candidate = values[edge.end] - edge.weight
            node_low = candidate if node_low is None else max(node_low, candidate)
        for edge in incoming.get(node, ()):
            if edge.weight is None or edge.start not in values:
                continue
            candidate = values[edge.start] + edge.weight
            node_high = candidate if node_high is None else min(node_high, candidate)
        return node_low, node_high

    def dfs(index):
        nonlocal visits
        if len(assignments) > VISIT_BUDGET or visits > VISIT_BUDGET:
            raise ScopeExceeded(f"穷举访问量超出预算 {VISIT_BUDGET}")
        if index == len(order):
            assignments.append(dict(values))
            for node, value in values.items():
                if node == representative:
                    continue
                extremes[node][0] = min(extremes[node][0], value)
                extremes[node][1] = max(extremes[node][1], value)
            return
        node = order[index]
        node_low, node_high = feasible_window(node)
        # 无界方向仅在穷举枚举时回退到健全性包络：包络对可行分量完备，
        # 不会裁掉可行解；而投影计算直接使用松弛域的 None，不被包络污染。
        enum_low = -envelope if node_low is None else node_low
        enum_high = envelope if node_high is None else node_high
        if enum_low > enum_high:
            return
        for candidate in range(enum_low, enum_high + 1):
            visits += 1
            values[node] = candidate
            # 传播后任一未指派邻居域被抽空则立即剪枝。
            if any(neighbor not in values and feasible_window(neighbor)[0]
                   > feasible_window(neighbor)[1]
                   for neighbor in {*(edge.end for edge in outgoing.get(node, ())),
                                    *(edge.start for edge in incoming.get(node, ()))}):
                continue
            dfs(index + 1)
            if len(assignments) > VISIT_BUDGET:
                raise ScopeExceeded(f"可行指派数量超出预算 {VISIT_BUDGET}")
        del values[node]

    dfs(0)
    # 域壁见证：受约束变量的可行极值若顶到健全性包络，说明该分量规模已
    # 逼近小规模边界；正常样本应由松弛域收紧，不应出现这种情况。
    touched_wall = any(
        node in constrained
        and (extremes[node][0] <= -envelope or extremes[node][1] >= envelope)
        for node in group if node != representative)
    scope = {node: (low[node], high[node]) for node in group}
    result = Feasibility(bool(assignments), assignments, visits, scope)
    return result, touched_wall, domains_stable, envelope


def solve(facts, held=()):
    """对整卷做有限域判定，返回包含全部分量结果的报告。

    每个分量先由独立的约束松弛得到逐节点整数域（松弛收敛后再多做
    WIDEN_FACTOR 轮作为域稳定见证），再在域内穷举；穷举侧再用健全性
    包络做域壁见证。
    """
    nodes = [REF] + [clock_node(row["id"]) for row in facts["clocks"]] \
        + [event_node(row["id"]) for row in facts["events"]]
    edges = build_edges(facts, held)
    report = {"feasible": True, "components": [], "edges": edges}
    for group in components(nodes, edges):
        representative = REF if REF in group else min(group)
        result, touched_wall, domains_stable, envelope = _enumerate(group, edges)
        report["components"].append({
            "nodes": group, "representative": representative,
            "envelope": envelope, "result": result,
            "touched_wall": touched_wall, "domains_stable": domains_stable})
        if not result.feasible:
            report["feasible"] = False
    return report


def _component_of(report, node):
    return next((item for item in report["components"] if node in item["nodes"]), None)


def pair_range(report, left_event, right_event):
    """返回右事件减左事件参考时间的紧整数区间 ``(min, max)``。

    紧界直接取自独立松弛得到的逐节点域（差的下界=下界之差、上界=上界
    之差），穷举负责证明这些域内确实存在可行指派；断连或矛盾时两端为
    None。未锚定但可行的分量同样能给出有限的相对时差。有界方向会额外
    与穷举指派的实际极值交叉核对，松弛器或穷举器任一方出错都会暴露。
    """
    left, right = event_node(left_event), event_node(right_event)
    component = _component_of(report, left)
    if component is None or component is not _component_of(report, right) \
            or not component["result"].assignments:
        return None, None
    scope = component["result"].scope
    left_low, left_high = scope[left]
    right_low, right_high = scope[right]
    minimum = None if left_low is None or right_low is None else right_low - left_low
    maximum = None if left_high is None or right_high is None else right_high - left_high
    if minimum is not None and maximum is not None:
        observed = [values[right] - values[left]
                    for values in component["result"].assignments]
        if (min(observed), max(observed)) != (minimum, maximum):
            raise AssertionError(
                f"松弛投影 {minimum, maximum} 与穷举极值 {min(observed), max(observed)} 不一致")
    return minimum, maximum


def event_range(report, event_id):
    """事件相对参考零点的紧区间；未锚定或矛盾时两端为 None。"""
    node = event_node(event_id)
    component = _component_of(report, node)
    if component is None or component["representative"] != REF \
            or not component["result"].assignments:
        return None, None
    return component["result"].scope[node]


def order_status(minimum, maximum):
    """复刻生产 order() 的三态裁决，口径独立实现以便交叉对照。"""
    if minimum == maximum == 0:
        return "equal"
    if minimum is not None and minimum > 0:
        return "before"
    if maximum is not None and maximum < 0:
        return "after"
    return "open"


def membership(minimum, maximum, start, end):
    """半开窗口 [start, end) 的三态归属，独立实现并附第二套等价写法。"""
    if start >= end:
        raise ValueError("窗口须有正长度")
    # 写法一：与生产同构的不等式判定。
    if (maximum is not None and maximum < start) or (minimum is not None and minimum >= end):
        direct = "outside"
    elif minimum is not None and maximum is not None and minimum >= start and maximum < end:
        direct = "inside"
    else:
        direct = "open"
    # 写法二：逐可行时刻判定（全部可行时刻在内才算 inside，全部在外才算 outside）。
    if minimum is None or maximum is None:
        exhaustive = "open"
    else:
        moments = range(minimum, maximum + 1)
        if all(start <= moment < end for moment in moments):
            exhaustive = "inside"
        elif all(not (start <= moment < end) for moment in moments):
            exhaustive = "outside"
        else:
            exhaustive = "open"
    if direct != exhaustive:
        raise AssertionError(f"窗口两种独立写法不一致：{direct} != {exhaustive}")
    return direct


def contradiction(report):
    """穷举无解即矛盾；返回涉及分量上的证据标识，便于定位最小材料。"""
    if report["feasible"]:
        return []
    broken = next(item for item in report["components"] if not item["result"].feasible)
    facts = {edge.fact for edge in report["edges"]
             if edge.start in broken["nodes"] or edge.end in broken["nodes"]}
    return sorted(facts)
