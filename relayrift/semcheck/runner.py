"""语义核验运行器：经真实 HTTP 接口对照独立判定器。

运行分四档，全部通过服务的同源 JSON 接口完成，不直接调用生产内部函数：

* ``small``  —— 7 个小规模样本，oracle 有限域穷举给出独立判定，接口复算对照；
* ``long``   —— 4 个长链材料，先验证穷举边界主动拒绝，再做变形核验；
* ``handoff`` —— 封存交接件并在干净实例（独立 SQLite 库）原样复算；
* ``replay`` —— 从失败时落盘的用例文件单独重放。
"""
import argparse
import ast
import copy
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import fixtures
from .oracle import (ScopeExceeded, contradiction, event_range, membership,
                     order_status, pair_range, solve)
from ..encoding import digest, packed, read_json
from ..records.schema import Database
from ..web.server import listen

PACKAGE_ROOT = Path(__file__).resolve().parent
# 独立判定器只允许依赖标准库与本包的样本/数据结构，禁止碰生产时序闭包。
FORBIDDEN_IMPORT_PREFIXES = ("relayrift.chronology",)


class CheckFailure(RuntimeError):
    def __init__(self, check_id, assertion, expected, actual, detail=None, replay=None):
        super().__init__(assertion)
        self.check_id = check_id
        self.assertion = assertion
        self.expected = expected
        self.actual = actual
        self.detail = detail or {}
        # replay 描述如何在干净实例上单独复现该断言（请求视图与比对路径）。
        self.replay = replay

    def render(self):
        lines = [f"[失败] {self.check_id}：{self.assertion}",
                 f"  期望：{json.dumps(self.expected, ensure_ascii=False)}",
                 f"  实际：{json.dumps(self.actual, ensure_ascii=False)}"]
        if self.detail:
            lines.append(f"  细节：{json.dumps(self.detail, ensure_ascii=False)}")
        return "\n".join(lines)


class Client:
    def __init__(self, server):
        self.root = f"http://127.0.0.1:{server.server_port}"

    def call(self, route, body=None, code=200, **query):
        target = f"{self.root}/api/{route}"
        if query:
            target += "?" + urlencode(query)
        data = packed(body).encode() if body is not None else None
        request = Request(target, data=data, headers={"Content-Type": "application/json"})
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            if response.code != code:
                raise CheckFailure(route, f"接口返回 HTTP {response.code}（预期 {code}）",
                                   code, response.code, {"body": read_json(response.read())})
            return read_json(response.read())


@contextmanager
def server(storage):
    httpd = listen(Database(storage), 0)
    with ThreadPoolExecutor() as pool:
        job = pool.submit(httpd.serve_forever, 0.02)
        try:
            yield Client(httpd)
        finally:
            httpd.shutdown()
            job.result()


# ---------------------------------------------------------------------------
# 独立性守卫：核验代码不得导入生产闭包，否则"独立对照"失效。
# ---------------------------------------------------------------------------

def audit_independence():
    for path in PACKAGE_ROOT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            name = None
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                if name.startswith(FORBIDDEN_IMPORT_PREFIXES):
                    raise CheckFailure(
                        "guard/independence",
                        f"核验模块 {path.name} 不得导入生产时序闭包 {name}",
                        "仅标准库与 semcheck 内部模块", name, {})
    return True


# ---------------------------------------------------------------------------
# 小规模判定
# ---------------------------------------------------------------------------

def register(client, folio_data):
    return client.call("folios", folio_data)


def oracle_timeline(facts, held=()):
    report = solve(facts, held)
    rows = {}
    for row in facts["events"]:
        rows[row["id"]] = event_range(report, row["id"])
    return report, rows


def evaluate_small_case(client, case_id, folio_data, checks):
    register(client, folio_data)
    facts, identity = folio_data["facts"], folio_data["id"]
    report, oracle_rows = oracle_timeline(facts)

    # 边界稳健性由判定器内部的两道见证保证，这里做显式守门：
    # 1. 可行分量在松弛收敛后再多做两轮，逐节点域必须稳定（界没给小）；
    #    矛盾分量的界会持续收缩到翻转，不稳定是矛盾的正常表现，不适用。
    # 2. 可行分量中受约束变量的可行极值不得顶到健全性包络（未被固定
    #    绝对界裁剪）。
    for component in report["components"]:
        if not component["result"].assignments:
            continue
        if not component["domains_stable"]:
            raise CheckFailure(
                f"{case_id}/bound-stability", "追加松弛轮次后逐节点域仍在变化，界给小了",
                "domains_stable=true", False,
                {"nodes": component["nodes"]},
                build_replay(folio_data, {"kind": "conflict"}))
        if component["touched_wall"]:
            raise CheckFailure(
                f"{case_id}/bound-wall", "受约束变量的可行值顶到健全性包络，规模越界",
                "touched_wall=false", True,
                {"nodes": component["nodes"]},
                build_replay(folio_data, {"kind": "conflict"}))

    for index, spec in enumerate(checks, 1):
        cid = f"{case_id}/check{index}"
        try:
            run_small_spec(client, cid, identity, facts, report, oracle_rows, spec)
        except CheckFailure as failure:
            failure.replay = build_replay(folio_data, spec)
            raise


def run_small_spec(client, cid, identity, facts, report, oracle_rows, spec):
    kind = spec["kind"]
    if kind == "timeline":
        api = client.call(f"folios/{identity}/timeline")
        api_row = next(item for item in api["events"] if item["id"] == spec["id"])
        actual = (api_row["min"], api_row["max"])
        oracle_value = oracle_rows[spec["id"]]
        if oracle_value != tuple(spec["expect"]):
            raise CheckFailure(cid, spec["assertion"], spec["expect"], oracle_value,
                               {"side": "oracle", "event": spec["id"]})
        if actual != tuple(spec["expect"]):
            raise CheckFailure(cid, spec["assertion"], spec["expect"], actual,
                               {"side": "api", "event": spec["id"]})
    elif kind == "pair":
        minimum, maximum = pair_range(report, spec["left"], spec["right"])
        oracle_value = (minimum, maximum, order_status(minimum, maximum))
        if oracle_value != tuple(spec["expect"]):
            raise CheckFailure(cid, spec["assertion"], spec["expect"], oracle_value,
                               {"side": "oracle"})
        api = client.call(f"folios/{identity}/pair",
                          left=spec["left"], right=spec["right"])
        actual = (api["min"], api["max"], api["status"])
        if actual != tuple(spec["expect"]):
            raise CheckFailure(cid, spec["assertion"], spec["expect"], actual,
                               {"side": "api"})
        # 证明路径自检：上界路径权和必须等于接口给出的 max，下界同理。
        if maximum is not None:
            upper_sum = sum(edge["upper"] for edge in api["upper_proof"])
            if upper_sum != maximum:
                raise CheckFailure(cid, "上界证明路径权和与紧上界不一致",
                                   maximum, upper_sum, {"side": "api-proof"})
        if minimum is not None:
            lower_sum = sum(edge["upper"] for edge in api["lower_proof"])
            if lower_sum != -minimum:
                raise CheckFailure(cid, "下界证明路径权和与紧下界不一致",
                                   -minimum, lower_sum, {"side": "api-proof"})
    elif kind == "window":
        api = client.call(f"folios/{identity}/window",
                          start=spec["start"], end=spec["end"])
        api_membership = {item["id"]: item["membership"] for item in api["events"]}
        oracle_membership = {}
        for row in facts["events"]:
            minimum, maximum = event_range(report, row["id"])
            oracle_membership[row["id"]] = membership(
                minimum, maximum, spec["start"], spec["end"])
        for target, expected_state in spec["membership"].items():
            if oracle_membership[target] != expected_state:
                raise CheckFailure(cid, spec["assertion"], expected_state,
                                   oracle_membership[target],
                                   {"side": "oracle", "event": target})
            if api_membership[target] != expected_state:
                raise CheckFailure(cid, spec["assertion"], expected_state,
                                   api_membership[target],
                                   {"side": "api", "event": target})
    elif kind == "conflict":
        if report["feasible"]:
            raise CheckFailure(cid, spec["assertion"], "矛盾（穷举无解）",
                               "oracle 判定可行", {"side": "oracle"})
        api = client.call(f"folios/{identity}/timeline")
        if api["status"] != "conflict" or api["total"] >= 0:
            raise CheckFailure(cid, spec["assertion"],
                               {"status": "conflict", "total": "<0"}, api,
                               {"side": "api"})
        ring = api["cycle"]
        if not all(a["to"] == b["from"] for a, b in zip(ring, ring[1:] + ring[:1])):
            raise CheckFailure(cid, "矛盾环的证据没有首尾相接", "闭合环", ring, {})
        involved = {edge["fact"] for edge in ring}
        if not involved <= set(spec["facts"]):
            raise CheckFailure(cid, "矛盾环包含未预期的证据",
                               sorted(spec["facts"]), sorted(involved), {})
        if not involved <= set(contradiction(report)):
            raise CheckFailure(cid, "oracle 定位的矛盾证据未覆盖接口冲突环",
                               sorted(involved), contradiction(report), {})
    else:  # pragma: no cover - 样本构造错误应在开发期暴露
        raise CheckFailure(cid, f"未知检查类型 {kind}", kind, None, {})


def evaluate_native_null_case(client):
    """oracle 原生 None 边自检：真单侧约束也不能把浮动分量判成无解。"""
    cid = "sm04/native-null"
    variant = copy.deepcopy(fixtures.sm04_one_sided_bridge()["facts"])
    target = next(row for row in variant["links"] if row["id"]
                  == fixtures.SM04_ORACLE_ONLY["nullify_link"])
    target_id = target["id"]
    target["low"] = None
    left_event, right_event, low, high, status = fixtures.SM04_ORACLE_ONLY["expect_pair"]
    report = solve(variant)
    if not report["feasible"]:
        raise CheckFailure(cid, "真正的单侧约束把未锚定分量误判成无解",
                           "可行", contradiction(report), {})
    minimum, maximum = pair_range(report, left_event, right_event)
    actual = (minimum, maximum, order_status(minimum, maximum))
    if actual != (low, high, status):
        raise CheckFailure(cid, "原生单侧约束的紧时差不符合预期",
                           (low, high, status), actual, {"link": target_id})
    absolute_low, absolute_high = event_range(report, right_event)
    if absolute_low is not None or absolute_high != high + 10:
        raise CheckFailure(
            cid, "原生单侧桥只封上界：浮动事件绝对时间必须下界无界、上界为 12",
            (None, high + 10), (absolute_low, absolute_high), {})


def run_small(client):
    passed = []
    for case_id, builder, checks in fixtures.SMALL_CASES:
        evaluate_small_case(client, case_id, builder(), checks)
        passed.append(case_id)
    evaluate_native_null_case(client)
    passed.append("sm04/native-null")
    return passed


# ---------------------------------------------------------------------------
# 长链变形核验
# ---------------------------------------------------------------------------

def chain_pair(client, identity, left, right):
    data = client.call(f"folios/{identity}/pair", left=left, right=right)
    return data["min"], data["max"], data["status"]


def expect_scope_guard(folio_data, case_id):
    try:
        solve(folio_data["facts"])
    except ScopeExceeded as exc:
        return str(exc)
    raise CheckFailure(f"{case_id}/scope-guard",
                       "长链材料应当被小规模穷举边界挡下并改走变形核验",
                       "ScopeExceeded", "穷举返回了结果", {})


def run_long(client):
    passed = []

    # LG01：望远镜求和、平移不变性、冗余紧约束三种变形。
    base = fixtures.lg01_telescoping_chain()
    expect_scope_guard(base, "lg01")
    identity = base["id"]
    register(client, base)
    length = fixtures.CHAIN_LENGTH
    first, last = "n00", f"n{length - 1:02d}"
    span = 2 * (length - 1)
    minimum, maximum, status = chain_pair(client, identity, first, last)
    if (minimum, maximum, status) != (span, span, "before"):
        raise CheckFailure("lg01/telescope",
                           "39 条步长 2 的链路望远镜求和应为紧时差 78",
                           (span, span, "before"), (minimum, maximum, status), {})
    # 抽样核对相邻步长与中间段，证明不是只对首尾成立。
    mid = f"n{length // 2:02d}"
    if chain_pair(client, identity, first, mid) != (length, length, "before"):
        raise CheckFailure("lg01/telescope-mid", "中间段望远镜求和应为紧时差 40",
                           (length, length, "before"),
                           chain_pair(client, identity, first, mid), {})
    if chain_pair(client, identity, "n00", "n01") != (2, 2, "before"):
        raise CheckFailure("lg01/telescope-step", "单步紧时差应为 2",
                           (2, 2, "before"),
                           chain_pair(client, identity, "n00", "n01"), {})

    translated = copy.deepcopy(base)
    translated["id"] = "lg01-shift"
    for row in translated["facts"]["events"]:
        if row["clock"] == "line":
            row["local"] += 12345
    register(client, translated)
    shifted = chain_pair(client, translated["id"], first, last)
    if shifted != (span, span, "before"):
        raise CheckFailure("lg01/translation",
                           "未锚定钟域整体平移 local 不应改变任何时差结论",
                           (span, span, "before"), shifted, {"shift": 12345})

    tightened = copy.deepcopy(base)
    tightened["id"] = "lg01-tight"
    tightened["facts"]["links"].append(
        fixtures.link("redundant-endpoint", first, last, span, span))
    register(client, tightened)
    if chain_pair(client, tightened["id"], first, last) != (span, span, "before"):
        raise CheckFailure("lg01/redundant-tight",
                           "加入与求和结果一致的紧约束不应改变裁决",
                           (span, span, "before"),
                           chain_pair(client, tightened["id"], first, last), {})
    passed.extend(["lg01/scope-guard", "lg01/telescope", "lg01/telescope-mid",
                   "lg01/telescope-step", "lg01/translation", "lg01/redundant-tight"])

    # LG02：长负环，穷举挡下后由接口定位闭环，独立算术核对环和。
    conflict_case = fixtures.lg02_long_conflict_cycle()
    expect_scope_guard(conflict_case, "lg02")
    register(client, conflict_case)
    report = client.call(f"folios/{conflict_case['id']}/timeline")
    # 望远镜求和：39 条步长边把 n39-n00 钉死为 78。闭合证据 [1,77] 给
    # n00-n39 上界 77（即 n39-n00 下界 -77），与 78 互斥。取闭合正向边
    # high=77 再接 39 条步长边的反向边（各 -2），得到环和 77-78=-1。
    ring = report.get("cycle", [])
    ring_sum = sum(edge["upper"] for edge in ring)
    if report["status"] != "conflict" or report["total"] >= 0 or ring_sum >= 0:
        raise CheckFailure("lg02/conflict", "长链末端应构成负权环（环和为负）",
                           {"status": "conflict", "total": "<0"},
                           {"status": report["status"], "total": report.get("total"),
                            "ring_sum": ring_sum}, {})
    ring_facts = {edge["fact"] for edge in ring}
    if "links/closing-contradiction" not in ring_facts:
        raise CheckFailure("lg02/conflict-ring", "矛盾环必须包含闭合证据",
                           "links/closing-contradiction", sorted(ring_facts), {})
    passed.extend(["lg02/scope-guard", "lg02/conflict"])

    # LG03：锚定长链上的窗口平移，半开终点语义在长材料上依旧成立。
    window_case = fixtures.lg03_chain_window()
    expect_scope_guard(window_case, "lg03")
    register(client, window_case)
    window_identity = window_case["id"]
    window = client.call(f"folios/{window_identity}/window", start=18, end=22)
    rows = {item["id"]: item["membership"] for item in window["events"]}
    expected_membership = {"edge-mark": "inside", "n11": "open", "jitter": "open"}
    actual_membership = {key: rows.get(key) for key in expected_membership}
    if actual_membership != expected_membership:
        raise CheckFailure(
            "lg03/window-endpoint",
            "长链窗口 [18,22)：钉在起点的 edge-mark 在内；n11 最大值恰为终点 22，"
            "不能算入，归未定；jitter 跨越终点同样未定",
            expected_membership, actual_membership, {})
    shifted_window = client.call(f"folios/{window_identity}/window", start=19, end=23)
    shifted_rows = {item["id"]: item["membership"] for item in shifted_window["events"]}
    # 平移后 jitter [17,23] 仍有一个可行时刻 23 落在终点，依旧未定；
    # 而 n11 的范围 [19,25] 同样跨越终点，半开语义在两个窗口上一致。
    if shifted_rows.get("jitter") != "open" or shifted_rows.get("n11") != "open":
        raise CheckFailure("lg03/window-shift",
                           "窗口整体平移后，跨终点事件仍应保持未定",
                           {"jitter": "open", "n11": "open"},
                           {"jitter": shifted_rows.get("jitter"),
                            "n11": shifted_rows.get("n11")}, {})
    passed.extend(["lg03/scope-guard", "lg03/window"])

    # LG04：纯边界守卫演示，确认穷举器对超界材料保持沉默而不是硬给结论。
    guard_case = fixtures.lg04_scope_guard_demo()
    expect_scope_guard(guard_case, "lg04")
    register(client, guard_case)
    if chain_pair(client, guard_case["id"], "n00", "n01") != (2, 2, "before"):
        raise CheckFailure("lg04/api-still-works", "超穷举范围不影响生产接口正常出结论",
                           (2, 2, "before"),
                           chain_pair(client, guard_case["id"], "n00", "n01"), {})
    passed.extend(["lg04/scope-guard", "lg04/api-still-works"])
    return passed


# ---------------------------------------------------------------------------
# 交接件干净实例复算
# ---------------------------------------------------------------------------

def run_handoff(workdir):
    passed = []
    origin_db, recipient_db = workdir / "origin.sqlite3", workdir / "recipient.sqlite3"
    packet_path = workdir / "handoff-sm01.json"
    with server(origin_db) as origin:
        folio_data = fixtures.sm01_unanchored_pair()
        register(origin, folio_data)
        sealed = origin.call(
            "folios/sm01/handoffs",
            {"revision": 1, "memo": "事故报告语义核验交接件",
             "pairs": [["pulse", "pulse-end"]]})
        packet_path.write_text(packed(sealed), encoding="utf-8")
        # 封存结论必须与穷举器独立判定一致。
        claim = sealed["payload"]["claims"][0]
        if (claim["min"], claim["max"], claim["status"]) != (8, 10, "before"):
            raise CheckFailure("handoff/seal-claim",
                               "封存的未锚定时差结论与独立判定不一致",
                               (8, 10, "before"),
                               (claim["min"], claim["max"], claim["status"]), {})
        if sealed["payload"]["snapshot_digest"] != digest(sealed["payload"]["snapshot"]):
            raise CheckFailure("handoff/snapshot-digest", "快照摘要无法独立重算",
                               sealed["payload"]["snapshot_digest"],
                               digest(sealed["payload"]["snapshot"]), {})
        passed.append("handoff/seal")

    with server(recipient_db) as recipient:
        replay = recipient.call("verify", sealed)
        if replay["digest"] != sealed["digest"]:
            raise CheckFailure("handoff/replay", "干净实例复算摘要与封存件不一致",
                               sealed["digest"], replay["digest"], {})
        if recipient.call("folios") != []:
            raise CheckFailure("handoff/no-write", "验收复算不得写入接收端事故事实",
                               [], recipient.call("folios"), {})
        # 篡改内容但保留原摘要：破坏摘要-内容一致性，必须拒收。
        tampered = copy.deepcopy(sealed)
        tampered["payload"]["memo"] = "被篡改的说明"
        recipient.call("verify", {"digest": sealed["digest"],
                                  "payload": tampered["payload"]}, code=400)
        # 规范化契约：改动快照结构同样拒收。
        malformed = copy.deepcopy(sealed)
        malformed["payload"]["snapshot"]["held"] = ["links/unknown"]
        recipient.call("verify", {"digest": digest(malformed["payload"]),
                                  "payload": malformed["payload"]}, code=400)
        passed.extend(["handoff/replay", "handoff/tamper-rejected", "handoff/no-write"])
    return passed, packet_path


# ---------------------------------------------------------------------------
# 失败最小化与单例重放
# ---------------------------------------------------------------------------

def _referenced_events(spec):
    if spec is None:
        return set()
    found = set()
    if spec.get("id"):
        found.add(spec["id"])
    if spec.get("left"):
        found.update((spec["left"], spec["right"]))
    if spec.get("membership"):
        found.update(spec["membership"])
    return found


def build_replay(folio_data, spec):
    """构造可在干净实例单独重放的最小材料与请求规格。"""
    kept_events = _referenced_events(spec)
    candidate = copy.deepcopy(folio_data)
    facts = candidate["facts"]
    if kept_events:
        facts["events"] = [row for row in facts["events"] if row["id"] in kept_events]
        used_clocks = {row["clock"] for row in facts["events"]}
        facts["clocks"] = [row for row in facts["clocks"] if row["id"] in used_clocks]
        event_ids = {row["id"] for row in facts["events"]}
        facts["links"] = [row for row in facts["links"]
                          if {row["left"], row["right"]} <= event_ids]
        facts["calibrations"] = [row for row in facts["calibrations"]
                                 if {row["left"], row["right"]} <= used_clocks | {"ref"}]
        candidate["id"] = f"{folio_data['id']}-replay"
    if spec and spec.get("kind") == "pair":
        route = {"kind": "pair", "path": "pair",
                 "query": {"left": spec["left"], "right": spec["right"]}}
    elif spec and spec.get("kind") == "window":
        route = {"kind": "window", "path": "window",
                 "query": {"start": spec["start"], "end": spec["end"]}}
    elif spec and spec.get("kind") == "conflict":
        route = {"kind": "conflict", "path": "timeline", "query": {}}
    else:
        route = {"kind": "timeline", "path": "timeline", "query": {}}
    return {"folio": candidate, "route": route}


def write_failure_artifact(workdir, failure):
    workdir.mkdir(parents=True, exist_ok=True)
    safe_id = failure.check_id.replace("/", "-")
    case_path = workdir / f"failure-{safe_id}.json"
    payload = {"schema": "relayrift-semcheck-failure/1",
               "check_id": failure.check_id, "assertion": failure.assertion,
               "expected": failure.expected, "actual": failure.actual,
               "detail": failure.detail, "replay": failure.replay}
    case_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    return case_path


def replay_case(path):
    """在全新临时库上登记最小材料，按保存的请求规格复算并回显断言。"""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    replay = payload.get("replay")
    if replay is None:
        raise CheckFailure(payload["check_id"],
                           "该失败用例不含可重放材料，需按细节手工复算",
                           None, None, payload["detail"])
    with TemporaryDirectory(prefix="relayrift-replay-") as folder:
        with server(Path(folder) / "replay.sqlite3") as client:
            folio_data = replay["folio"]
            register(client, folio_data)
            identity, route = folio_data["id"], replay["route"]
            api = client.call(f"folios/{identity}/{route['path']}", **route["query"])
            kind = route["kind"]
            if kind == "pair":
                actual = (api["min"], api["max"], api["status"])
            elif kind == "window":
                actual = {item["id"]: item["membership"] for item in api["events"]}
            elif kind == "conflict":
                actual = {"status": api["status"], "total": api.get("total")}
            else:
                target = payload["detail"].get("event")
                if target:
                    row = next(item for item in api["events"] if item["id"] == target)
                    actual = (row["min"], row["max"])
                else:
                    actual = api["status"]
            return payload["check_id"], payload["expected"], actual, kind


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def run_phase(phase, workdir):
    audit_independence()
    if phase == "small":
        with server(workdir / "small.sqlite3") as client:
            return run_small(client), None
    if phase == "long":
        with server(workdir / "long.sqlite3") as client:
            return run_long(client), None
    if phase == "handoff":
        return run_handoff(workdir)
    raise ValueError(phase)


def main(argv=None):
    parser = argparse.ArgumentParser(description="时岔语义核验（独立判定器 + 真实接口）")
    parser.add_argument("phase", choices=["small", "long", "handoff", "all", "replay"])
    parser.add_argument("--artifacts", type=Path, default=Path(".relayrift/semcheck"),
                        help="交接件与失败用例的落盘目录")
    parser.add_argument("--case", type=Path, help="replay 阶段使用的失败用例 JSON")
    args = parser.parse_args(argv)

    if args.phase == "replay":
        if not args.case:
            parser.error("replay 需要 --case 指向失败用例文件")
        check_id, expected, actual, kind = replay_case(args.case)
        canonical = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True)
        matches = canonical(expected) == canonical(actual)
        print(f"重放 {check_id}（{kind} 视图）")
        print(f"  期望：{json.dumps(expected, ensure_ascii=False)}")
        print(f"  实际：{json.dumps(actual, ensure_ascii=False)}")
        print("  结论：复现失败" if not matches else "  结论：当前实现已满足该断言")
        return 0 if matches else 1

    phases = ["small", "long", "handoff"] if args.phase == "all" else [args.phase]
    args.artifacts.mkdir(parents=True, exist_ok=True)
    totals = []
    for phase in phases:
        try:
            with TemporaryDirectory(prefix=f"relayrift-semcheck-{phase}-") as folder:
                passed, packet = run_phase(phase, Path(folder))
                if packet is not None:
                    saved = args.artifacts / packet.name
                    saved.write_bytes(packet.read_bytes())
                    print(f"交接件已保存：{saved}")
                totals.extend(passed)
                for name in passed:
                    print(f"{name} 通过")
        except CheckFailure as failure:
            artifact = write_failure_artifact(args.artifacts, failure)
            print(failure.render(), file=sys.stderr)
            print(f"最小材料/可重放用例：{artifact}", file=sys.stderr)
            print(f"单独重放命令：python3 -m relayrift.semcheck replay --case {artifact}",
                  file=sys.stderr)
            return 1
    summary = args.artifacts / "last-run.json"
    summary.write_text(json.dumps({"passed": totals, "count": len(totals)},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"全部通过：{len(totals)} 项；运行摘要：{summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
