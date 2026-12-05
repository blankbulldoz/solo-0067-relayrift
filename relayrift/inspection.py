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
from .review import rehearsal as rehearsal_mod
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


def rehearsal(operator, directory):
    check(len(operator.call("rehearsal-demos")) == 3, "预演示例目录缺失")
    loaded = operator.call("rehearsal-demos/rehearsal-duet", {})
    snapshot, plan = loaded["snapshot"], loaded["plan"]
    check(snapshot["revision"] == 1 and not snapshot["held"], "预演示例未落在初始修订")
    ticket = operator.call("folios/relay-duet/rehearse", {"revision": 1, "plan": plan, "budget_ms": 10000})
    outcome = ticket["payload"]["outcome"]
    check(ticket["digest"] == digest(ticket["payload"]), "预演单摘要与内容不符")
    check(outcome["status"] == "optimal" and outcome["cost"] == 9, f"双环预演结论异常：{outcome['status']} {outcome['cost']}")
    check(outcome["disable"] == ["bs-shared", "hop-a"], f"平手稳定选取异常：{outcome['disable']}")
    check({row["bundle"] for row in outcome["sources"]} == {"bs-shared", "hop-a"}, "冲突来源未覆盖全部处置束")
    verdict = operator.call("rehearsals/verify", ticket)
    check(verdict["verdict"] == "confirmed" and verdict["consistent"] and verdict["optimal"], "同事复核未通过")
    forged = {**ticket["payload"], "outcome": {**outcome, "cost": 5}}
    cheap = operator.call("rehearsals/verify", {"digest": digest(forged), "payload": forged})
    check(cheap["verdict"] == "rejected", "虚报低代价的预演单未被拒")
    operator.call("rehearsals/verify", {"digest": digest(ticket["payload"]), "payload": {**ticket["payload"], "window_ms": 5}}, code=400)
    operator.call("folios/relay-duet/rehearse", {"revision": 1, "plan": plan, "budget_ms": 10001}, code=400)
    operator.call("folios/relay-duet/rehearse", {"revision": 9, "plan": plan}, code=404)
    operator.call("folios/relay-duet/hold", {"expected": 1, "kind": "links", "id": "hop-recount", "hold": True})
    held = operator.call("folios/relay-duet/rehearse", {"revision": 2, "plan": plan, "budget_ms": 10000})["payload"]["outcome"]
    check(held["status"] == "optimal" and held["cost"] == 5 and held["disable"] == ["bs-shared"], "已有搁置未在预演中生效")
    check(operator.call("folios/relay-duet")["revision"] == 2, "预演改动了卷的当前修订")
    again = operator.call("folios/relay-duet/rehearse", {"revision": 1, "plan": plan, "budget_ms": 10000})
    check(again["payload"]["outcome"]["cost"] == 9, "历史修订上的预演未保持明确基准")
    with instance(directory / "duty-b.sqlite3") as colleague:
        result = colleague.call("rehearsals/verify", ticket)
        check(result["verdict"] == "confirmed" and result["revision"] == 1, "独立实例以同一修订复核未通过")
        check(colleague.call("folios") == [], "复核流程在同事实例写入事故事实")


def rehearsal_blocked(operator):
    loaded = operator.call("rehearsal-demos/rehearsal-duet-locked", {})
    ticket = operator.call("folios/relay-duet-locked/rehearse", {"revision": 1, "plan": loaded["plan"], "budget_ms": 10000})
    outcome = ticket["payload"]["outcome"]
    check(outcome["status"] == "infeasible" and outcome["cost"] is None and not outcome["disable"], "必保受限未判为确定无解")
    blocked = {item["fact"] for cycle in outcome["blocking"] for item in cycle["items"] if item["must_keep"]}
    check({"calibrations/shared-span", "calibrations/local-tight"} <= blocked, f"挡住签收的证据未标出：{blocked}")
    check(operator.call("rehearsals/verify", ticket)["verdict"] == "confirmed", "无解结论复核未通过")


def rehearsal_merged(operator):
    loaded = operator.call("rehearsal-demos/rehearsal-merged", {})
    plan = loaded["plan"]
    ticket = operator.call("folios/rehearsal-merged/rehearse", {"revision": 1, "plan": plan, "budget_ms": 10000})
    outcome = ticket["payload"]["outcome"]
    check(outcome["status"] == "optimal" and outcome["cost"] == 131, f"合并卷预演结论异常：{outcome['status']} {outcome['cost']}")
    chosen = set(outcome["disable"])
    check(len(chosen) == 29 and "g24-share" not in chosen and {"g24-low", "g24-high"} <= chosen, "必保束被停用或必保组处置异常")
    check({f"x-link-{number}" for number in range(1, 5)} <= chosen, "跨组冲突未被跨组束化解")
    check(outcome["lower_bound"] == 131 and outcome["cost_proven"], "合并卷最优性未闭合")
    check(operator.call("rehearsals/verify", ticket)["verdict"] == "confirmed", "合并卷复核未通过")
    rushed = operator.call("folios/rehearsal-merged/rehearse", {"revision": 1, "plan": plan, "budget_ms": 0})
    rushed_outcome = rushed["payload"]["outcome"]
    check(rushed_outcome["status"] == "no_feasible_within_window" and rushed_outcome["cost"] is None, "窗口耗尽时未明确标出可行处置缺失")
    check(operator.call("rehearsals/verify", rushed)["verdict"] == "open", "未闭合预演单被误签收")


def rehearsal_window(operator):
    loaded = operator.call("rehearsal-demos/rehearsal-merged", {})
    snapshot = loaded["snapshot"]
    calls = []

    def fake_clock():
        calls.append(1)
        return 0.0 if len(calls) <= 2 else 20000.0

    plan = rehearsal_mod.validate_plan(snapshot, loaded["plan"])
    outcome = rehearsal_mod.run_rehearsal(snapshot, plan, 10000, fake_clock)
    check(outcome["status"] == "feasible_unproven", f"窗口耗尽未给出可行处置：{outcome['status']}")
    check(outcome["cost"] == 131 and outcome["lower_bound"] < 131, "可行处置或未闭合代价界缺失")
    items = {item for entry in plan["bundles"] if entry["id"] in outcome["disable"] for item in entry["items"]}
    trial = {**snapshot, "held": sorted(set(snapshot["held"]) | items)}
    check(not Chronology(trial).cycle, "已核实的可行处置仍存在矛盾环")


INSPECTIONS = {"sample":sample,"intake":intake_check,"append":append,"switch":switching,"timeline":timeline,
               "pair":pair,"conflict":conflict,"window":window,"compare":compare,"seal":seal,"download":download,
               "replay":replay,"rehearsal":rehearsal,"rehearsal-blocked":rehearsal_blocked,
               "rehearsal-merged":rehearsal_merged,"rehearsal-window":rehearsal_window}


def main():
    parser = argparse.ArgumentParser(description="运行合成事故材料的工作流检查")
    parser.add_argument("operation", choices=["all", *INSPECTIONS])
    args = parser.parse_args()
    operations = INSPECTIONS if args.operation == "all" else [args.operation]
    for name in operations:
        with TemporaryDirectory(prefix="relayrift-") as folder:
            directory = Path(folder)
            with instance(directory / "origin.sqlite3") as operator:
                if name in {"replay", "rehearsal"}:
                    INSPECTIONS[name](operator, directory)
                else:
                    INSPECTIONS[name](operator)
        print(f"{name} 通过")


if __name__ == "__main__":
    main()
