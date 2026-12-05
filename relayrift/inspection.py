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


def threshold_folio():
    return {
        "id": "threshold-abc", "title": "阈值解释三事件",
        "facts": {
            "clocks": [{"id": "ca", "label": "A 采集器"}, {"id": "cb", "label": "B 采集器"},
                       {"id": "cc", "label": "C 采集器"}],
            "events": [
                {"id": "ev-a", "clock": "ca", "label": "事件 A", "local": 0, "error": 0, "source": "目击 A"},
                {"id": "ev-b", "clock": "cb", "label": "事件 B", "local": 0, "error": 0, "source": "目击 B"},
                {"id": "ev-c", "clock": "cc", "label": "事件 C", "local": 0, "error": 0, "source": "目击 C"},
            ],
            "calibrations": [],
            "links": [
                {"id": "ba-cap", "left": "ev-a", "right": "ev-b", "low": None, "high": 6, "source": "旧证据 B−A ≤ 6"},
                {"id": "cb-gap", "left": "ev-b", "right": "ev-c", "low": 5, "high": None, "source": "旧证据 C−B ≥ 5"},
            ],
        },
    }


def explain(operator):
    operator.call("folios", threshold_folio())
    append_route = "folios/threshold-abc/append"
    additions = {"facts": {"links": [
        {"id": "ba-raise", "left": "ev-a", "right": "ev-b", "low": 10, "high": None, "source": "新证据 B−A ≥ 10"},
        {"id": "ca-raise", "left": "ev-a", "right": "ev-c", "low": 16, "high": None, "source": "新证据 C−A ≥ 16"},
    ]}}
    operator.call(append_route, {"expected": 1, **additions})
    operator.call("folios/threshold-abc/hold",
                  {"expected": 2, "kind": "links", "id": "ba-cap", "hold": True})
    route = "folios/threshold-abc/explain"
    result = operator.call(route, old=1, new=3, left="ev-a", right="ev-c", threshold=14, budget=64)
    check(result["status"] == "proven" and result["exhausted"], "穷尽搜索未证实变动组")
    check(result["baseline"]["lower"] is None, "旧修订 C−A 下界应为无界")
    hits = {tuple(item["changes"]): item for item in result["explanations"]}
    single = hits.get(("links/ca-raise",))
    pair = hits.get(("links/ba-cap", "links/ba-raise"))
    check(single is not None and single["size"] == 1 and single["lower"] == 16, "缺少单项替代解释")
    check(pair is not None and pair["size"] == 2 and pair["lower"] == 15, "缺少包含两项变动的解释")
    check(all(item["lower"] > 14 for item in result["explanations"]), "返回了未严格超过阈值的解释")
    contradiction = next((row for row in result["conflicts"] if row["changes"] == ["links/ba-raise"]), None)
    check(contradiction is not None and contradiction["total"] < 0, "未定位中间矛盾的负环")
    check({edge["fact"] for edge in contradiction["cycle"]} == {"links/ba-raise", "links/ba-cap"},
          "矛盾环缺少原始证据定位")
    check(all("links/ba-raise" not in item["changes"] or len(item["changes"]) > 1
              for item in result["explanations"]), "矛盾被当成了阈值证明")
    capped = operator.call(route, old=1, new=3, left="ev-a", right="ev-c", threshold=14, budget=3)
    check(capped["status"] == "partial" and not capped["exhausted"], "工作量上限未标记为尚未穷尽")
    check(capped["used"] <= 3, "接口超出工作量上限")
    hopeless = operator.call(route, old=1, new=3, left="ev-a", right="ev-c", threshold=20, budget=64)
    check(hopeless["status"] == "none" and hopeless["exhausted"] and hopeless["explanations"] == [],
          "穷尽无解时未明确返回没有解释")
    head = operator.call("folios/threshold-abc")
    check(head["revision"] == 3 and head["held"] == ["links/ba-cap"], "生成解释改写了复盘卷")
    check(all(item.get("dangling") is None for item in result["conflicts"]), "矛盾结果混入悬空标记")
    operator.call(route, old=1, new=9, left="ev-a", right="ev-c", threshold=14, code=404)
    operator.call(route, old=1, new=3, left="ev-a", right="ev-a", threshold=14, code=400)
    operator.call(route, old=1, new=3, left="ev-a", right="ev-c", threshold=14, budget=0, code=400)

    # 新事件与引用它的链路必须一起应用，单加链路标记为端点悬空而非崩溃
    operator.call("folios", {
        "id": "dangling-case", "title": "悬空端点",
        "facts": {
            "clocks": [{"id": "d1", "label": "钟一"}, {"id": "d2", "label": "钟二"}],
            "events": [{"id": "d-a", "clock": "d1", "label": "A", "local": 0, "error": 0, "source": "s"}],
            "calibrations": [], "links": [],
        },
    })
    operator.call("folios/dangling-case/append", {"expected": 1, "facts": {
        "events": [{"id": "d-c", "clock": "d2", "label": "C", "local": 30, "error": 0, "source": "s"}],
        "links": [{"id": "d-link", "left": "d-a", "right": "d-c", "low": 20, "high": None, "source": "跨钟域链路"}],
    }})
    dangling = operator.call("folios/dangling-case/explain", old=1, new=2,
                             left="d-a", right="d-c", threshold=14, budget=64)
    hit_keys = {tuple(item["changes"]) for item in dangling["explanations"]}
    assert_key = ("events/d-c", "links/d-link")
    check(assert_key in hit_keys, "缺少事件与链路同时应用的解释")
    check(("links/d-link",) not in hit_keys, "悬空链路被当成了独立解释")
    check(any(item["evidence"] == "links/d-link" for item in dangling["dangling"]), "未标记悬空端点组合")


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


INSPECTIONS = {"sample":sample,"intake":intake_check,"append":append,"switch":switching,"timeline":timeline,
               "pair":pair,"conflict":conflict,"window":window,"compare":compare,"explain":explain,
               "seal":seal,"download":download,"replay":replay}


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
