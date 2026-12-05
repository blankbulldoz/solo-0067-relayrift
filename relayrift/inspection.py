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


def replay(operator, directory):
    packet = operator.handoff()
    with instance(directory / "recipient.sqlite3") as recipient:
        result = recipient.call("verify", packet)
        check(result["digest"] == packet["digest"], "第二实例复算摘要不同")
        changed = {**packet["payload"],"claims":[]}
        recipient.call("verify", {"digest":digest(changed),"payload":changed}, code=400)
        check(recipient.call("folios") == [], "验收流程改变接受端事故事实")


def joint(operator):
    """联合窗口计数：断连钟域、跨域链路、终点边界、搜索上限与矛盾卷。"""
    operator.call("demos/joint-window", {})
    route = "folios/joint-window/joint-window"

    isolated = operator.call(route, start=100, end=108, events="iso-zero,iso-eight")
    check(isolated["status"] == "ready", "联合计数未就绪")
    check((isolated["min_count"], isolated["max_count"]) == (0, 1),
          f"断连钟域对极值应为 0/1：{isolated['min_count']}/{isolated['max_count']}")
    check(isolated["min_proven"] and isolated["max_proven"], "断连钟域对极值未全部证明")
    for ext in ("minimum", "maximum"):
        arrangement = isolated[ext]["arrangement"]
        check(arrangement["evidence_check"]["valid"], "极值排布未通过全部在用证据校验")
        check(arrangement["count"] == sum(row["in_window"] for row in arrangement["selected"]),
              "排布条数与逐事件判定不一致")
    max_rows = {row["id"]: row for row in isolated["maximum"]["arrangement"]["selected"]}
    check(max_rows["iso-zero"]["reference_time"] == 100 and max_rows["iso-zero"]["in_window"],
          "最多排布未把本地 0 事件放在窗口起点 100")
    check(max_rows["iso-eight"]["reference_time"] == 108
          and max_rows["iso-eight"]["window_state"] == "out-after"
          and max_rows["iso-eight"]["at_endpoint"],
          "最多排布未让本地 8 事件恰好落在排除的终点 108")

    cross = operator.call(route, start=100, end=108, events="cross-a,cross-b")
    check((cross["min_count"], cross["max_count"]) == (0, 1),
          f"跨域链路组极值应为 0/1：{cross['min_count']}/{cross['max_count']}")
    check(cross["maximum"]["arrangement"]["evidence_check"]["valid"], "跨域组排布不满足在用证据")
    pair_times = cross["maximum"]["arrangement"]["times"]
    check(pair_times["cross-b"] - pair_times["cross-a"] == 8, "跨域链路间隔未在排布中成立")
    check(cross["minimum"]["arrangement"]["evidence_check"]["valid"], "跨域组最少排布不成立")

    endpoint = operator.call(route, start=100, end=108, events="end-tick")
    check((endpoint["min_count"], endpoint["max_count"]) == (0, 0), "终点事件应被半开窗口排除")
    end_row = endpoint["minimum"]["arrangement"]["selected"][0]
    check(end_row["reference_time"] == 108 and end_row["window_state"] == "out-after",
          "恰好落在窗口终点的验收输入未按终点外处理")
    start_point = operator.call(route, start=100, end=108, events="start-tick")
    check((start_point["min_count"], start_point["max_count"]) == (1, 1), "窗口起点应计入")
    start_row = start_point["minimum"]["arrangement"]["selected"][0]
    check(start_row["reference_time"] == 100 and start_row["in_window"], "窗口起点 100 未计入")
    boundary = operator.call(route, start=100, end=108, events="start-tick,end-tick")
    check((boundary["min_count"], boundary["max_count"]) == (1, 1), "起止边界组合计数异常")

    capped = operator.call(route, start=100, end=108, events="iso-zero,iso-eight", limit=1)
    check(capped["search"]["truncated"] and capped["search"]["checks"] <= 1, "搜索上限未生效")
    check(bool(capped["unproven"]), "达到上限后未列明未证明极值")
    check(capped["minimum"]["arrangement"]["evidence_check"]["valid"], "截断后给出的排布不成立")
    capped_zero = operator.call(route, start=100, end=108, events="iso-zero,iso-eight", limit=0)
    check(capped_zero["search"]["limit"] == 0 and capped_zero["search"]["truncated"],
          "零上限未报告截断")
    check(bool(capped_zero["unproven"]), "零上限时应声明未证明极值")
    operator.call(route, start=100, end=108, events="end-tick", limit="abc", code=400)
    operator.call(route, start=100, end=108, events="missing-event", code=400)
    operator.call(route, start=100, end=108, code=400)

    posted = operator.call("folios/joint-window/joint-window",
                          {"revision": 1, "start": 100, "end": 108,
                           "events": ["iso-zero", "iso-eight"]})
    check((posted["min_count"], posted["max_count"]) == (0, 1), "POST 联合计数与 GET 不一致")

    prompt_volume = {
        "id": "prompt-isolated", "title": "提示词断连钟域验收",
        "facts": {
            "clocks": [{"id": "silent", "label": "不与参考钟相连"}],
            "events": [
                {"id": "a0", "clock": "silent", "label": "本地 0", "local": 0, "error": 0, "source": "验收"},
                {"id": "a8", "clock": "silent", "label": "本地 8", "local": 8, "error": 0, "source": "验收"},
            ],
            "calibrations": [], "links": [],
        },
    }
    operator.call("folios", prompt_volume)
    prompt_result = operator.call("folios/prompt-isolated/joint-window",
                                  start=100, end=108, events="a0,a8")
    check((prompt_result["min_count"], prompt_result["max_count"]) == (0, 1),
          "提示词原始场景的极值不是 0/1")
    check(prompt_result["minimum"]["proven"] and prompt_result["maximum"]["proven"],
          "提示词场景极值未证明")

    operator.seed("split-chime")
    conflict = operator.call("folios/split-chime/joint-window",
                             revision=1, start=100, end=200, events="send,receive")
    check(conflict["status"] == "conflict" and conflict["total"] < 0 and len(conflict["cycle"]) >= 3,
          "矛盾卷的联合计数未返回原始矛盾环")
    operator.call("folios/split-chime/hold",
                  {"expected": 1, "kind": "links", "id": "relay-claim", "hold": True})
    recovered = operator.call("folios/split-chime/joint-window",
                              revision=2, start=140, end=147, events="send,receive")
    check(recovered["status"] == "ready"
          and (recovered["min_count"], recovered["max_count"]) == (2, 2),
          "搁置矛盾证据后联合计数未恢复为可复核结果")


INSPECTIONS = {"sample":sample,"intake":intake_check,"append":append,"switch":switching,"timeline":timeline,
               "pair":pair,"conflict":conflict,"window":window,"joint":joint,"compare":compare,"seal":seal,"download":download,"replay":replay}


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
