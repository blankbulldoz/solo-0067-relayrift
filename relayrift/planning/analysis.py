"""Exact worst-case reply evaluation for one probe selection.

Evidence compiles to integer difference constraints ``offset[v] - offset[u] <= w``.
Floyd–Warshall gives the tightest possible difference between any two clock
domains; a negative cycle means the selected evidence cannot hold together.
Unanchored clocks have no path to the reference and keep an unbounded range —
they are never forced to zero.

A reply tier adds the two edges of its integer window.  One *reply world* is the
original evidence plus exactly one tier per selected probe.  A world is kept
unless its closure has a negative cycle; a compatible world that admits a tie
stays in the enumeration, because "same instant" is an allowed unresolved case.

A dispute is *guaranteed* for a selection when no compatible reply world leaves
both orders possible.  Per world the verdict is one of:

* ``before`` / ``after``: every admissible value is strictly on one side;
* ``before-or-equal`` / ``after-or-equal``: the only non-strict value is zero,
  the permitted simultaneous case, reported as an allowed unresolved outcome;
* ``equal``: zero is the only admissible value;
* ``open``: both strict orders remain possible and the reply does not decide.

Worlds that prove different directions still count: whichever reply arrives
tells the operator which strict order holds, so the evidence plus that reply
force an answer.  Only an ``open`` world breaks the guarantee.

Clock domains split into components that the original evidence does not cross.
Selected probes may bridge components; merged groups are independent, so the
joint reply worlds are products and per-dispute guarantees add up over groups.
"""

from itertools import product

from ..errors import InputError
from .graph import closure, interval_edges, shortest_path
from .tiers import edges as tier_edges


class ReplyAnalysis:
    def __init__(self, facts, held, probes):
        self.facts = facts
        self.held = set(held)
        self.catalog = {row["id"]: row for row in probes}
        self.events = {row["id"]: row for row in facts["events"]}
        self.nodes, self.edges = self._evidence()
        self.index = {node: number for number, node in enumerate(self.nodes)}
        self.base = closure(self.nodes, self.edges)
        if self.base is None:
            raise InputError("原证据已互相矛盾，无法规划探针")
        self.feasible = {row["id"]: [entry for entry in row["tiers"] if self._possible(row, entry)]
                         for row in probes}
        self.components = self._components()
        self.component_of = {}
        for number, group in enumerate(self.components):
            for node in group:
                self.component_of[node] = number
        self._cache = {}

    # ------------------------------------------------------------- evidence
    def _evidence(self):
        nodes = sorted(row["id"] for row in self.facts["clocks"])
        if any(row["left"] == "ref" or row["right"] == "ref" for row in self.facts["calibrations"]):
            nodes.append("ref")
        edges = []
        for row in self.facts["calibrations"]:
            if f"calibrations/{row['id']}" in self.held:
                continue
            edges.extend(interval_edges(row["left"], row["right"], row["low"], row["high"],
                                        f"calibrations/{row['id']}"))
        for row in self.facts["links"]:
            if f"links/{row['id']}" in self.held:
                continue
            left, right = self.events.get(row["left"]), self.events.get(row["right"])
            if left is None or right is None:
                continue
            low = row["low"] - right["local"] + left["local"] - left["error"] - right["error"]
            high = row["high"] - right["local"] + left["local"] + left["error"] + right["error"]
            edges.extend(interval_edges(left["clock"], right["clock"], low, high, f"links/{row['id']}"))
        return nodes, edges

    def _components(self):
        parent = {node: node for node in self.nodes}

        def root(node):
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        def union(left, right):
            a, b = root(left), root(right)
            if a != b:
                parent[a] = b

        for start, end, _w, _f in self.edges:
            union(start, end)
        groups = {}
        for node in self.nodes:
            groups.setdefault(root(node), set()).add(node)
        return [sorted(group) for group in sorted(groups.values(), key=lambda item: sorted(item))]

    def _edges_inside(self, group):
        chosen = set(group)
        return [edge for edge in self.edges if edge[0] in chosen and edge[1] in chosen]

    # ------------------------------------------------------------- distances
    def distance(self, matrix, start, end):
        if start == end:
            return 0
        return matrix[self.index[start]][self.index[end]]

    def bounds(self, matrix, left, right):
        reverse = self.distance(matrix, right, left)
        low = None if reverse is None else -reverse
        return low, self.distance(matrix, left, right)

    def _possible(self, probe, entry):
        low, high = self.bounds(self.base, probe["left"], probe["right"])
        if entry["high"] is not None and low is not None and entry["high"] < low:
            return False
        if entry["low"] is not None and high is not None and entry["low"] > high:
            return False
        return True

    # --------------------------------------------------------------- grouping
    def groups_for(self, selection):
        parent = {number: number for number in range(len(self.components))}
        members = {number: list(group) for number, group in enumerate(self.components)}

        def root(number):
            while parent[number] != number:
                parent[number] = parent[parent[number]]
                number = parent[number]
            return number

        for key in sorted(selection):
            probe = self.catalog[key]
            a, b = root(self.component_of[probe["left"]]), root(self.component_of[probe["right"]])
            if a != b:
                parent[a] = b
                members[b].extend(members.pop(a))
        merged = {}
        for number in members:
            merged[root(number)] = sorted(members[number])
        return [group for group in sorted(merged.values(), key=lambda item: item[0])]

    def probes_in(self, group, selection):
        chosen = set(group)
        return [key for key in sorted(selection)
                if self.catalog[key]["left"] in chosen and self.catalog[key]["right"] in chosen]

    # ---------------------------------------------------------------- worlds
    def _group_worlds(self, group, probe_ids):
        probes = [self.catalog[key] for key in probe_ids]
        lists = [self.feasible[key] for key in probe_ids]
        if any(not items for items in lists):
            return []
        worlds = []
        for entries in product(*lists):
            edges = self._edges_inside(group)
            for probe, entry in zip(probes, entries):
                edges.extend(tier_edges(entry, probe["left"], probe["right"], probe["id"]))
            matrix = closure(group, edges)
            if matrix is not None:
                worlds.append((tuple((probe["id"], entry) for probe, entry in zip(probes, entries)),
                               matrix, edges))
        return worlds

    def all_worlds(self, selection):
        groups = self.groups_for(selection)
        for group in groups:
            for replies, matrix, _edges in self._group_worlds(group, self.probes_in(group, selection)):
                yield replies, matrix

    def group_eval(self, group, probe_ids, disputes):
        key = (tuple(group), tuple(probe_ids), tuple(tuple(item) for item in disputes))
        if key in self._cache:
            return self._cache[key]
        worlds = self._group_worlds(group, probe_ids)
        declared = 1
        for probe_id in probe_ids:
            declared *= len(self.feasible[probe_id])
        result = {"guaranteed": 0, "unresolved": [], "basis": {},
                  "compatible": len(worlds), "worlds": declared, "worst_world": None}
        if not worlds:
            for dispute in disputes:
                result["unresolved"].append(_unresolved(list(dispute), "conflict"))
            self._cache[key] = result
            return result
        pairs = [tuple(item) for item in disputes]
        records = {pair: _world_records(worlds, self, pair, group) for pair in pairs}
        resolved = [pair for pair in pairs if _decided(records[pair])]
        result["guaranteed"] = len(resolved)
        worst = next((number for number in range(len(worlds)
                     ) if any(records[pair]["classes"][number] == "open" for pair in pairs)), None)
        result["worst_world"] = None if worst is None else {
            "replies": _tuple(worlds[worst][0]),
            "open": {_key(pair): records[pair]["classes"][worst] == "open"
                     for pair in pairs},
        }
        for pair, record in records.items():
            if _decided(record):
                result["basis"][pair] = _basis(record, len(worlds), self, group, pair)
            else:
                result["unresolved"].append(_unresolved(
                    list(pair), "mixed" if any(name != "open" for name in record["classes"]) else "open",
                    record["minimum"], record["maximum"],
                    _tuple(_extreme_witness(record, "minimum")),
                    _tuple(_extreme_witness(record, "maximum"))))
        self._cache[key] = result
        return result

    # --------------------------------------------------------------- metrics
    def dispute_bounds(self, matrix, dispute, group):
        left, right = self.events[dispute[0]], self.events[dispute[1]]
        clip = right["local"] - left["local"]
        slack = left["error"] + right["error"]
        i, j = group.index(left["clock"]), group.index(right["clock"])
        forward = 0 if i == j else matrix[i][j]
        backward = 0 if i == j else matrix[j][i]
        low = None if backward is None else -backward + clip - slack
        high = None if forward is None else forward + clip + slack
        return {"minimum": low, "maximum": high}

    def validate(self, disputes):
        for key, probe in self.catalog.items():
            if probe["left"] == probe["right"]:
                raise InputError(f"探针 {key} 测的是同一钟域，偏移差恒为零")
        for dispute in disputes:
            for event in dispute:
                if event not in self.events:
                    raise InputError(f"争议引用了不存在的目击事件 {event}")

    def evaluate(self, selection, disputes):
        groups = self.groups_for(selection)
        location = {}
        for number, group in enumerate(groups):
            for node in group:
                location[node] = number
        placed, cross = {}, []
        for dispute in disputes:
            a = location.get(self.events[dispute[0]]["clock"])
            b = location.get(self.events[dispute[1]]["clock"])
            if a is None or b is None or a != b:
                cross.append(dispute)
            else:
                placed.setdefault(a, []).append(dispute)
        totals = {"guaranteed": 0, "unresolved": [], "basis": {},
                  "compatible": 1, "worlds": 1, "groups": len(groups)}
        for number, group in enumerate(groups):
            probe_ids = self.probes_in(group, selection)
            result = self.group_eval(group, probe_ids, tuple(placed.get(number, [])))
            totals["guaranteed"] += result["guaranteed"]
            totals["unresolved"].extend(result["unresolved"])
            totals["basis"].update(result["basis"])
            totals["compatible"] *= result["compatible"]
            totals["worlds"] *= result["worlds"]
        for dispute in cross:
            totals["unresolved"].append(_unresolved(list(dispute), "open"))
        return totals


def _key(pair):
    return f"{pair[0]}/{pair[1]}"


def _world_records(worlds, analysis, dispute, group):
    """Classify every reply world for one dispute, keeping world order."""
    classes, results, witnesses, edges_list = [], [], [], []
    minimum = maximum = None
    for replies, matrix, edges in worlds:
        result = analysis.dispute_bounds(matrix, dispute, group)
        results.append(result)
        witnesses.append(replies)
        edges_list.append(edges)
        low, high = result["minimum"], result["maximum"]
        classes.append(_classify(low, high))
        if low is not None and (minimum is None or low < minimum):
            minimum = low
        if high is not None and (maximum is None or maximum > maximum):
            maximum = high
    return {"classes": classes, "results": results, "witnesses": witnesses, "edges": edges_list,
            "minimum": minimum, "maximum": maximum}


def _worst_before(record):
    strict = [number for number, name in enumerate(record["classes"]) if name == "before"]
    loose = [number for number, name in enumerate(record["classes"]) if name == "before-or-equal"]
    pool = strict or loose
    return min(pool, key=lambda number: record["results"][number]["minimum"])


def _worst_after(record):
    strict = [number for number, name in enumerate(record["classes"]) if name == "after"]
    loose = [number for number, name in enumerate(record["classes"]) if name == "after-or-equal"]
    pool = strict or loose
    return max(pool, key=lambda number: record["results"][number]["maximum"])


def _extreme_witness(record, which):
    """Reply world attaining the tightest minimum (or maximum) on record."""
    values = record["results"]
    if which == "minimum":
        usable = [number for number, row in enumerate(values) if row["minimum"] is not None]
        return record["witnesses"][min(usable, key=lambda number: values[number]["minimum"])] if usable else None
    usable = [number for number, row in enumerate(values) if row["maximum"] is not None]
    return record["witnesses"][max(usable, key=lambda number: values[number]["maximum"])] if usable else None


def _classify(low, high):
    """Direction a reply world certifies.

    ``open`` means the world leaves both signs possible: the reply cannot tell
    the order.  ``before``/``after`` mean every admissible value lies strictly on
    one side.  ``before-or-equal`` etc. mean the only non-strict admissible
    value is zero; that is the permitted simultaneous case, reported as an
    allowed unresolved outcome, not a guarantee failure.  ``equal`` means zero
    is the only admissible value.
    """
    negative = low is None or low < 0
    positive = high is None or high > 0
    if negative and positive:
        return "open"
    if low == 0 and high == 0:
        return "equal"
    if low == 0:
        return "before-or-equal"
    if high == 0:
        return "after-or-equal"
    if low is not None and low > 0:
        return "before"
    if high is not None and high < 0:
        return "after"
    return "open"


def _decided(record):
    """Guaranteed if no compatible world leaves both orders possible."""
    return "open" not in record["classes"]


def _status(record):
    if "before" in record["classes"] and "after" in record["classes"]:
        return "either"
    if "before" in record["classes"]:
        return "before"
    if "after" in record["classes"]:
        return "after"
    if "before-or-equal" in record["classes"] and "after-or-equal" in record["classes"]:
        return "either"
    if "before-or-equal" in record["classes"]:
        return "before-or-equal"
    if "after-or-equal" in record["classes"]:
        return "after-or-equal"
    return "equal"


def _basis(record, world_count, analysis, group, dispute):
    """Witness world plus the tight path that fixes the proving endpoint.

    ``before`` needs the lower bound to stay positive, so the binding world is
    the one with the *smallest minimum* among the worlds that prove ``before``;
    ``after`` needs the upper bound to stay negative, so it is the one with the
    *largest maximum* among the worlds that prove ``after``.  Worlds that only
    allow equality are admissible, so they are checked separately and never
    used as the witness.
    """
    status = _status(record)
    if status in ("before", "before-or-equal"):
        index = _worst_before(record)
        witness, edges = record["witnesses"][index], record["edges"][index]
        start, target = analysis.events[dispute[1]]["clock"], analysis.events[dispute[0]]["clock"]
    elif status in ("after", "after-or-equal"):
        index = _worst_after(record)
        witness, edges = record["witnesses"][index], record["edges"][index]
        start, target = analysis.events[dispute[0]]["clock"], analysis.events[dispute[1]]["clock"]
    else:
        witness, edges, start, target = None, None, None, None
    path = None
    if edges is not None and start in group and target in group:
        matrix = closure(group, edges)
        if matrix is not None:
            path = shortest_path(group, edges, matrix, start, target)
    return {"status": status, "classes": _tally(record["classes"]),
            "minimum": _min([row["minimum"] for row in record["results"]]),
            "maximum": _max([row["maximum"] for row in record["results"]]),
            "witness": _tuple(witness), "worlds": world_count,
            "allowed_tie": any(name in ("before-or-equal", "after-or-equal", "equal")
                               for name in record["classes"]),
            "proof": path or []}


def _tally(classes):
    names = ("before", "after", "before-or-equal", "after-or-equal", "equal", "open")
    return {name: classes.count(name) for name in names}


def _min(values):
    values = [value for value in values if value is not None]
    return min(values) if values else None


def _max(values):
    values = [value for value in values if value is not None]
    return max(values) if values else None


def _unresolved(dispute, status, minimum=None, maximum=None, low_reply=None, high_reply=None,
                 low_bounds=None, high_bounds=None):
    return {"pair": list(dispute), "status": status, "minimum": minimum, "maximum": maximum,
            "low_witness": low_reply, "high_witness": high_reply,
            "low_bounds": low_bounds, "high_bounds": high_bounds}


def _tuple(replies):
    if replies is None:
        return None
    return [{"probe": key, "reply": entry["code"], "low": entry["low"], "high": entry["high"]}
            for key, entry in replies]
