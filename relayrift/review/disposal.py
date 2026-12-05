"""处置预演的求解核心：在仍参与的证据上寻找总代价最低的整束停用组合。

矛盾表现为约束图上的负权环；停用一个束即移除其全部条目对应的边。任何
环必落在同一个双连通分量内，因此先按双连通分量分解，再按共享束合并为
超分量分别求解。每个超分量先确认「停用全部可停用束」可行——若不可行，
剩下的环只含必保或未入束条目，整案确定无解；随后用分支限界证最优，
下界来自束不相交负环的装箱估计。平手时按束标识排序取字典序最小的组合。
交接窗口耗尽时保留已核实的可行处置与尚未闭合的代价界。
"""
import time

from ..chronology.conflict import negative_cycle

WINDOW_MS = 10_000


class Cutoff(Exception):
    """交接窗口耗尽。"""


class Deadline:
    def __init__(self, budget_ms, clock=time.monotonic):
        self.clock = clock
        self.end = clock() + budget_ms / 1000

    def check(self):
        if self.clock() >= self.end:
            raise Cutoff


def biconnected_blocks(node_count, pairs):
    """无向简单图的边双连通分解（Tarjan），返回简单边下标的块列表。"""
    adjacency = [[] for _ in range(node_count)]
    for sidx, (left, right) in enumerate(pairs):
        adjacency[left].append((right, sidx))
        adjacency[right].append((left, sidx))
    num = [0] * node_count
    low = [0] * node_count
    blocks = []
    counter = 0
    for root in range(node_count):
        if num[root]:
            continue
        counter += 1
        num[root] = low[root] = counter
        tree_edge = {root: None}
        edge_stack = []
        stack = [(root, iter(adjacency[root]))]
        while stack:
            node, pending = stack[-1]
            descended = False
            for neighbor, sidx in pending:
                if not num[neighbor]:
                    counter += 1
                    num[neighbor] = low[neighbor] = counter
                    tree_edge[neighbor] = sidx
                    edge_stack.append(sidx)
                    stack.append((neighbor, iter(adjacency[neighbor])))
                    descended = True
                    break
                if sidx != tree_edge[node] and num[neighbor] < num[node]:
                    low[node] = min(low[node], num[neighbor])
                    edge_stack.append(sidx)
            if descended:
                continue
            stack.pop()
            if not stack:
                break
            up = stack[-1][0]
            low[up] = min(low[up], low[node])
            if low[node] >= num[up]:
                block = []
                while edge_stack:
                    sidx = edge_stack.pop()
                    block.append(sidx)
                    if sidx == tree_edge[node]:
                        break
                blocks.append(block)
    return blocks


def partition(nodes, edges):
    """把边按双连通分量分组，返回（各分量的边下标列表，边下标→分量）。"""
    index = {node: i for i, node in enumerate(nodes)}
    simple = {}
    pairs = []
    edge_simple = []
    loops = []
    for eidx, edge in enumerate(edges):
        left, right = index[edge.start], index[edge.end]
        if left == right:
            loops.append(eidx)
            continue
        key = (left, right) if left < right else (right, left)
        if key not in simple:
            simple[key] = len(pairs)
            pairs.append(key)
        edge_simple.append((eidx, simple[key]))
    blocks = biconnected_blocks(len(nodes), pairs)
    grouped = [[] for _ in blocks]
    block_of_simple = {}
    for bidx, block in enumerate(blocks):
        for sidx in block:
            block_of_simple[sidx] = bidx
    for eidx, sidx in edge_simple:
        grouped[block_of_simple[sidx]].append(eidx)
    for eidx in loops:
        grouped.append([eidx])
    edge_block = {}
    for bidx, group in enumerate(grouped):
        for eidx in group:
            edge_block[eidx] = bidx
    return grouped, edge_block


def supercomponents(grouped, edge_block, edges, bundles):
    """按共享束把双连通分量并成超分量，返回（边下标，分量内可停用束）列表。"""
    parent = list(range(len(grouped)))

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    item_blocks = {}
    for eidx, edge in enumerate(edges):
        item_blocks.setdefault(edge.fact, set()).add(edge_block[eidx])
    for cost, items in bundles.values():
        touched = sorted({block for item in items for block in item_blocks.get(item, ())})
        for other in touched[1:]:
            first, second = find(touched[0]), find(other)
            if first != second:
                parent[first] = second
    members = {}
    for bidx in range(len(grouped)):
        members.setdefault(find(bidx), []).append(bidx)
    result = []
    for bidxs in members.values():
        owned = set(bidxs)
        edge_indices = sorted(eidx for bidx in bidxs for eidx in grouped[bidx])
        comp_bundles = {bid: spec for bid, spec in bundles.items()
                        if any(item_blocks.get(item, set()) & owned for item in spec[1])}
        result.append((edge_indices, comp_bundles))
    return result


class ComponentSearch:
    """单个超分量的分支限界搜索。"""

    def __init__(self, nodes, edges, bundles):
        self.nodes = nodes
        self.edges = edges
        self.bundles = bundles
        self.item_bundle = {}
        for bid, (cost, items) in bundles.items():
            for item in items:
                self.item_bundle[item] = bid
        self.best_cost = 0
        self.best_tuple = ()
        self.root_bound = 0
        self.frontier = None
        self.proven = False

    def cycle(self, disabled_items):
        active = [edge for edge in self.edges if edge.fact not in disabled_items]
        return negative_cycle(self.nodes, active)

    def packing_bound(self, disabled_items, disabled_bundles):
        """束不相交负环装箱下界：每个环至少需停用一个互不相同的束。"""
        bound = 0
        suppressed = set(disabled_items)
        pool = set(self.bundles) - set(disabled_bundles)
        while pool:
            cycle = self.cycle(suppressed)
            if not cycle:
                break
            cands = pool & {self.item_bundle[edge.fact] for edge in cycle if edge.fact in self.item_bundle}
            if not cands:
                break
            bound += min(self.bundles[bid][0] for bid in cands)
            pool -= cands
            for bid in cands:
                suppressed.update(self.bundles[bid][1])
        return bound

    def prepare(self):
        """可行性初查与初始可行处置；返回阻挡环（确定无解）或 None。"""
        all_items = {item for cost, items in self.bundles.values() for item in items}
        blocking = self.cycle(all_items)
        if blocking:
            return blocking
        incumbent = set(self.bundles)
        for bid in sorted(self.bundles):
            trial = incumbent - {bid}
            items = {item for other in trial for item in self.bundles[other][1]}
            if not self.cycle(items):
                incumbent = trial
        self.best_tuple = tuple(sorted(incumbent))
        self.best_cost = sum(self.bundles[bid][0] for bid in self.best_tuple)
        self.root_bound = self.packing_bound(set(), set())
        return None

    def prove(self, deadline):
        self.search(set(), set(), 0, deadline)
        self.proven = True

    def search(self, disabled_bundles, disabled_items, cost, deadline):
        deadline.check()
        cycle = self.cycle(disabled_items)
        if not cycle:
            chosen = tuple(sorted(disabled_bundles))
            if cost < self.best_cost or (cost == self.best_cost and chosen < self.best_tuple):
                self.best_cost, self.best_tuple = cost, chosen
            return
        bound = 0
        try:
            cands = sorted({self.item_bundle[edge.fact] for edge in cycle if edge.fact in self.item_bundle}
                           - disabled_bundles, key=lambda bid: (self.bundles[bid][0], bid))
            if not cands:
                return
            bound = self.packing_bound(disabled_items, disabled_bundles)
            if cost + bound > self.best_cost:
                return
            for bid in cands:
                if cost + bound > self.best_cost:
                    break
                self.search(disabled_bundles | {bid}, disabled_items | set(self.bundles[bid][1]),
                            cost + self.bundles[bid][0], deadline)
        except Cutoff:
            live = cost + bound
            if self.frontier is None or live < self.frontier:
                self.frontier = live
            raise


def witnesses(searches, deadline):
    """为最终处置中的每一束取一个见证环：只停用其余束时该环仍然成立。"""
    sources = []
    for search in searches:
        for bid in search.best_tuple:
            deadline.check()
            others = {item for other in search.best_tuple if other != bid
                      for item in search.bundles[other][1]}
            cycle = search.cycle(others)
            if cycle:
                sources.append({"bundle": bid, "total": sum(edge.weight for edge in cycle),
                                "cycle": [edge.record() for edge in cycle]})
    return sources


def solve(nodes, edges, bundles, budget_ms, clock=time.monotonic):
    """求解整卷最低代价处置。bundles 仅含可停用束：{标识: (代价, 条目元组)}。"""
    deadline = Deadline(budget_ms, clock)
    empty = {"disable": [], "cost": None, "lower_bound": None, "cost_proven": False,
             "components": 0, "sources": [], "sources_complete": False, "blocking": []}
    try:
        deadline.check()
    except Cutoff:
        return {"status": "no_feasible_within_window", **empty, "lower_bound": 0}
    if not negative_cycle(nodes, edges):
        return {"status": "optimal", **empty, "cost": 0, "lower_bound": 0,
                "cost_proven": True, "sources_complete": True}
    grouped, edge_block = partition(nodes, edges)
    searches = [ComponentSearch(nodes, [edges[eidx] for eidx in edge_indices], comp_bundles)
                for edge_indices, comp_bundles in supercomponents(grouped, edge_block, edges, bundles)]
    blocking = []
    for search in searches:
        cycle = search.prepare()
        if cycle:
            blocking.append(cycle)
    if blocking:
        return {"status": "infeasible", **empty, "components": len(searches),
                "sources_complete": True, "blocking": blocking}
    try:
        for search in searches:
            search.prove(deadline)
    except Cutoff:
        pass
    disable = sorted(bid for search in searches for bid in search.best_tuple)
    cost = sum(search.best_cost for search in searches)
    proven = all(search.proven for search in searches)
    lower = 0
    for search in searches:
        if search.proven:
            lower += search.best_cost
        else:
            live = search.frontier if search.frontier is not None else 0
            lower += min(search.best_cost, max(search.root_bound, live))
    try:
        sources = witnesses(searches, deadline)
        sources_complete = True
    except Cutoff:
        sources, sources_complete = [], False
    return {"status": "optimal" if proven else "feasible_unproven",
            "disable": disable, "cost": cost, "lower_bound": lower,
            "cost_proven": proven or lower == cost, "components": len(searches),
            "sources": sources, "sources_complete": sources_complete, "blocking": []}
