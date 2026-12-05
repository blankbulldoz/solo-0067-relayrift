"""采集段：同一钟域内因事故中重新校时、本机毫秒向后跳变而形成的偏移分段。

基线语义里一个钟域只有一个固定校时偏移，整卷所有事件都挂在 ``clock/<id>``
节点上。r005 扩展在不改变旧材料口径的前提下增加：

* 事件可选 ``seq``：同一钟域内的采集序号（主机采集顺序）；
* ``facts.jumps`` 跳变证据：每条给出 ``clock`` 与明确的跳变起始序号 ``seq``。
  约定 ``seq == 跳变起始序号`` 的观测归**新段（post）**，``seq < J`` 归
  **跳变前段（pre）**；
* 校时证据可选 ``left_segment`` / ``right_segment``（``pre`` / ``post``），
  标明它约束的是哪一个采集段的钟域偏移。

没有跳变证据、也没有段标记校时的卷走整域单节点路径，图节点、边与结果与
基线逐字节一致，旧交接件因此仍可独立复算。
"""
from dataclasses import dataclass

PRE = "pre"
POST = "post"
PHASES = (PRE, POST)
PHASE_TEXT = {PRE: "跳变前段", POST: "跳变新段", "main": "整域单段"}
PHASE_LABEL = {**PHASE_TEXT, None: "归段未定"}
PHASE_RULE = {
    PRE: "采集序号 seq < 跳变起始序号 J",
    POST: "采集序号 seq ≥ J（起始序号 J 的观测归新段）",
}
UNASSIGNED = "unassigned"
REF_NODE = "clock/ref"


def clock_node(clock_id):
    return f"clock/{clock_id}"


def segment_node(clock_id, phase):
    return f"seg/{clock_id}/{phase}"


def unassigned_node(clock_id):
    return f"seg/{clock_id}/{UNASSIGNED}"


@dataclass
class Assignment:
    event_id: str
    label: str
    clock: str
    clock_label: str
    seq: int | None
    phase: str | None
    node: str
    rule: str | None = None
    detail: str | None = None

    def public(self):
        return {"event": self.event_id, "label": self.label, "clock": self.clock,
                "clock_label": self.clock_label, "seq": self.seq, "phase": self.phase,
                "phase_text": PHASE_LABEL.get(self.phase, "归段未定"),
                "node": self.node, "rule": self.rule, "detail": self.detail}


class SegmentPlan:
    """从规范化事实推导每个事件/校时端点所属采集段，并产出归段提示。"""

    def __init__(self, facts, held=()):
        self.facts = facts
        self.held = set(held or ())
        self.clocks = {row["id"]: row for row in facts.get("clocks", [])}
        self.jumps = list(facts.get("jumps", []))
        self.jump_by_clock: dict[str, list[dict]] = {}
        for jump in self.jumps:
            self.jump_by_clock.setdefault(jump["clock"], []).append(jump)
        self.notices: list[dict] = []
        self.assignments: dict[str, Assignment] = {}
        self.node_labels: dict[str, str] = {REF_NODE: "参考零点 ref"}
        self._states: dict[str, dict] = {}
        self._build_states()
        self._assign_events()
        self._check_calibrations()
        self._build_labels()

    # ---- 钟域跳变状态 -------------------------------------------------

    def clock_state(self, clock_id):
        return self._states[clock_id]

    def _build_states(self):
        for clock_id, clock in self.clocks.items():
            jumps = self.jump_by_clock.get(clock_id, [])
            if not jumps:
                self._states[clock_id] = {"kind": "single", "jump": None, "boundary": None}
                continue
            seqs = sorted({jump["seq"] for jump in jumps})
            if len(seqs) == 1:
                boundary = seqs[0]
                self._states[clock_id] = {"kind": "split", "jump": jumps[0],
                                          "jumps": jumps, "boundary": boundary}
            else:
                self._states[clock_id] = {"kind": "conflict", "jump": None,
                                          "jumps": jumps, "boundary": None, "seqs": seqs}
                self.notices.append({
                    "code": "jump-conflict", "severity": "warning",
                    "target": f"clock/{clock_id}",
                    "message": f"钟域「{clock['label']}」登记了 {len(jumps)} 条跳变证据，"
                              f"跳变起始序号不一致：{self._jump_summary(jumps)}，无法唯一划分采集段。",
                    "hint": "请现场核对重新校时回执与主机采集序号，确认唯一的跳变起始序号；"
                            "核对后通过值班台导入钉住正确边界的新材料卷。边界唯一前，该钟域事件"
                            "只给出本机毫秒对照，不出具跨段先后。",
                })

    @staticmethod
    def _jump_summary(jumps):
        return "、".join(f"{j['id']}@seq {j['seq']}" for j in sorted(jumps, key=lambda j: j["id"]))

    def has_unassigned(self, clock_id):
        return any(a.clock == clock_id and a.phase is None for a in self.assignments.values())

    # ---- 事件归段 -----------------------------------------------------

    def _assign_events(self):
        for row in self.facts.get("events", []):
            cid = row["clock"]
            clock = self.clocks.get(cid, {"id": cid, "label": cid})
            state = self._states.get(cid, {"kind": "single"})
            seq = row.get("seq")
            if state["kind"] == "single":
                phase, node, rule = "main", clock_node(cid), "该钟域无跳变证据，整域一个钟域偏移"
                detail = None
            elif state["kind"] == "conflict":
                phase, node, rule = None, unassigned_node(cid), "跳变起始序号互相矛盾，归段待定"
                detail = "存在互相冲突的跳变证据"
            elif seq is None:
                phase, node, rule = None, unassigned_node(cid), "事件缺少采集序号，无法与跳变起始序号比较"
                detail = f"跳变起始序号 J={state['boundary']}"
                self.notices.append({
                    "code": "event-seq-missing", "severity": "warning",
                    "target": f"event/{row['id']}",
                    "message": f"事件「{row['label']}」（{row['id']}）属于发生重新校时的钟域"
                              f"「{clock['label']}」，但材料没有给出采集序号，无法判定它在跳变前还是跳变后。",
                    "hint": f"请回 {clock['label']} 主机的采集日志核对该观测的采集序号（跳变起始序号 "
                            f"J={state['boundary']}：seq<J 归前段，seq≥J 归新段，J 本身归新段）；"
                            "然后以新事件编号补交带 seq 的观测并附链路，原事件保留为未归段记录。",
                })
            elif seq < state["boundary"]:
                phase, node = PRE, segment_node(cid, PRE)
                rule = PHASE_RULE[PRE]
                detail = f"seq={seq} < J={state['boundary']}"
            else:
                phase, node = POST, segment_node(cid, POST)
                rule = PHASE_RULE[POST]
                detail = f"seq={seq} ≥ J={state['boundary']}（起始序号观测归新段）"
            assignment = Assignment(row["id"], row["label"], cid, clock["label"], seq,
                                   phase, node, rule, detail)
            self.assignments[row["id"]] = assignment

    def event_node(self, event_row):
        return self.assignments[event_row["id"]].node

    # ---- 校时证据归段 -------------------------------------------------

    def _endpoint_node(self, cal, side):
        clock_id = cal[side]
        phase = cal.get(f"{side}_segment")
        if clock_id == "ref":
            return clock_node("ref")
        state = self._states.get(clock_id, {"kind": "single"})
        if phase is not None:
            if state["kind"] == "split":
                return segment_node(clock_id, phase)
            # 冲突状态下段边界不可信：该条校时不参与求界并提示
            return None
        if state["kind"] == "single":
            return clock_node(clock_id)
        # 跳变钟域上的裸钟域端点：未标明约束段
        return None

    def _check_calibrations(self):
        for cal in self.facts.get("calibrations", []):
            key = f"calibrations/{cal['id']}"
            if key in self.held:
                continue
            for side in ("left", "right"):
                clock_id = cal[side]
                phase = cal.get(f"{side}_segment")
                if clock_id == "ref" or phase is not None:
                    continue
                state = self._states.get(clock_id)
                if state is None or state["kind"] == "single":
                    continue
                clock = self.clocks.get(clock_id, {"label": clock_id})
                if state["kind"] == "conflict":
                    code, message, hint = (
                        "calibration-segment-conflict",
                        f"校时「{cal['id']}」引用钟域「{clock['label']}」，而该钟域跳变起始序号"
                        "互相矛盾，校时无法落到确定采集段。",
                        "请先按 jump-conflict 提示核对跳变边界，再以新证据编号补交带段标记的校时。",
                    )
                else:
                    code, message, hint = (
                        "calibration-segment-missing",
                        f"校时「{cal['id']}」（{cal['source']}）引用了发生向后跳变的钟域"
                        f"「{clock['label']}」，但没有标明它约束的采集段。",
                        "请在证据清单搁置该条，并用新证据编号补交校时：端点保留钟域标识，"
                        "另加 left_segment 或 right_segment 为 pre（跳变前段，seq<J）或 "
                        "post（跳变新段，seq≥J）；未归段前该证据不参与时差求界。",
                    )
                self.notices.append({"code": code, "severity": "warning",
                                     "target": f"calibrations/{cal['id']}",
                                     "message": message, "hint": hint})

    def calibration_nodes(self, cal):
        """Return (left_node, right_node) or None when the row cannot be compiled."""
        key = f"calibrations/{cal['id']}"
        if key in self.held:
            return None
        left = self._endpoint_node(cal, "left")
        right = self._endpoint_node(cal, "right")
        if left is None or right is None:
            return None
        return left, right

    # ---- 展示标签与对外视图 -------------------------------------------

    def _build_labels(self):
        for cid, clock in self.clocks.items():
            label = clock["label"]
            state = self._states.get(cid, {"kind": "single"})
            if state["kind"] == "single":
                self.node_labels[clock_node(cid)] = f"钟域 · {label}"
            elif state["kind"] == "split":
                j = state["boundary"]
                self.node_labels[segment_node(cid, PRE)] = f"{label} · 跳变前段（seq<{j}）"
                self.node_labels[segment_node(cid, POST)] = f"{label} · 跳变新段（seq≥{j}，{j} 归新段）"
                self.node_labels[unassigned_node(cid)] = f"{label} · 采集段未判定"
            else:
                self.node_labels[unassigned_node(cid)] = f"{label} · 采集段归属冲突"
        for row in self.facts.get("events", []):
            self.node_labels[f"event/{row['id']}"] = f"事件 · {row['label']}"

    @property
    def active(self):
        return bool(self.jumps) or any(
            cal.get("left_segment") or cal.get("right_segment")
            for cal in self.facts.get("calibrations", []))

    def registry(self):
        clocks_view = []
        for cid, clock in self.clocks.items():
            state = self._states[cid]
            if state["kind"] == "single":
                segments = [{"phase": "main", "node": clock_node(cid),
                              "label": "整域单段（无跳变）", "rule": "一个钟域偏移贯穿全卷",
                              "seq_bounds": None}]
                jump_view = None
            elif state["kind"] == "split":
                j = state["boundary"]
                segments = [
                    {"phase": PRE, "node": segment_node(cid, PRE), "label": PHASE_TEXT[PRE],
                     "rule": PHASE_RULE[PRE], "seq_bounds": [0, j - 1]},
                    {"phase": POST, "node": segment_node(cid, POST), "label": PHASE_TEXT[POST],
                     "rule": PHASE_RULE[POST], "seq_bounds": [j, None]},
                ]
                jump_row = state["jump"]
                jump_view = {"id": jump_row["id"], "seq": j, "source": jump_row["source"],
                             "evidence_ids": [j["id"] for j in state["jumps"]]}
            else:
                segments = [{"phase": UNASSIGNED, "node": unassigned_node(cid),
                             "label": "归属冲突，未分段", "rule": "跳变起始序号不一致",
                             "seq_bounds": None}]
                jump_view = {"conflict": True,
                             "evidence": [{"id": j["id"], "seq": j["seq"], "source": j["source"]}
                                          for j in state["jumps"]]}
            clocks_view.append({"id": cid, "label": clock["label"], "jump": jump_view,
                                "segments": segments})
        return {
            "active": self.active,
            "jumps": self.jumps,
            "clocks": clocks_view,
            "assignments": [a.public() for a in self.assignments.values()],
            "notices": self.notices,
            "node_labels": self.node_labels,
        }

    def pair_notices(self, left_id, right_id):
        """Notices that can change the attribution of this event pair."""
        clocks = {self.assignments[left_id].clock, self.assignments[right_id].clock}
        relevant_calibrations = {
            f"calibrations/{cal['id']}" for cal in self.facts.get("calibrations", [])
            if cal["left"] in clocks or cal["right"] in clocks
        }
        targets = {f"event/{left_id}", f"event/{right_id}",
                   *(f"clock/{cid}" for cid in clocks), *relevant_calibrations}
        return [notice for notice in self.notices if notice["target"] in targets]
