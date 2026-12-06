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
from .planning.drills import volume as acceptance_volume
from .encoding import digest, packed, read_json
from .records.schema import Database
from .web.server import listen


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


class Operator:
    def __init__(self, server):
        self.root = f"http://127.0.0.1:{server.server_port}"

    def call(self, route, body=None, code=200, **query):
        target = f"{self.root}/api/{route}"
        if query:
            target += "?" + urlencode(query, doseq=True)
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
    check(len(operator.call("demos")) == 3, "演习目录缺失")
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


def plan(operator):
    operator.call("folios", acceptance_volume())
    first = operator.call("folios/drill-anchors/plan", budget=1,
                          dispute=["early~late-early", "early~late-late"])
    second = operator.call("folios/drill-anchors/plan", budget=2,
                           dispute=["early~late-early", "early~late-late"])
    check(first["budget"] == 1 and second["budget"] == 2, "两个预算的计划未分别返回")

    check(first["recommended"]["guaranteed"] == 2, "预算 1 的最坏保证不符")
    check(second["recommended"]["guaranteed"] >= 2, "预算 2 的最坏保证低于预算 1")
    check(all(row["cost"] <= 2 for row in second["pending"] + [second["recommended"]]), "预算 2 的计划超出花费上限")
    check(operator.call("folios/drill-anchors/plan", budget=1, code=400)
          == {"error": "需要至少一条待分辨争议：plan?budget=N&dispute=left~right"}, "缺少争议时未拒绝")
    operator.call("folios/drill-anchors/plan", budget=1, dispute=["early~early"], code=400)
    check(operator.call("folios/drill-anchors/plan", budget=0,
                        dispute=["early~late-early"])["checked"] == 0, "预算 0 仍有可发组合")
    swarm = operator.call("swarm")
    check(len(swarm["recommended"]["probes"]) <= 5, "演习卷推荐超出预算 5")
    check(len(swarm["pending"]) <= 11, "演习卷候选过多")
    drill = operator.call("drill")
    check(drill["plus-one"]["can_occur"] is False, "演习卷 +1/+1 组合判定错误")
    check(drill["plus-one"]["compatible_worlds"] == 7, "演习卷相容回包世界数错误")

def replay(operator, directory):
    packet = operator.handoff()
    with instance(directory / "recipient.sqlite3") as recipient:
        result = recipient.call("verify", packet)
        check(result["digest"] == packet["digest"], "第二实例复算摘要不同")
        changed = {**packet["payload"],"claims":[]}
        recipient.call("verify", {"digest":digest(changed),"payload":changed}, code=400)
        check(recipient.call("folios") == [], "验收流程改变接受端事故事实")


INSPECTIONS = {"sample":sample,"intake":intake_check,"append":append,"switch":switching,"timeline":timeline,
               "pair":pair,"conflict":conflict,"window":window,"compare":compare,"seal":seal,"download":download,
               "replay":replay,"plan":plan}


def main():
    parser = argparse.ArgumentParser(description="运行合成事故材料的工作流检查")
    parser.add_argument("operation", choices=["all", *INSPECTIONS])
    args = parser.parse_args()
    operations = INSPECTIONS if args.operation == "all" else [args.operation]
    for name in operations:
        with TemporaryDirectory(prefix="relayrift-") as folder:
            directory = Path(folder)
            with instance(directory / "origin.sqlite3") as operator:
                if name == "replay":
                    replay(operator, directory)
                else:
                    INSPECTIONS[name](operator)
        print(f"{name} 通过")


if __name__ == "__main__":
    main()
