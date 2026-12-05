"""语义核验样本。

分两档：

* SM-*（small）：节点少、数值小，交给 ``oracle.py`` 的有限域穷举做独立
  判定，再经真实 HTTP 接口复算对照。每个样本都带有明确的断言意图。
* LG-*（long）：超出穷举预算的长链材料，穷举器必须主动拒绝（证明边界
  确实在起作用），再用能解释预期结果的**变形核验**：望远镜求和、平移
  不变性、冗余紧约束、长负环与窗口平移。

样本直接以 facts 字典构造，经服务端 intake 校验后才算数；oracle 内部的
真正单侧（None）变体在样本上以 ``oracle_only`` 标记，只做自检不进接口。
"""

MAX_SMALL_EVENTS = 6
MAX_SMALL_WEIGHT = 12


def clock(identity, label):
    return {"id": identity, "label": label}


def event(identity, domain, local, error, source="合成核验材料"):
    return {"id": identity, "clock": domain, "label": identity,
            "local": local, "error": error, "source": source}


def link(identity, left, right, low, high, source="合成核验材料"):
    return {"id": identity, "left": left, "right": right, "low": low,
            "high": high, "source": source}


def calibration(identity, left, right, low, high, source="合成核验材料"):
    return {"id": identity, "left": left, "right": right, "low": low,
            "high": high, "source": source}


def folio(identity, title, clocks, events, links=(), calibrations=()):
    return {"id": identity, "title": title,
            "facts": {"clocks": list(clocks), "events": list(events),
                      "links": list(links), "calibrations": list(calibrations)}}


# ---------------------------------------------------------------------------
# 小规模判定样本
# ---------------------------------------------------------------------------

def sm01_unanchored_pair():
    """误判样本一：两个都没有绝对时间的同钟域事件，时差仍有限。"""
    return folio(
        "sm01", "未锚定同钟域有限时差",
        [clock("watch", "隔离观测器")],
        [event("pulse", "watch", 45, 0), event("pulse-end", "watch", 54, 3)],
        [link("span", "pulse", "pulse-end", 8, 10)],
    )


SM01_CHECKS = [
    {"kind": "timeline", "id": "pulse", "expect": (None, None),
     "assertion": "未锚定事件的参考时间两端均无界，不得伪造绝对时间"},
    {"kind": "timeline", "id": "pulse-end", "expect": (None, None),
     "assertion": "未锚定事件的参考时间两端均无界，不得伪造绝对时间"},
    {"kind": "pair", "left": "pulse", "right": "pulse-end",
     "expect": (8, 10, "before"),
     "assertion": "两个未锚定事件仍有有限紧时差 [8,10]，且可证在先"},
    {"kind": "window", "start": 0, "end": 9,
     "membership": {"pulse": "open"},
     "assertion": "绝对时间未知时，窗口归属必须保持未定而非外/内"},
]


def sm02_window_endpoint():
    """误判样本二：落在窗口终点的事件不能算入半开窗口。"""
    return folio(
        "sm02", "半开窗口终点排除",
        [clock("refhost", "参考主机")],
        [event("at-end", "refhost", 100, 0), event("at-start", "refhost", 90, 0),
         event("straddle", "refhost", 100, 5)],
        calibrations=[calibration("anchor", "ref", "refhost", 0, 0)],
    )


SM02_CHECKS = [
    {"kind": "timeline", "id": "at-end", "expect": (100, 100),
     "assertion": "零误差加零偏移锚定，事件时刻恰为 100"},
    {"kind": "window", "start": 90, "end": 100,
     "membership": {"at-start": "inside", "at-end": "outside", "straddle": "open"},
     "assertion": "半开 [90,100)：起点算入、终点 100 必须算外、跨越终点者未定"},
    {"kind": "window", "start": 100, "end": 101,
     "membership": {"at-end": "inside"},
     "assertion": "同一时刻作为下一个窗口的起点时必须算入，排除仅因终点语义"},
]


def sm03_unanchored_conflict():
    """未锚定分量内部的矛盾，穷举仍应判冲突而非无解丢失。"""
    return folio(
        "sm03", "浮动分量矛盾环",
        [clock("island", "孤岛采集器")],
        [event("a", "island", 10, 0), event("b", "island", 20, 0)],
        [link("impossible", "a", "b", -5, -1)],
    )


SM03_CHECKS = [
    {"kind": "conflict",
     "assertion": "分量没有绝对时间不掩盖矛盾：观测要求 b-a=10，链路要求 b-a<0",
     "facts": {"event/a", "event/b", "links/impossible"}},
]


def sm04_one_sided_bridge():
    """有界部分与浮动部分之间只连单侧约束。

    接口不接受 null 边界，因此用一个数值上明显宽松的有限下界模拟单侧
    （-6，而真正参与收紧的上界只有 2，该下界在解中从不被触紧）；真正
    无界的同构变体由 oracle 的原生 None 自检覆盖，见 SM04_ORACLE_ONLY。
    """
    return folio(
        "sm04", "单侧桥接的有界-浮动分量",
        [clock("base", "锚定钟域"), clock("probe", "浮动钟域")],
        [event("anchor-ev", "base", 10, 0),
         event("float-ev", "probe", 20, 0),
         event("float-tail", "probe", 22, 1)],
        [link("one-sided", "anchor-ev", "float-ev", -6, 2),
         link("tail-gap", "float-ev", "float-tail", 1, 2)],
        calibrations=[calibration("base-anchor", "ref", "base", 0, 0)],
    )


SM04_CHECKS = [
    {"kind": "timeline", "id": "anchor-ev", "expect": (10, 10),
     "assertion": "锚定侧事件时刻确定为 10"},
    {"kind": "timeline", "id": "float-ev", "expect": (4, 12),
     "assertion": "有限单侧桥仍把浮动侧绝对时间界成宽松区间 [4,12]，"
                  "真正无界只可能出现在原生 None 边（见 native-null 自检）"},
    {"kind": "pair", "left": "anchor-ev", "right": "float-ev",
     "expect": (-6, 2, "open"),
     "assertion": "桥接后两侧在同一分量，时差有限但跨越零点，裁决未定；宽松下界从不被触紧"},
    {"kind": "pair", "left": "float-ev", "right": "float-tail",
     "expect": (1, 2, "before"),
     "assertion": "浮动分量内部的紧时差不依赖锚定即可证，且可证在先"},
]

# oracle 原生单侧（None）变体：只在独立判定器内运行，证明真单侧也不会
# 把未锚定材料误判为无解。结构与 sm04 同构，下界方向完全无边，因此时差
# 只有上界 2，下界保持 None（无界）。
SM04_ORACLE_ONLY = {
    "name": "sm04-native-null",
    "facts": sm04_one_sided_bridge()["facts"],
    "nullify_link": "one-sided",
    "expect_pair": ("anchor-ev", "float-ev", None, 2, "open"),
}


def sm05_anchored_conflict():
    """锚定分量中的矛盾环（split-chime 的小型同构）。"""
    return folio(
        "sm05", "锚定分量矛盾环",
        [clock("near", "近端"), clock("far", "远端")],
        [event("send", "near", 14, 0), event("receive", "far", 13, 0)],
        [link("relay-claim", "send", "receive", 12, 15)],
        [calibration("near-zero", "ref", "near", 0, 0),
         calibration("far-shift", "near", "far", 1, 3)],
    )


SM05_CHECKS = [
    {"kind": "conflict",
     "assertion": "观测+校准要求 receive-send 在 [0,2]，链路要求 [12,15]，构成负环",
     "facts": {"event/send", "event/receive", "links/relay-claim",
               "calibrations/near-zero", "calibrations/far-shift"}},
]


def sm06_disconnected():
    """两个断连分量：跨分量时差无界，裁决必须未定。"""
    return folio(
        "sm06", "断连分量无界时差",
        [clock("one", "甲机"), clock("two", "乙机")],
        [event("e1", "one", 10, 0), event("e2", "two", 10, 0)],
        calibrations=[calibration("anchor-one", "ref", "one", 0, 0)],
    )


SM06_CHECKS = [
    {"kind": "timeline", "id": "e1", "expect": (10, 10),
     "assertion": "锚定分量事件时刻确定"},
    {"kind": "timeline", "id": "e2", "expect": (None, None),
     "assertion": "未连接钟域的事件保持无界"},
    {"kind": "pair", "left": "e1", "right": "e2",
     "expect": (None, None, "open"),
     "assertion": "断连事件对两端无界，任何严格先后都是误判"},
]


def sm07_tight_equality():
    """等刻裁决：只有双边都为零才能证明同刻。"""
    return folio(
        "sm07", "双边为零的同刻证明",
        [clock("host", "单机")],
        [event("x", "host", 30, 0), event("y", "host", 30, 0)],
        [link("exact", "x", "y", 0, 0)],
        [calibration("pinned", "ref", "host", 0, 0)],
    )


SM07_CHECKS = [
    {"kind": "pair", "left": "x", "right": "y",
     "expect": (0, 0, "equal"),
     "assertion": "紧链 [0,0] 且观测同刻，双边为零才判 equal"},
    {"kind": "pair", "left": "y", "right": "x",
     "expect": (0, 0, "equal"),
     "assertion": "反向查询同样为同刻"},
]


SMALL_CASES = [
    ("sm01", sm01_unanchored_pair, SM01_CHECKS),
    ("sm02", sm02_window_endpoint, SM02_CHECKS),
    ("sm03", sm03_unanchored_conflict, SM03_CHECKS),
    ("sm04", sm04_one_sided_bridge, SM04_CHECKS),
    ("sm05", sm05_anchored_conflict, SM05_CHECKS),
    ("sm06", sm06_disconnected, SM06_CHECKS),
    ("sm07", sm07_tight_equality, SM07_CHECKS),
]


# ---------------------------------------------------------------------------
# 长链变形核验样本（超出穷举预算，改用可解释的变形）
# ---------------------------------------------------------------------------

CHAIN_LENGTH = 40  # 40 个事件的长链，远超小规模预算且仍远低于产品容量 80


def _chain_folio(identity, title, length):
    # 同钟域事件的 local 差必须与链路步长相容：local=2i、对称误差 3 时，
    # 相邻事件的观测差落在 [-6,10]，紧链步长 2 可行且承担收紧作用。
    clocks = [clock("line", "链路钟域"), clock("twin", "镜像钟域")]
    events = [event(f"n{index:02d}", "line", 2 * index, 3) for index in range(length)]
    events.append(event("mirror", "twin", 7, 0))
    links = [link(f"step-{index:02d}", f"n{index:02d}", f"n{index + 1:02d}", 2, 2)
             for index in range(length - 1)]
    return folio(identity, title, clocks, events, links)


def lg01_telescoping_chain():
    return _chain_folio("lg01", "望远镜求和长链", CHAIN_LENGTH)


def lg02_long_conflict_cycle():
    # 39 条步长边把 n39-n00 钉死在 78。闭合证据要求 n00-n39 落在 [1,77]
    # （即 n39-n00 在 [-77,-1]），与 78 互斥；反向边 -1 与正向 78 组成
    # 权和 -1 的负环，且矛盾藏在 40 个节点的长链末端。
    base = _chain_folio("lg02", "长链末端负环", CHAIN_LENGTH)
    base["facts"]["links"].append(
        link("closing-contradiction", f"n{CHAIN_LENGTH - 1:02d}", "n00", 1, 77))
    return base


def lg03_chain_window():
    base = _chain_folio("lg03", "长链窗口平移", CHAIN_LENGTH)
    # 锚定整条链，使每个事件的参考时刻可证；jitter 的范围 [17,23] 跨越窗口
    # 终点 22，edge-mark 钉在起点 18，n11 的最大值恰好压在终点上。
    base["facts"]["calibrations"].append(
        calibration("line-anchor", "ref", "line", 0, 0))
    base["facts"]["events"].append(event("jitter", "line", 20, 3))
    base["facts"]["events"].append(event("edge-mark", "line", 18, 0))
    return base


def lg04_scope_guard_demo():
    return _chain_folio("lg04", "穷举边界守卫演示", CHAIN_LENGTH)


LONG_CASES = [
    ("lg01", lg01_telescoping_chain),
    ("lg02", lg02_long_conflict_cycle),
    ("lg03", lg03_chain_window),
    ("lg04", lg04_scope_guard_demo),
]
