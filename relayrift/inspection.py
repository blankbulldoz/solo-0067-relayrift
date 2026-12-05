"""Bounded smoke inspection with the shipped operational examples."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import catalog
from .encoding import digest, packed, read_json
from .records.schema import Database
from .web.server import listen

ROOT = Path(__file__).resolve().parents[1]
LEGACY_PACKET = ROOT / "fixtures" / "legacy" / "handoff-night-arc-r1-baseline.json"
SEGMENT_APPEND = ROOT / "examples" / "segment-arrival-append.json"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


class Operator:
    def __init__(self, server):
        self.root = f"http://127.0.0.1:{server.server_port}"

    def call(self, route, body=None, code=200, **query):
        target = f"{self.root}/api/{route}"
        if query:
            target += "?" + urlencode(query)
        data = packed(body).encode() if body is not None else None
        request = Request(target, data=data, headers={"Content-Type": "application/json"})
        try:
            response = urlopen(request, timeout=8)
        except HTTPError as exc:
            response = exc
        with response:
            check(response.code == code, f"{route} 预期 HTTP {code}，实际 {response.code}")
            return read_json(response.read())

    def seed(self, identity="night-arc"):
        return self.call(f"demos/{identity}", {})

    def handoff(self):
        self.seed()
        return self.call("folios/night-arc/handoffs", {"revision": 1, "memo": "值守交接", "pairs": [["queue", "degrade"]]})


@contextmanager
def instance(storage):
    with listen(Database(storage), 0) as server, ThreadPoolExecutor() as threads:
        job = threads.submit(server.serve_forever, 0.02)
        try:
            yield Operator(server)
        finally:
            server.shutdown()
            job.result()


def sample(operator):
    with urlopen(operator.root, timeout=8) as response:
        check("时岔" in response.read().decode(), "浏览器入口缺少工作区")
    check(len(operator.call("demos")) == len(catalog.DEMOS), "演习目录缺失或数量不符")
    check(operator.seed() == operator.seed(), "演习材料重载改变事实")
    check(len(operator.call("folios")) == 1, "演习材料重复登记成多卷")


def intake_check(operator):
    payload = catalog.intake("night-arc")
    operator.call("folios", payload)
    operator.call("folios", payload, code=409)
    invalid = {**payload, "id": "broken", "facts": {"events": payload["facts"]["events"]}}
    operator.call("folios", invalid, code=400)
    check(len(operator.call("folios")) == 1, "卷校验失败后仍产生写入")


def append(operator):
    operator.seed()
    route = "folios/night-arc/append"
    new = {"id":"delay-check","left":"rim","right":"commit","low":50,"high":52,"source":"补到校时回执"}
    update = {"expected":1,"facts":{"calibrations":[new]}}
    state = operator.call(route, update)
    check(state["revision"] == 2, "追加未生成修订")
    operator.call(route, update, code=409)
    check(operator.call(route, {**update,"expected":2}) == state, "同行重送仍生成修订")
    operator.call(route, {"expected":2,"facts":{"calibrations":[{**new,"low":49}]}}, code=400)
    check(operator.call("folios/night-arc", revision=1)["revision"] == 1, "历史修订无法读取")
    barrier = [dict(new, id=f"check-{number}") for number in range(2)]
    def write_one(item):
        try:
            operator.call(route, {"expected":2,"facts":{"calibrations":[item]}})
            return "write"
        except RuntimeError:
            return "stale"
    with ThreadPoolExecutor(max_workers=2) as pool:
        check(sorted(pool.map(write_one, barrier)) == ["stale", "write"], "并发写入未保持单个胜者")
    check(operator.call("folios/night-arc")["revision"] == 3, "竞争写入的修订无法读取")


def switching(operator):
    operator.seed("split-chime")
    route = "folios/split-chime/hold"
    change = {"expected":1,"kind":"links","id":"relay-claim","hold":True}
    state = operator.call(route, change)
    check(state["held"] == ["links/relay-claim"], "搁置未登记")
    check(operator.call("folios/split-chime/timeline")["status"] == "ready", "搁置后矛盾仍存在")
    check(operator.call("folios/split-chime/timeline", revision=1)["status"] == "conflict", "历史修订被更改")
    operator.call(route, {**change,"expected":2,"hold":False})
    check(operator.call("folios/split-chime/timeline")["status"] == "conflict", "恢复后未重新纳入原证据")


def timeline(operator):
    operator.seed()
    report = operator.call("folios/night-arc/timeline")
    rows = {row["id"]:(row["min"],row["max"]) for row in report["events"]}
    check(rows["queue"] == (995,1014) and rows["pulse"] == (None,None), f"参考时序范围异常：{rows}")


def pair(operator):
    operator.seed()
    route = "folios/night-arc/pair"
    result = operator.call(route, left="pulse", right="pulse-end")
    check((result["min"],result["max"],result["status"]) == (8,10,"before"), "未锚定事件的有界时差丢失")
    check(sum(edge["upper"] for edge in result["upper_proof"]) == 10, "上界来源无法复算")
    check(sum(edge["upper"] for edge in result["lower_proof"]) == -8, "下界来源无法复算")
    check(operator.call(route, left="pulse", right="admit")["status"] == "open", "钟域断连时确认了顺序")


def conflict(operator):
    operator.seed("split-chime")
    report = operator.call("folios/split-chime/timeline")
    loop = report["cycle"]
    check(report["status"] == "conflict" and report["total"] < 0, "冲突未构成负权环")
    check(all(a["to"] == b["from"] for a,b in zip(loop,loop[1:]+loop[:1])), "冲突来源未形成连续环")
    operator.call("folios/split-chime/handoffs", {"revision":1,"memo":"不能发出","pairs":[["send","receive"]]}, code=400)


def window(operator):
    operator.seed()
    report = operator.call("folios/night-arc/window", start=999, end=1039)
    rows = {row["id"]:row["membership"] for row in report["events"]}
    check(rows["degrade"] == "inside" and rows["pulse"] == "open", f"窗口归属不符合证据：{rows}")
    operator.call("folios/night-arc/window", start=1, end=1, code=400)


def compare(operator):
    operator.seed("split-chime")
    operator.call("folios/split-chime/hold", {"expected":1,"kind":"links","id":"relay-claim","hold":True})
    result = operator.call("folios/split-chime/compare", old=1,new=2,left="send",right="receive")
    check(result["before"]["status"] == "conflict" and result["after"]["status"] == "before", "对照未显示裁决变化")
    check(result["held"] == ["links/relay-claim"], "对照未定位证据状态变化")


def seal(operator):
    first = operator.handoff()
    check(first == operator.handoff(), "封存重放产生了不同标识")
    check(first["payload"]["snapshot"]["revision"] == 1, "封存丢失指定修订")


def download(operator):
    first = operator.handoff()
    [record] = operator.call("folios/night-arc/handoffs")
    check(operator.call(f"handoffs/{record['id']}") == first, "下载交接件偏离封存产物")
    operator.call("handoffs/missing", code=404)


def replay(operator, directory):
    packet = operator.handoff()
    with instance(directory / "recipient.sqlite3") as recipient:
        result = recipient.call("verify", packet)
        check(result["digest"] == packet["digest"], "第二实例复算摘要不同")
        changed = {**packet["payload"],"claims":[]}
        recipient.call("verify", {"digest":digest(changed),"payload":changed}, code=400)
        check(recipient.call("folios") == [], "验收流程改变接受端事故事实")


def segments_check(operator):
    """r005：钟域内回跳分段、双 840 跨段链路、迟到归段与歧义提示。"""
    # 1) 头条记录：同一钟域两条事件都报本地 840，序号分居 J=20 两侧。
    operator.call("folios", catalog.intake("back-jump"))
    registry = operator.call("folios/back-jump/segments")
    assignments = {row["event"]: row for row in registry["assignments"]}
    check(assignments["tap-old"]["phase"] == "pre" and assignments["tap-old"]["seq"] == 12,
          "跳变前事件归段错误")
    check(assignments["tap-new"]["phase"] == "post" and assignments["tap-new"]["seq"] == 20,
          "跳变起始序号观测未归新段")
    check(registry["notices"] == [], f"完整段材料不应产生归段提示：{registry['notices']}")
    pair = operator.call("folios/back-jump/pair", left="tap-old", right="tap-new")
    check((pair["status"], pair["min"], pair["max"]) == ("before", 6000, 9000),
          f"双 840 跨段链路未约束出真实先后：{pair}")
    check(pair["attribution"] == "assigned" and "seg/gantry/pre" in pair["node_labels"]
          and "seg/gantry/post" in pair["node_labels"], "时差来源未定位到采集段")
    check(any(e["fact"] == "links/cross-840-order" for e in pair["upper_proof"]),
          "上界证明未引用跨段链路")
    # 搁置跨段链路后，只剩宽松段校时，裁决回到未定；恢复后重新可证先后。
    route = "folios/back-jump/hold"
    held = operator.call(route, {"expected": 1, "kind": "links",
                                 "id": "cross-840-order", "hold": True})
    check(held["revision"] == 2 and held["held"] == ["links/cross-840-order"], "跨段链路搁置失败")
    without_link = operator.call("folios/back-jump/pair", left="tap-old", right="tap-new")
    check(without_link["status"] == "open" and without_link["min"] == -10000
          and without_link["max"] == 10000, f"搁置链路后应回到段内宽界未定：{without_link}")
    restored = operator.call(route, {"expected": 2, "kind": "links",
                                     "id": "cross-840-order", "hold": False})
    check(restored["revision"] == 3 and restored["held"] == [], "跨段链路恢复失败")
    again = operator.call("folios/back-jump/pair", left="tap-old", right="tap-new")
    check((again["status"], again["min"], again["max"]) == ("before", 6000, 9000),
          "恢复链路后裁决未复原")

    # 2) 追加材料：跳变证据与迟到事件在同一追加批次中乱序送达，按序号归段。
    operator.call("folios", catalog.intake("segment-arrival"))
    rev1 = operator.call("folios/segment-arrival", revision=1)
    check("jumps" not in rev1["facts"], "修订 1 不应提前携带跳变数组")
    old_pair = operator.call("folios/segment-arrival/pair", revision=1,
                            left="pick-07", right="scan-18")
    check((old_pair["status"], old_pair["min"], old_pair["max"]) == ("before", 359, 361),
          "旧修订的同钟域对照被分段扩展改变")
    append_facts = read_json(SEGMENT_APPEND.read_bytes())
    updated = operator.call("folios/segment-arrival/append",
                           {"expected": 1, "facts": append_facts})
    check(updated["revision"] == 2, "跳变与迟到材料追加未生成修订 2")
    registry2 = operator.call("folios/segment-arrival/segments", revision=2)
    by_event = {row["event"]: row for row in registry2["assignments"]}
    check(by_event["backlog-pre-37"]["phase"] == "pre" and by_event["backlog-pre-37"]["seq"] == 37,
          "迟到的跳变前积压事件归段错误")
    check(by_event["late-post-41"]["phase"] == "post" and by_event["late-post-41"]["seq"] == 41,
          "迟到新段事件归段错误")
    check(by_event["late-post-44"]["phase"] == "post", "乱序批次中的事件未按序号归段")
    codes = {notice["code"]: notice for notice in registry2["notices"]}
    check("calibration-segment-missing" in codes
          and codes["calibration-segment-missing"]["target"] == "calibrations/line-anchor"
          and codes["calibration-segment-missing"]["hint"],
          "旧裸校时未给出可操作的归段提示")
    arrival_pair = operator.call("folios/segment-arrival/pair", revision=2,
                                 left="backlog-pre-37", right="late-post-41")
    check((arrival_pair["status"], arrival_pair["min"], arrival_pair["max"]) == ("before", 1500, 1896),
          f"追加材料的跨段时差异常：{arrival_pair}")
    check(any(e["fact"] == "calibrations/line-jump-sync"
              and e["from"] == "seg/line/pre" and e["to"] == "seg/line/post"
              for e in arrival_pair["upper_proof"]),
          "时差上界未定位到 line 的具体采集段")
    # 按提示搁置未标段的旧校时：提示消失，已由带段标记的新校时支撑的裁决不变。
    operator.call("folios/segment-arrival/hold",
                  {"expected": 2, "kind": "calibrations", "id": "line-anchor", "hold": True})
    registry3 = operator.call("folios/segment-arrival/segments", revision=3)
    check(registry3["notices"] == [], f"处置后仍有归段提示：{registry3['notices']}")
    pair3 = operator.call("folios/segment-arrival/pair", revision=3,
                          left="backlog-pre-37", right="late-post-41")
    check((pair3["status"], pair3["min"], pair3["max"]) == ("before", 1500, 1896),
          "搁置歧义校时后裁决被破坏")

    # 3) 材料不足/归属歧义：提示可操作，不出具虚假确定结论。
    operator.call("folios", catalog.intake("segment-ambiguous"))
    ambiguous = operator.call("folios/segment-ambiguous/segments")
    notice_codes = {n["code"] for n in ambiguous["notices"]}
    check({"event-seq-missing", "calibration-segment-missing"} <= notice_codes,
          f"歧义材料缺少归段提示：{notice_codes}")
    check(all(n["hint"] and ("seq" in n["hint"] or "段" in n["hint"])
              for n in ambiguous["notices"]), "提示缺少现场可操作的处置说明")
    unsure = operator.call("folios/segment-ambiguous/pair",
                          left="probe-a", right="probe-b")
    check(unsure["status"] == "open" and unsure["attribution"] == "unresolved"
          and unsure["notices"], "归段不足时应保留未定并附提示")

    # 4) 同一钟域两条互相冲突的跳变序号：整钟域归段冲突，同值对照降级为归段未定。
    conflict_folio = {"id": "segment-conflict-trap", "title": "跳变序号冲突", "facts": {
        "clocks": [{"id": "cell", "label": "冲突工位"}],
        "jumps": [{"id": "j-a", "clock": "cell", "seq": 20, "source": "回执甲"},
                  {"id": "j-b", "clock": "cell", "seq": 25, "source": "回执乙"}],
        "events": [{"id": "e-a", "clock": "cell", "label": "同值甲", "local": 840,
                    "error": 0, "source": "日志"},
                   {"id": "e-b", "clock": "cell", "label": "同值乙", "local": 840,
                    "error": 0, "source": "日志"}],
        "calibrations": [], "links": []}}
    operator.call("folios", conflict_folio)
    trap_reg = operator.call("folios/segment-conflict-trap/segments")
    check(any(n["code"] == "jump-conflict" for n in trap_reg["notices"]), "未识别冲突跳变边界")
    trap_pair = operator.call("folios/segment-conflict-trap/pair", left="e-a", right="e-b")
    check(trap_pair["status"] == "ambiguous", f"冲突归段不应报告同刻：{trap_pair}")

    # 5) 段合约的原子拒绝：段标记落在没有跳变的钟域上、或两端解析到同一段。
    bad_mark = {"id": "bad-seg-mark", "title": "段标记非法", "facts": {
        "clocks": [{"id": "c", "label": "普通钟域"}],
        "events": [{"id": "e", "clock": "c", "label": "e", "local": 1, "error": 0, "source": "s"}],
        "calibrations": [{"id": "k", "left": "ref", "right": "c", "right_segment": "pre",
                           "low": 0, "high": 1, "source": "s"}],
        "links": []}}
    operator.call("folios", bad_mark, code=400)
    same_seg = {"id": "bad-same-seg", "title": "同段端点", "facts": {
        "clocks": [{"id": "c", "label": "跳变钟域"}],
        "jumps": [{"id": "j", "clock": "c", "seq": 10, "source": "s"}],
        "events": [{"id": "e", "clock": "c", "label": "e", "local": 1, "error": 0,
                    "seq": 1, "source": "s"}],
        "calibrations": [{"id": "k", "left": "c", "right": "c",
                           "left_segment": "pre", "right_segment": "pre",
                           "low": 0, "high": 1, "source": "s"}],
        "links": []}}
    operator.call("folios", same_seg, code=400)
    listing = operator.call("folios")
    check(all(row["id"] not in {"bad-seg-mark", "bad-same-seg"} for row in listing),
          "段合约非法材料产生了部分写入")


def legacy_compat(operator, directory):
    """旧卷 + 基线封存的旧版交接件：导入、历史查询、独立复验全部兼容。"""
    packet = read_json(LEGACY_PACKET.read_bytes())
    check(packet["payload"]["format"] == "relayrift-handoff/1", "旧交接件格式标识变化")
    # 旧卷经当前值班台入口导入，修订 1 快照必须与基线封存时的快照逐键一致。
    operator.call("folios", catalog.intake("night-arc"))
    snapshot = operator.call("folios/night-arc", revision=1)
    check(snapshot == packet["payload"]["snapshot"], "旧卷重新导入的规范化快照偏离基线封存内容")
    timeline = operator.call("folios/night-arc/timeline", revision=1)
    rows = {row["id"]: (row["min"], row["max"]) for row in timeline["events"]}
    check(rows["queue"] == (995, 1014) and rows["pulse"] == (None, None),
          f"旧卷历史时序结果漂移：{rows}")
    # 在当前实例复验基线封存件：摘要与结论必须原样重现。
    result = operator.call("verify", packet)
    check(result["digest"] == packet["digest"]
          == "2afcdd02272a279f8f368238c061f3229ac4244c7f04a415c0f24038ee4ed38d",
          "旧交接件摘要或复算身份变化")
    claim = result["claims"][0]
    check((claim["left"], claim["right"], claim["status"], claim["min"], claim["max"])
          == ("queue", "degrade", "before", 9, 15), f"旧交接件结论复算不一致：{claim}")
    # 独立接班实例（空库、独立服务）只复验、不写入事故事实。
    with instance(directory / "legacy-peer.sqlite3") as peer:
        peer_result = peer.call("verify", packet)
        check(peer_result["digest"] == packet["digest"], "独立实例复验旧交接件摘要不同")
        check(peer_result["claims"][0]["status"] == "before", "独立实例旧结论不复现")
        check(peer.call("folios") == [], "复验向接班库写入了事故事实")


INSPECTIONS = {"sample":sample,"intake":intake_check,"append":append,"switch":switching,"timeline":timeline,
               "pair":pair,"conflict":conflict,"window":window,"compare":compare,"seal":seal,"download":download,
               "replay":replay,"segments":segments_check,"legacy":legacy_compat}


def main():
    parser = argparse.ArgumentParser(description="运行合成事故材料的工作流检查")
    parser.add_argument("operation", choices=["all", *INSPECTIONS])
    args = parser.parse_args()
    operations = INSPECTIONS if args.operation == "all" else [args.operation]
    for name in operations:
        with TemporaryDirectory(prefix="relayrift-") as folder:
            directory = Path(folder)
            with instance(directory / "origin.sqlite3") as operator:
                if name in {"replay", "legacy"}:
                    INSPECTIONS[name](operator, directory)
                else:
                    INSPECTIONS[name](operator)
        print(f"{name} 通过")


if __name__ == "__main__":
    main()
