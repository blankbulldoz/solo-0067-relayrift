"""Joint witness search for cross-case recurrence reviews.

A binding picks, for every role in the review, one candidate event in the
folio's fixed revision.  A binding is a joint witness only when *all* role
difference conditions hold simultaneously under the same assignment.  Pairwise
solutions are never enough: candidate edges and condition edges accumulate in
one shared difference-constraint graph, and feasibility means that graph has
no negative cycle.

The revision's own evidence is closed once (Floyd-Warshall in
:class:`relayrift.chronology.closure.Closure`).  During the depth-first search
only a handful of edges are ever added, so closure updates are incremental:
repeated relaxation sweeps over the newly added edges against the current
distance matrix.  A condition is checked as soon as both of its roles have
been assigned, which prunes impossible branches long before the leaf.
"""
import time

from ..chronology.analysis import Chronology
from ..chronology.edges import clock, event as event_node
from ..errors import InputError

INF = 10 ** 15
CURSOR_VERSION = 1
WITNESS_CAP = 2
# Difference-constraint graphs here have at most a few hundred nodes; cap the
# relaxation passes well above the simple-path bound so termination is bounded
# while every consistent graph still reaches its fixed point.
SWEEP_CAP = 4096


def _base_chronology(snapshot):
    chronology = Chronology(snapshot)
    return (None, chronology.cycle) if chronology.cycle else (chronology, [])


def _negative_cycle(nodes, edges):
    """Bellman-Ford over the active edge list; returns the cycle edge records."""
    best = dict.fromkeys(nodes, 0)
    predecessor = {}
    count = len(nodes)
    for _ in range(count):
        changed = None
        for start, end, weight, fact in edges:
            value = best[start] + weight
            if value < best[end]:
                best[end] = value
                predecessor[end] = (start, end, weight, fact)
                changed = end
        if changed is None:
            return []
    for _ in range(count):
        changed = predecessor[changed][0]
    loop, cursor = [], changed
    while True:
        item = predecessor[cursor]
        loop.append({"from": item[0], "to": item[1], "upper": item[2], "fact": item[3]})
        cursor = item[0]
        if cursor == changed:
            return list(reversed(loop))


def _candidate_edges(event_row):
    observed, error = event_row["local"], event_row["error"]
    source = event_node(event_row["id"])
    owner = clock(event_row["clock"])
    return [(owner, source, observed + error, source),
            (source, owner, -(observed - error), source)]


def tighten(dist, node_ids, new_edges, work_edges):
    """Incrementally close ``new_edges`` over the existing distance matrix.

    Returns False when a negative diagonal appears.  ``work_edges`` keeps the
    tightest explicit edge per ordered pair for later cycle extraction.
    """
    n = len(node_ids)
    indexed = []
    for start, end, weight, fact in new_edges:
        i, j = node_ids[start], node_ids[end]
        kept = work_edges.get((start, end))
        if kept is None or weight < kept[0]:
            work_edges[(start, end)] = (weight, fact)
        if weight < dist[i][j]:
            dist[i][j] = weight
        indexed.append((i, j, weight))
    for _ in range(SWEEP_CAP):
        changed = False
        for u, v, weight in indexed:
            for a in range(n):
                prefix = dist[a][u]
                if prefix >= INF:
                    continue
                row = dist[a]
                suffix_row = dist[v]
                for b in range(n):
                    hop = suffix_row[b]
                    if hop >= INF:
                        continue
                    candidate = prefix + weight + hop
                    if candidate < row[b]:
                        row[b] = candidate
                        changed = True
            if dist[u][u] < 0 or dist[v][v] < 0:
                return False
        if not changed:
            return True
    return not any(dist[i][i] < 0 for i in range(n))


def _material_report(kind, reason, **extra):
    return {"status": "complete", "material": kind, "reason": reason,
            "nodes_visited": 0, "leaves_checked": 0, "elapsed_ms": 0,
            "witnesses": [], "violations": [], "violation_total": 0, **extra}


def evaluate_folio(review, entry, snapshot, time_budget=8.0, max_nodes=None, cursor=None):
    """Run (or resume) the joint-binding search for one fixed revision."""
    roles = review["roles"]
    conditions = review["conditions"]
    chronology, base_cycle = _base_chronology(snapshot)
    if chronology is None:
        return _material_report("conflict", "指定修订自身存在矛盾环，时序推断暂停",
                                cycle=[edge.record() for edge in base_cycle])
    events = {row["id"]: row for row in snapshot["facts"]["events"]}
    missing = sorted({event_id for role in roles
                      for event_id in entry["candidates"][role] if event_id not in events})
    if missing:
        return _material_report("incomplete", "候选事件在指定修订中缺失，材料不足",
                                missing_events=missing)

    base = chronology.closure
    node_ids = base.ids
    base_dist = [row[:] for row in base.distances]
    choices_per_role = [entry["candidates"][role] for role in roles]
    depth = len(roles)
    event_edges = {event_id: _candidate_edges(events[event_id])
                   for options in choices_per_role for event_id in options}
    # Conditions become checkable once both endpoint roles are assigned.
    pending = {level: [condition for condition in conditions
                       if roles.index(condition["left"]) <= level
                       and roles.index(condition["right"]) <= level]
               for level in range(depth)}

    started = time.perf_counter()
    deadline = started + max(0.05, time_budget)
    node_cap = max_nodes if max_nodes is not None else 10 ** 9

    # ``visits``/``leaves`` are cumulative across calls (for the handoff
    # report); ``call_visits`` meters only this call's new nodes against the
    # per-call budget, so replaying the saved prefix never consumes budget.
    visits = leaves = 0
    call_visits = 0
    witnesses, violations = [], []
    violation_total = 0
    replay = None
    if cursor is not None:
        if cursor.get("version") != CURSOR_VERSION or len(cursor.get("path", ())) != depth:
            raise InputError("复核续查游标与当前角色结构不一致")
        saved = cursor["path"]
        if any(not 0 <= value <= len(choices_per_role[k]) for k, value in enumerate(saved)):
            raise InputError("复核续查游标超出候选范围")
        replay = list(saved)
        visits = int(cursor.get("nodes_visited", 0))
        leaves = int(cursor.get("leaves_checked", 0))
        witnesses = [dict(item) for item in cursor.get("witnesses", [])][:WITNESS_CAP]
        violations = [dict(item) for item in cursor.get("violations", [])][:8]
        # The rejection total carried in the cursor survives across calls.
        violation_total = int(cursor.get("violation_total", len(violations)))

    def timed_out():
        return call_visits >= node_cap or time.perf_counter() >= deadline

    def record_violation(work_edges, partial, failed_condition=None):
        # Keep representative rejections with their cycles; the running total
        # is carried across calls through the saved cursor.
        nonlocal violation_total
        violation_total += 1
        if len(violations) < 8:
            edges = [(start, end, weight, fact)
                     for (start, end), (weight, fact) in work_edges.items()]
            cycle = _negative_cycle(node_ids, edges) if edges else []
            record = {"partial": dict(partial), "cycle": cycle}
            if failed_condition is not None:
                record["condition"] = failed_condition["id"]
            violations.append(record)

    def condition_edges(condition, assignment):
        left_event = events[assignment[condition["left"]]]
        right_event = events[assignment[condition["right"]]]
        source, target = event_node(left_event["id"]), event_node(right_event["id"])
        fact = f"condition/{condition['id']}"
        return [(source, target, condition["high"], fact),
                (target, source, -condition["low"], fact)]

    # Build the initial frame stack.  Without a cursor this is just the empty
    # root frame.  With a cursor, ``path[k]`` is the interrupted frame's "next
    # candidate index" at depth k.  We replay the active prefix by descending:
    # at depth k the already-taken choice is path[k]-1, and the new child frame
    # starts at path[k+1].  Frames whose saved index is 0 were never entered.
    frames = [{"dist": [row[:] for row in base_dist], "work": {},
               "assignment": {}, "cursor": replay[0] if replay is not None else 0}]
    if replay is not None:
        for level in range(depth):
            idx = replay[level]
            if idx == 0:
                break  # this depth and all below it are unexplored
            parent = frames[-1]
            event_id = choices_per_role[level][idx - 1]
            child_dist = [row[:] for row in parent["dist"]]
            child_work = dict(parent["work"])
            child_assignment = dict(parent["assignment"])
            child_assignment[roles[level]] = event_id
            ok = tighten(child_dist, node_ids, event_edges[event_id], child_work)
            if ok:
                for condition in pending[level]:
                    if not tighten(child_dist, node_ids,
                                   condition_edges(condition, child_assignment), child_work):
                        ok = False
                        break
            if not ok:
                # The saved choice at this depth was rejected in the earlier
                # call.  Keep the parent frame at its cursor so the main loop
                # retries the next candidate instead of rebuilding a dead branch.
                parent["cursor"] = idx
                break
            next_index = replay[level + 1] if level + 1 < depth else 0
            frames.append({"dist": child_dist, "work": child_work,
                           "assignment": child_assignment, "cursor": next_index})
    interrupted = False
    while frames:
        level = len(frames) - 1
        frame = frames[-1]
        if level == depth:
            # Reaching the leaf means every condition edge already entered the
            # same graph without creating a negative cycle: a joint witness.
            leaves += 1
            witnesses.append({"binding": dict(frame["assignment"])})
            if len(witnesses) >= WITNESS_CAP:
                break
            frames.pop()
            continue
        options = choices_per_role[level]
        if frame["cursor"] >= len(options):
            frames.pop()
            continue
        # The saved prefix was rebuilt before the loop, so every expansion here
        # is a genuinely new node subject to the time and node budgets.
        if timed_out():
            interrupted = True
            break
        choice = frame["cursor"]
        frame["cursor"] += 1
        visits += 1
        call_visits += 1
        event_id = options[choice]
        child_dist = [row[:] for row in frame["dist"]]
        child_work = dict(frame["work"])
        child_assignment = dict(frame["assignment"])
        child_assignment[roles[level]] = event_id
        failed_condition = None
        ok = tighten(child_dist, node_ids, event_edges[event_id], child_work)
        if ok:
            for condition in pending[level]:
                if not tighten(child_dist, node_ids,
                               condition_edges(condition, child_assignment), child_work):
                    failed_condition = condition
                    ok = False
                    break
        if not ok:
            record_violation(child_work, child_assignment, failed_condition)
            continue
        frames.append({"dist": child_dist, "work": child_work,
                       "assignment": child_assignment, "cursor": 0})

    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    result = {
        "status": "interrupted" if interrupted else "complete",
        "material": "usable",
        "nodes_visited": visits,
        "leaves_checked": leaves,
        "elapsed_ms": elapsed_ms,
        "witnesses": witnesses[:WITNESS_CAP],
        "witness_count_known": not interrupted and len(witnesses) < WITNESS_CAP,
        "violations": violations[:8],
        "violation_total": violation_total,
    }
    if interrupted:
        path = [frame["cursor"] for frame in frames]
        path += [0] * (depth - len(path))
        result["cursor"] = {"version": CURSOR_VERSION, "path": path,
                            "nodes_visited": visits, "leaves_checked": leaves,
                            "witnesses": witnesses[:WITNESS_CAP],
                            "violations": violations[:8],
                            "violation_total": violation_total}
    if violations:
        result["first_violation"] = violations[0]
    return result
