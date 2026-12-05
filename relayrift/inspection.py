"""Bounded smoke inspection with the shipped operational examples."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .catalog import intake
from .chronology.analysis import Chronology
from .encoding import digest, packed, read_json
from .records.schema import Database
from .review.handoff import verify as verify_handoff
from .review.supplement import verify_packet
from .web.server import listen

CAL_ECHO = {"id": "echo-commit", "left": "commit", "right": "echo", "low": -52, "high": -50,
            "source": "回执端后续校时"}
CAL_WATCH = {"id": "watch-span", "left": "watch", "right": "echo", "low": 975, "high": 985,
             "source": "观测器回挂校时"}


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
    check(len(operator.call("demos")) == 2, "演习目录缺失")
    check(operator.seed() == operator.seed(), "演习材料重载改变事实")
    check(len(operator.call("folios")) == 1, "演习材料重复登记成多卷")


def intake_check(operator):
    payload = intake("night-arc")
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


def supplemental(operator, directory):
    """Seal a chain of three supplements and exercise every refusal reason."""
    operator.seed()
    base = operator.handoff()
    state = operator.call("folios/night-arc/append", {"expected": 1, "facts": {"calibrations": [CAL_ECHO]}})
    check(state["revision"] == 2, "补交前的追加未推进修订")
    first = operator.call("folios/night-arc/supplements",
                          {"parent": base["digest"], "revision": 2, "memo": "补交回执校时",
                           "pairs": [["degrade", "reply"]]})
    check(first["payload"]["parent"]["digest"] == base["digest"], "首个补交未指向祖件")
    check(first["payload"]["changes"]["claims"][0]["before"]["status"] == "absent", "首次出现的事件未标为祖件缺失")
    check(first["payload"]["changes"]["claims"][0]["after"]["status"] == "before", "补交未重新裁定结论")
    check(first["payload"]["added"] == ["calibrations/echo-commit"], "新增事实未记入补交")
    operator.call("folios/night-arc/hold", {"expected": 2, "kind": "links", "id": "enqueue-pair", "hold": True})
    second = operator.call("folios/night-arc/supplements",
                           {"parent": first["digest"], "revision": 3, "memo": "搁置队列关联",
                            "pairs": [["admit", "queue"]]})
    check(second["payload"]["changes"]["held"] == ["links/enqueue-pair"], "补交未记录参与状态变化")
    operator.call("folios/night-arc/append", {"expected": 3, "facts": {"calibrations": [CAL_WATCH]}})
    third = operator.call("folios/night-arc/supplements",
                          {"parent": second["digest"], "revision": 4, "memo": "回挂观测器",
                           "pairs": [["pulse", "admit"]]})
    check(third["payload"]["changes"]["claims"][0]["after"]["status"] == "before", "第三次补交未给出锚定后的结论")
    check([row["revision"] for row in operator.call("folios/night-arc/handoffs")] == [4, 3, 2, 1],
          "交接列表未按修订列出补交链")
    check(operator.call(f"handoffs/{third['digest']}/lineage")["complete"], "本机补交链无法完整回读")

    with instance(directory / "chain.sqlite3") as recipient:
        accepted = [recipient.call("archive/handoffs", {"packet": packet})
                    for packet in (base, first, second, third)]
        check([row["revision"] for row in accepted] == [1, 2, 3, 4], "接收端未按链序接受补交")
        check(len(accepted[-1]["chain"]) == 4 and accepted[-1]["chain"][0]["kind"] == "handoff",
              "接收端未还原本次结论依赖的补交链")
        check(recipient.call("verify", third)["claims"][0]["status"] == "before", "接收端复算结论不同")
        check(recipient.call("folios") == [], "补交验收改变了接收端事故事实")
        check(recipient.call(f"handoffs/{third['digest']}") == third, "接收端下载补交件偏离原件")

    with instance(directory / "lacking.sqlite3") as lacking:
        lacking.call("archive/handoffs", {"packet": base})
        missing = lacking.call("verify", third, code=422)
        check(missing["reason"] == "missing_ancestor", "缺少中间补件时拒收理由不明确")
        check(lacking.call("folios") == [], "缺少中间补件时改动了接收端")
        lacking.call("archive/handoffs", {"packet": first})
        lacking.call("archive/handoffs", {"packet": second})
        check(lacking.call("archive/handoffs", {"packet": third})["revision"] == 4, "补齐中间件后仍拒收")

    with instance(directory / "rival.sqlite3") as rival:
        rival.call("folios", {"id": "night-arc", "title": "北廊写入抖动",
                              "facts": operator.call("folios/night-arc", revision=1)["facts"]})
        rival.call("folios/night-arc/append", {"expected": 1, "facts": {"calibrations": [
            {**CAL_ECHO, "low": -53, "high": -51, "source": "另一实例的校准回执"}]}})
        other = rival.call("folios/night-arc/handoffs",
                           {"revision": 2, "memo": "另一实例", "pairs": [["degrade", "reply"]]})
    check(other["digest"] != first["digest"], "两台实例应能各自封存同卷同修订号不同内容")

    with instance(directory / "strict.sqlite3") as strict:
        strict.call("archive/handoffs", {"packet": base})
        strict.call("archive/handoffs", {"packet": first})
        occupied = strict.call("archive/handoffs", {"packet": other}, code=422)
        check(occupied["reason"] == "revision_occupied", "同号异内容未按占用修订拒收")
        signed = {**first, "payload": {
            **first["payload"],
            "parent": {"format": other["payload"]["format"], "folio": "night-arc", "revision": 2,
                       "digest": other["digest"], "content": other["payload"]["snapshot_digest"]}}}
        signed["digest"] = digest(signed["payload"])
        wrong = strict.call("verify", signed, code=422)
        check(wrong["reason"] == "ancestor_identity", "拿错同号祖件未按身份拒收")
        forged = {**first, "payload": {**first["payload"], "snapshot": {
            **first["payload"]["snapshot"],
            "facts": {**first["payload"]["snapshot"]["facts"],
                      "calibrations": [row if row["id"] != "commit-delta" else {**row, "high": 400}
                                       for row in first["payload"]["snapshot"]["facts"]["calibrations"]]}}}}
        forged["payload"] = {**forged["payload"],
                             "snapshot_digest": digest(forged["payload"]["snapshot"]),
                             "report": Chronology(forged["payload"]["snapshot"]).report()}
        forged["digest"] = digest(forged["payload"])
        rewrite = strict.call("verify", forged, code=422)
        check(rewrite["reason"] == "identity_conflict" and "commit-delta" in rewrite["error"],
              "改写祖件同标识记录的理由不明确")
        check(strict.call("folios") == [], "拒收改变了接收端事故事实")

    class Archive:
        def __init__(self):
            self.packets = {}
        def keep(self, packet):
            self.packets[packet["digest"]] = packet
        def lookup(self, identity):
            return self.packets.get(identity)
        def same_revision(self, folio, revision):
            return [{"digest": key, "format": value["payload"]["format"],
                     "content": value["payload"]["snapshot_digest"]}
                    for key, value in self.packets.items()
                    if value["payload"]["snapshot"]["folio"] == folio
                    and value["payload"]["snapshot"]["revision"] == revision]
    offline = Archive()
    for packet in (base, first, second, third):
        offline.keep(packet)
    check(len(verify_packet(third, offline, verify_handoff)["chain"]) == 4, "离线复算未沿补交链还原")


INSPECTIONS = {"sample":sample,"intake":intake_check,"append":append,"switch":switching,"timeline":timeline,
               "pair":pair,"conflict":conflict,"window":window,"compare":compare,"seal":seal,"download":download,
               "replay":replay,"supplement":supplemental}


def main():
    parser = argparse.ArgumentParser(description="运行合成事故材料的工作流检查")
    parser.add_argument("operation", choices=["all", *INSPECTIONS])
    args = parser.parse_args()
    operations = INSPECTIONS if args.operation == "all" else [args.operation]
    for name in operations:
        with TemporaryDirectory(prefix="relayrift-") as folder:
            directory = Path(folder)
            with instance(directory / "origin.sqlite3") as operator:
                if name in {"replay", "supplement"}:
                    INSPECTIONS[name](operator, directory)
                else:
                    INSPECTIONS[name](operator)
        print(f"{name} 通过")


if __name__ == "__main__":
    main()
