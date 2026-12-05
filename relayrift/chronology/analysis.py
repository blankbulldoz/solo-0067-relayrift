from ..errors import InputError
from .closure import Closure
from .conflict import negative_cycle
from .edges import REF, build_graph, event
from .intervals import order, range_between
from .segments import PHASE_LABEL


class Chronology:
    def __init__(self, snapshot):
        nodes, edges, self.plan = build_graph(snapshot)
        self.snapshot = snapshot
        self.events = {row["id"]: row for row in snapshot["facts"].get("events", [])}
        self.cycle = negative_cycle(nodes, edges)
        self.closure = None if self.cycle else Closure(nodes, edges)

    def report(self):
        if self.cycle:
            return {"status": "conflict", "cycle": [edge.record() for edge in self.cycle],
                    "total": sum(edge.weight for edge in self.cycle), "events": []}
        events = [{**row, **range_between(self.closure, REF, event(key))}
                  for key, row in self.events.items()]
        report = {"status": "ready", "events": events}
        if self.plan.active:
            assignments = self.plan.assignments
            for row in events:
                assignment = assignments.get(row["id"])
                if assignment is not None:
                    row["seq"] = assignment.seq
                    row["phase"] = assignment.phase
                    row["phase_text"] = PHASE_LABEL.get(assignment.phase, "归段未定")
                    row["segment_node"] = assignment.node
                    row["segment_rule"] = assignment.rule
            report["segments"] = self.plan.registry()
            report["notices"] = self.plan.notices
        return report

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
        result = {"status": order(bounds), **bounds,
                  "upper_proof": self.closure.path(source, target),
                  "lower_proof": self.closure.path(target, source)}
        if self.plan.active:
            left_assignment = self.plan.assignments[left]
            right_assignment = self.plan.assignments[right]
            unresolved = left_assignment.phase is None or right_assignment.phase is None
            result["attribution"] = "unresolved" if unresolved else "assigned"
            result["segments"] = {"left": left_assignment.public(),
                                  "right": right_assignment.public()}
            labels = dict(self.plan.node_labels)
            proofs = result["upper_proof"] + result["lower_proof"]
            for proof_edge in proofs:
                labels.setdefault(proof_edge["from"], proof_edge["from"])
                labels.setdefault(proof_edge["to"], proof_edge["to"])
            result["node_labels"] = labels
            if unresolved:
                result["notices"] = self.plan.pair_notices(left, right)
                # 紧界若经由“未判定段”共享节点推出，本质只是本机毫秒对照，
                # 归段材料不足时不得出具确定先后或同刻，改报归段未定并给提示。
                relies_on_unassigned = any(
                    "/unassigned" in node for edge in proofs for node in (edge["from"], edge["to"]))
                if relies_on_unassigned and result["status"] in {"before", "after", "equal"}:
                    result["status"] = "ambiguous"
                    result["ambiguous_reason"] = (
                        "至少一个事件无法归入跳变前段或新段，现有紧界依赖未判定段节点；"
                        "请按提示补齐采集序号或带段标记的校时后再核对。")
        return result
