#!/usr/bin/env python3
"""Generate the fixed cross-case review handoff volumes.

Run from the repository root:  python3 tools/make_cross_cases.py
The output is deterministic synthetic data written into examples/cross-cases/.

Construction notes
------------------
Each large folio has 8 roles x 6 candidates.  Difference conditions form a
tight chain so that a joint witness fixes every chain role's candidate; two
loose conditions share a chain role but span a different clock domain.
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "examples" / "cross-cases"
ROLES = ["entry", "receipt", "retry-a", "retry-b", "anchor", "probe", "flank", "sweep"]
ROLE_LABELS = ["入口", "回执", "重试甲", "重试乙", "锚点", "探针", "侧翼", "巡扫"]
# Tight chain conditions (1ms wide) pin each role to one candidate; the last
# two conditions are loose and share the retry-a role across clock domains.
CONDITIONS = [
    {"id": "c-entry-retrya", "left": "entry", "right": "retry-a", "low": 5, "high": 5,
     "note": "入口→重试甲 恰 5ms（跨钟域 edge→nodea）"},
    {"id": "c-retrya-receipt", "left": "retry-a", "right": "receipt", "low": 5, "high": 5,
     "note": "同一次重试甲→回执 恰 5ms（跨钟域 nodea→echo，共用重试甲）"},
    {"id": "c-retrya-retryb", "left": "retry-a", "right": "retry-b", "low": 7, "high": 7,
     "note": "重试甲→重试乙 恰 7ms（nodea 内，共用重试甲）"},
    {"id": "c-retrya-anchor", "left": "retry-a", "right": "anchor", "low": 10, "high": 10,
     "note": "重试甲→锚点 恰 10ms（跨钟域 nodea→nodeb，共用重试甲）"},
    {"id": "c-anchor-probe", "left": "anchor", "right": "probe", "low": 15, "high": 15,
     "note": "锚点→探针 恰 15ms（跨钟域 nodeb→watch）"},
    {"id": "c-probe-flank", "left": "probe", "right": "flank", "low": 3, "high": 3,
     "note": "探针→侧翼 恰 3ms（watch 内）"},
    {"id": "c-flank-sweep", "left": "flank", "right": "sweep", "low": 7, "high": 7,
     "note": "侧翼→巡扫 恰 7ms（watch 内）"},
    {"id": "c-entry-receipt", "left": "entry", "right": "receipt", "low": 9, "high": 11,
     "note": "入口→回执 9–11ms（跨钟域 edge→echo，宽松校验条件）"},
    {"id": "c-entry-anchor", "left": "entry", "right": "anchor", "low": 14, "high": 16,
     "note": "入口→锚点 14–16ms（跨钟域 edge→nodeb，宽松校验条件）"},
]
CLOCKS = [
    ("edge", "入口采集器"), ("nodea", "重试节点甲"), ("nodeb", "锚点节点"),
    ("echo", "回执节点"), ("watch", "隔离观测器"),
]
ROLE_CLOCK = {"entry": "edge", "retry-a": "nodea", "retry-b": "nodea", "receipt": "echo",
              "anchor": "nodeb", "probe": "watch", "flank": "watch", "sweep": "watch"}
# Target reference times of the unique witness (the 6th candidate of each role).
TARGET = {"entry": 0, "retry-a": 5, "receipt": 10, "retry-b": 12, "anchor": 15,
          "probe": 30, "flank": 33, "sweep": 40}
# Distinct prime step sizes: for two roles with prime steps gx != gy, the
# equation gy*a = gx*b has no non-zero solution for |a|,|b| <= 5, so every
# exact (1ms) chain condition pins both roles to the same candidate index.
STEP = {"entry": 7, "receipt": 11, "retry-a": 13, "retry-b": 17, "anchor": 19,
        "probe": 23, "flank": 29, "sweep": 31}
OFFSET_MID = {"edge": 0, "nodea": 32, "nodeb": 40, "echo": 31, "watch": 0}
LABEL = dict(zip(ROLES, ROLE_LABELS))


def make_event(role, seq, local, error=0):
    return {"id": f"{role}-c{seq}", "clock": ROLE_CLOCK[role],
            "label": f"{LABEL[role]}候选 {seq}", "local": local, "error": error,
            "source": f"{role} 采集记录 / 固定修订候选 {seq}"}


def calibrations(prefix, wide=False):
    spread = 6 if wide else 1
    return [
        {"id": f"{prefix}-edge-anchor", "left": "ref", "right": "edge",
         "low": -spread, "high": spread, "source": "入口参考校时（固定修订）"},
        {"id": f"{prefix}-nodea-delta", "left": "edge", "right": "nodea",
         "low": 32 - spread, "high": 32 + spread, "source": "重试节点甲校时回执"},
        {"id": f"{prefix}-nodeb-delta", "left": "nodea", "right": "nodeb",
         "low": 8 - spread, "high": 8 + spread, "source": "节点间校时回执"},
        {"id": f"{prefix}-echo-delta", "left": "nodea", "right": "echo",
         "low": -1 - spread, "high": -1 + spread, "source": "回执节点校时回执"},
        {"id": f"{prefix}-watch-anchor", "left": "ref", "right": "watch",
         "low": -spread, "high": spread, "source": "观测器参考校时"},
    ]


def chain_events(local_fn):
    events = []
    for role in ROLES:
        for seq in range(1, 7):
            events.append(make_event(role, seq, local_fn(role, seq)))
    return events


def order_links(events, low=1, high=60):
    """Ordering links stay inside one role, so candidates never cross roles."""
    links = []
    by_role = {}
    for row in events:
        by_role.setdefault(row["id"].rsplit("-c", 1)[0], []).append(row)
    for role, rows in by_role.items():
        rows.sort(key=lambda row: row["local"])
        for left, right in zip(rows, rows[1:]):
            links.append({"id": f"order-{left['id']}-{right['id']}",
                          "left": left["id"], "right": right["id"],
                          "low": low, "high": high, "source": "同角色候选顺序（固定修订）"})
    return links


def build_late_witness():
    """Unique joint binding: every role's 6th candidate; distractors use prime steps."""
    def local_fn(role, seq):
        reference = TARGET[role] + (seq - 6) * STEP[role]
        return reference - OFFSET_MID[ROLE_CLOCK[role]]
    events = chain_events(local_fn)
    facts = {"clocks": [{"id": cid, "label": label} for cid, label in CLOCKS],
             "events": events, "calibrations": calibrations("late"),
             "links": order_links(events)}
    return {"id": "late-joint", "title": "跨案卷甲 · 很晚才出现联合见证", "facts": facts}


def build_partial_excluded():
    """Each condition is pairwise satisfiable, but no full binding closes the loop."""
    # Candidates cluster near each condition window, so each single condition
    # can find a candidate pair.  The revision also carries a tight clock-level
    # calibration edge->echo = 20ms, consistent with the loose base evidence.
    # The two exact chain conditions force, for one shared retry-a binding,
    # (receipt time - entry time) = 10ms, while the clock calibration forces
    # every such pair to span 20ms: every full binding forms a negative cycle
    # as soon as entry, retry-a and receipt are assigned.  Pairwise checks
    # never see this because they never fix the same retry-a.
    def local_fn(role, seq):
        reference = TARGET[role] + (seq - 3) * 2
        return reference - OFFSET_MID[ROLE_CLOCK[role]]
    events = chain_events(local_fn)
    cal = calibrations("partial", wide=True)
    cal.append({"id": "partial-echo-span", "left": "edge", "right": "echo",
                "low": 20, "high": 20, "source": "回执钟域固定跨度（闭环证据，跨 edge→echo）"})
    facts = {"clocks": [{"id": cid, "label": label} for cid, label in CLOCKS],
             "events": events, "calibrations": cal,
             "links": order_links(events, low=-40, high=40)}
    return {"id": "partial-closed", "title": "跨案卷乙 · 局部对得上却被闭环排除", "facts": facts}


def build_feasible_ambiguous():
    """Many feasible bindings; no single fixed binding covers every arrangement."""
    def local_fn(role, seq):
        reference = TARGET[role] + (seq - 3)
        return reference - OFFSET_MID[ROLE_CLOCK[role]]
    events = chain_events(local_fn)
    # Widen every candidate error so adjacent candidates overlap the tight
    # chain windows, producing multiple joint witnesses.
    for row in events:
        row["error"] = 1
    facts = {"clocks": [{"id": cid, "label": label} for cid, label in CLOCKS],
             "events": events, "calibrations": calibrations("ambig", wide=True),
             "links": order_links(events, low=-40, high=40)}
    return {"id": "feasible-many", "title": "跨案卷丙 · 绑定可行但无固定绑定覆盖全部排布", "facts": facts}


def candidates_block():
    return {role: [f"{role}-c{seq}" for seq in range(1, 7)] for role in ROLES}


def review_document(entries):
    return {
        "format": "relayrift-cross-review/1",
        "id": "weekly-recurrence",
        "title": "本周第二次抖动 × 上周时序跨案复核",
        "memo": "值班交接：核对本周第二次抖动与上周是否同一种时序。各卷参考零点独立，不对齐。",
        "roles": ROLES,
        "conditions": CONDITIONS,
        "folios": [{"folio": entry["id"], "revision": 1, "label": entry["title"],
                    "candidates": candidates_block()} for entry in entries],
    }


def build_small_cases():
    """Three small edge folios used by the inspection workflow."""
    single_clock = {"clocks": [{"id": "c0", "label": "统一采集器"}],
                    "calibrations": [{"id": "c0-anchor", "left": "ref", "right": "c0",
                                      "low": 0, "high": 0, "source": "固定参考校时"}]}
    two_retry = {
        **single_clock,
        "events": [
            {"id": "entry-e", "clock": "c0", "label": "入口", "local": 0, "error": 0, "source": "seq 0"},
            {"id": "receipt-e", "clock": "c0", "label": "回执", "local": 20, "error": 0, "source": "seq 20"},
            {"id": "retry-e5", "clock": "c0", "label": "重试 5ms", "local": 5, "error": 0, "source": "seq 5"},
            {"id": "retry-e15", "clock": "c0", "label": "重试 15ms", "local": 15, "error": 0, "source": "seq 15"},
        ],
        "links": [],
    }
    variable_clock = {
        "clocks": [{"id": "c0", "label": "主采集器"}, {"id": "c1", "label": "可变钟域采集器"}],
        "events": [
            {"id": "entry-v", "clock": "c0", "label": "入口", "local": 0, "error": 0, "source": "seq 0"},
            {"id": "receipt-v", "clock": "c0", "label": "回执", "local": 20, "error": 0, "source": "seq 20"},
            {"id": "retry-v", "clock": "c1", "label": "唯一重试", "local": 10, "error": 0, "source": "seq 10"},
        ],
        "calibrations": [
            {"id": "v-anchor", "left": "ref", "right": "c0", "low": 0, "high": 0, "source": "固定参考校时"},
            {"id": "v-delta", "left": "c0", "right": "c1", "low": -8, "high": 8, "source": "可变钟域偏移"},
        ],
        "links": [],
    }
    missing_receipt = {
        **single_clock,
        "events": [
            {"id": "entry-m", "clock": "c0", "label": "入口", "local": 0, "error": 0, "source": "seq 0"},
            {"id": "retry-m", "clock": "c0", "label": "重试", "local": 5, "error": 0, "source": "seq 5"},
        ],
        "links": [],
    }
    return [
        {"id": "edge-two-retry", "title": "边界卷 · 两个重试不能同时满足两段", "facts": two_retry},
        {"id": "edge-variable-clock", "title": "边界卷 · 单重试钟域偏移可变", "facts": variable_clock},
        {"id": "edge-missing-receipt", "title": "边界卷 · 缺回执", "facts": missing_receipt},
    ]


def small_review(entries):
    roles = ["entry", "receipt", "retry"]
    conditions = [
        {"id": "s1", "left": "entry", "right": "retry", "low": 4, "high": 6,
         "note": "入口到重试 4–6ms"},
        {"id": "s2", "left": "retry", "right": "receipt", "low": 4, "high": 6,
         "note": "同一次重试到回执 4–6ms，必须共用同一重试"},
    ]
    candidates = {
        "edge-two-retry": {"entry": ["entry-e"], "receipt": ["receipt-e"],
                           "retry": ["retry-e5", "retry-e15"]},
        "edge-variable-clock": {"entry": ["entry-v"], "receipt": ["receipt-v"], "retry": ["retry-v"]},
        "edge-missing-receipt": {"entry": ["entry-m"], "receipt": ["receipt-missing"], "retry": ["retry-m"]},
    }
    return {
        "format": "relayrift-cross-review/1",
        "id": "edge-recurrence",
        "title": "边界场景复核（共用重试 / 可变钟域 / 缺回执）",
        "roles": roles,
        "conditions": conditions,
        "folios": [{"folio": entry["id"], "revision": 1, "label": entry["title"],
                    "candidates": candidates[entry["id"]]} for entry in entries],
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    large = [build_late_witness(), build_partial_excluded(), build_feasible_ambiguous()]
    small = build_small_cases()
    for entry in large + small:
        (OUT / f"{entry['id']}.json").write_text(
            json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT / "weekly-recurrence.review.json").write_text(
        json.dumps(review_document(large), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT / "edge-cases.review.json").write_text(
        json.dumps(small_review(small), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(large) + len(small)} folios and 2 review documents to {OUT}")


if __name__ == "__main__":
    main()
