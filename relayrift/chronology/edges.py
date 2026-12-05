from dataclasses import dataclass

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
    edges = []
    if high is not None:
        edges.append(Edge(left, right, high, fact))
    if low is not None:
        edges.append(Edge(right, left, -low, fact))
    return tuple(edges)


def edge_set(snapshot):
    facts, held = snapshot["facts"], set(snapshot["held"])
    vertices = [REF] + [clock(row["id"]) for row in facts["clocks"]] + [event(row["id"]) for row in facts["events"]]
    edges = []
    for row in facts["events"]:
        observed, error = row["local"], row["error"]
        node = event(row["id"])
        edges.extend(interval(clock(row["clock"]), node, observed - error, observed + error, node))
    for kind, node_type in [("calibrations", clock), ("links", event)]:
        for row in facts[kind]:
            key = f"{kind}/{row['id']}"
            if key not in held:
                edges.extend(interval(node_type(row["left"]), node_type(row["right"]), row["low"], row["high"], key))
    return vertices, edges
