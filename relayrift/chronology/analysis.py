from ..errors import InputError
from .closure import Closure
from .conflict import negative_cycle
from .edges import REF, edge_set, event
from .intervals import order, range_between


class Chronology:
    def __init__(self, snapshot):
        nodes, edges = edge_set(snapshot)
        self.snapshot = snapshot
        self.nodes = nodes
        self.edges = edges
        self.events = {row["id"]: row for row in snapshot["facts"]["events"]}
        self.cycle = negative_cycle(nodes, edges)
        self.closure = None if self.cycle else Closure(nodes, edges)

    def report(self):
        if self.cycle:
            return {"status": "conflict", "cycle": [edge.record() for edge in self.cycle],
                    "total": sum(edge.weight for edge in self.cycle), "events": []}
        events = [{**row, **range_between(self.closure, REF, event(key))} for key, row in self.events.items()]
        return {"status": "ready", "events": events}

    def pair(self, left, right, missing=False):
        if left == right:
            raise InputError("比对需要两个不同事件")
        if left not in self.events or right not in self.events:
            if missing:
                return {"status": "missing"}
            raise InputError("指定事件不在此修订中")
        if self.cycle:
            return {"status": "conflict"}
        source, target = event(left), event(right)
        bounds = range_between(self.closure, source, target)
        return {"status": order(bounds), **bounds,
                "upper_proof": self.closure.path(source, target),
                "lower_proof": self.closure.path(target, source)}
