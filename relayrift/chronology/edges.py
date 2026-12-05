from dataclasses import dataclass

from .segments import SegmentPlan, segment_node, unassigned_node

REF = "clock/ref"


def clock(identity):
    return f"clock/{identity}"


def event(identity):
    return f"event/{identity}"


@dataclass(frozen=True)
class Edge:
    start: str
    end: str
    weight: int
    fact: str

    def record(self):
        return {"from": self.start, "to": self.end, "upper": self.weight, "fact": self.fact}


def interval(left, right, low, high, fact):
    return Edge(left, right, high, fact), Edge(right, left, -low, fact)


def build_graph(snapshot):
    """Compile facts into (vertices, edges, segment_plan).

    旧材料（无 jumps、无段标记校时）解析出的节点与边和基线完全相同；
    跳变钟域的事件改挂到 ``seg/<clock>/pre|post`` 段节点，未归段事件挂到
    ``seg/<clock>/unassigned``，未标明约束段的校时不参与求界并由 plan 出提示。
    """
    facts, held = snapshot["facts"], set(snapshot["held"])
    plan = SegmentPlan(facts, held)
    vertices = [REF]
    for row in facts.get("clocks", []):
        cid = row["id"]
        state = plan.clock_state(cid)
        if state["kind"] == "single":
            vertices.append(clock(cid))
        else:
            vertices.append(segment_node(cid, "pre"))
            vertices.append(segment_node(cid, "post"))
            if plan.has_unassigned(cid):
                vertices.append(unassigned_node(cid))
    vertices.extend(event(row["id"]) for row in facts.get("events", []))
    edges = []
    for row in facts.get("events", []):
        node = event(row["id"])
        attach = plan.event_node(row)
        edges.extend(interval(attach, node, row["local"] - row["error"],
                              row["local"] + row["error"], node))
    for row in facts.get("calibrations", []):
        key = f"calibrations/{row['id']}"
        if key in held:
            continue
        endpoints = plan.calibration_nodes(row)
        if endpoints is None:
            continue
        left_node, right_node = endpoints
        edges.extend(interval(left_node, right_node, row["low"], row["high"], key))
    for row in facts.get("links", []):
        key = f"links/{row['id']}"
        if key in held:
            continue
        edges.extend(interval(event(row["left"]), event(row["right"]),
                              row["low"], row["high"], key))
    return vertices, edges, plan


def edge_set(snapshot):
    vertices, edges, _plan = build_graph(snapshot)
    return vertices, edges
