"""回流链路争议（split-chime）值班通告复核重放。

全程使用临时 SQLite 数据库与真实 HTTP 服务入口，不写默认卷库、不改事故原始材料。
重放产物：
  - 机器可读复核记录 review-record.json
  - 值班通告复核底稿 notice-review.md
两个 folio：
  split-chime        现场方链路（正常修订 + 证据搁置）
  split-chime-relay  仅供编审的转发方版本（搁置两本站校时，带明示前提）
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# -I 隔离模式下显式指定受信仓库路径，避免从脚本目录或 CWD 加载旁路模块
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from relayrift.catalog import intake
from relayrift.records.schema import Database
from relayrift.web.server import listen

OUT = Path(__file__).resolve().parent
SITE_ID = "split-chime"
RELAY_ID = "split-chime-relay"
PAIR = ("send", "receive")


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
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        request = Request(target, data=data, headers={"Content-Type": "application/json"})
        try:
            response = urlopen(request, timeout=8)
        except HTTPError as exc:
            response = exc
        with response:
            check(response.code == code, f"{route} 预期 HTTP {code}，实际 {response.code}")
            return json.loads(response.read().decode())

    def snapshot(self, folio, revision=None):
        return self.call(f"folios/{folio}", code=200, **({"revision": revision} if revision else {}))

    def pair(self, folio, revision=None):
        q = {"left": PAIR[0], "right": PAIR[1]}
        if revision is not None:
            q["revision"] = revision
        return self.call(f"folios/{folio}/pair", **q)

    def timeline(self, folio, revision=None):
        q = {}
        if revision is not None:
            q["revision"] = revision
        return self.call(f"folios/{folio}/timeline", **q)


@contextmanager
def instance(storage):
    with listen(Database(storage), 0) as server, ThreadPoolExecutor() as threads:
        job = threads.submit(server.serve_forever, 0.02)
        try:
            yield Operator(server)
        finally:
            server.shutdown()
            job.result()


def relay_folio_payload():
    """转发方版本：同一事实卷，但搁置两条本站校时，只保留链路见证参与推断。"""
    base = intake(SITE_ID)
    return {"id": RELAY_ID, "title": "回流链路争议（转发方单证据版本，编审专用）", "facts": base["facts"]}


def run():
    record = {"started_at": datetime.now(timezone.utc).isoformat(), "steps": [], "assertions": []}

    def log(step, payload):
        record["steps"].append({"step": step, "result": payload})

    def assert_fact(name, condition, detail):
        record["assertions"].append({"name": name, "passed": bool(condition), "detail": detail})
        check(condition, f"断言失败：{name}（{detail}）")

    with TemporaryDirectory(prefix="relayrift-notice-") as tmp:
        tmp = Path(tmp)
        with instance(tmp / "origin.sqlite3") as op:
            # 1. 载入内置 split-chime，形成原修订（修订 1）
            rev1 = op.call(f"demos/{SITE_ID}", {})
            assert_fact("rev1 为原始修订", rev1["revision"] == 1 and rev1["held"] == [],
                        f"revision={rev1['revision']}, held={rev1['held']}")
            log("01 载入内置 split-chime 原修订", {
                "revision": rev1["revision"], "held": rev1["held"],
                "calibrations": rev1["facts"]["calibrations"], "links": rev1["facts"]["links"],
                "events": rev1["facts"]["events"]})

            # 2. 原修订的矛盾环与封存拒绝
            tl1 = op.timeline(SITE_ID, 1)
            seal_rejected = op.call(
                f"folios/{SITE_ID}/handoffs",
                {"revision": 1, "memo": "原修订矛盾，不得封存", "pairs": [list(PAIR)]}, code=400)
            assert_fact("原修订存在负权环", tl1["status"] == "conflict" and tl1["total"] < 0,
                        f"status={tl1['status']}, total={tl1.get('total')}")
            assert_fact("矛盾修订拒绝封存", seal_rejected.get("error") == "证据冲突的修订无法封存",
                        json.dumps(seal_rejected, ensure_ascii=False))
            log("02 原修订冲突环与封存拒绝", {"timeline": tl1, "seal_attempt": seal_rejected})

            # 3. 现场方更正：搁置转发方链路见证（修订 2）
            hold_body = {"expected": 1, "kind": "links", "id": "relay-claim", "hold": True}
            rev2 = op.call(f"folios/{SITE_ID}/hold", hold_body)
            assert_fact("搁置生成修订 2", rev2["revision"] == 2 and rev2["held"] == ["links/relay-claim"],
                        f"revision={rev2['revision']}, held={rev2['held']}")
            tl2 = op.timeline(SITE_ID, 2)
            pair2 = op.pair(SITE_ID, 2)
            assert_fact("修订 2 恢复可复核", tl2["status"] == "ready", json.dumps(tl2, ensure_ascii=False))
            assert_fact("现场方时差界 [2,6] 且可证在先",
                        (pair2["min"], pair2["max"], pair2["status"]) == (2, 6, "before"),
                        json.dumps(pair2, ensure_ascii=False))
            log("03 现场方签署：搁置 links/relay-claim", {"revision": 2, "timeline": tl2, "pair": pair2})

            # 4. 并发/过期保护：错误 expected 必须 409
            stale = op.call(f"folios/{SITE_ID}/hold", hold_body, code=409)
            assert_fact("过期 expected 返回 409", "当前修订为 2" in stale["error"], json.dumps(stale, ensure_ascii=False))
            # 4b. 重复空操作保持原修订号
            noop = op.call(f"folios/{SITE_ID}/hold",
                           {"expected": 2, "kind": "links", "id": "relay-claim", "hold": True})
            assert_fact("重复搁置为空操作且不升修订", noop["revision"] == 2,
                        f"revision={noop['revision']}")
            log("04 写入保护（409 与空操作）", {"stale_409": stale, "noop_revision": noop["revision"]})

            # 5. 恢复搁置（修订 3）：矛盾必须原样回来
            rev3 = op.call(f"folios/{SITE_ID}/hold",
                           {"expected": 2, "kind": "links", "id": "relay-claim", "hold": False})
            tl3 = op.timeline(SITE_ID, 3)
            assert_fact("恢复后修订 3 重新冲突", rev3["revision"] == 3 and tl3["status"] == "conflict",
                        f"revision={rev3['revision']}, status={tl3['status']}")
            log("05 恢复搁置后矛盾重现", {"revision": 3, "timeline": tl3})

            # 6. 再搁置（修订 4），作为现场方封存基线
            rev4 = op.call(f"folios/{SITE_ID}/hold",
                           {"expected": 3, "kind": "links", "id": "relay-claim", "hold": True})
            pair4 = op.pair(SITE_ID, 4)
            assert_fact("再搁置后时差界仍为 [2,6]", (pair4["min"], pair4["max"]) == (2, 6),
                        json.dumps(pair4, ensure_ascii=False))
            log("06 再搁置形成现场方可封存修订", {"revision": 4, "pair": pair4})

            # 7. 修订对照 1 -> 4
            cmp_14 = op.call(f"folios/{SITE_ID}/compare", old=1, new=4, left=PAIR[0], right=PAIR[1])
            assert_fact("对照显示 conflict -> before 且定位搁置项",
                        cmp_14["before"]["status"] == "conflict"
                        and cmp_14["after"]["status"] == "before"
                        and cmp_14["held"] == ["links/relay-claim"],
                        json.dumps(cmp_14, ensure_ascii=False))
            log("07 修订对照（1 对 4）", cmp_14)

            # 8. 现场方交接件封存 + 独立实例复算
            site_packet = op.call(f"folios/{SITE_ID}/handoffs", {
                "revision": 4,
                "memo": "现场方值班通告底稿：仅签署本站校时可证范围；links/relay-claim 已搁置，时差界 [2,6] ms，可证接收晚于发送。",
                "pairs": [list(PAIR)]})
            log("08 现场方交接件封存", {"digest": site_packet["digest"],
                                    "claims": site_packet["payload"]["claims"]})

            # 9. 编审专用转发方版本：独立 folio，搁置两条校时
            relay_seed = op.call("folios", relay_folio_payload())
            rev_r1 = op.call(f"folios/{RELAY_ID}/hold",
                             {"expected": 1, "kind": "calibrations", "id": "near-anchor", "hold": True})
            rev_r2 = op.call(f"folios/{RELAY_ID}/hold",
                             {"expected": 2, "kind": "calibrations", "id": "far-anchor", "hold": True})
            assert_fact("转发方版本仅搁置两条校时",
                        rev_r2["held"] == ["calibrations/far-anchor", "calibrations/near-anchor"],
                        f"held={rev_r2['held']}")
            pair_r = op.pair(RELAY_ID, 3)
            tl_r = op.timeline(RELAY_ID, 3)
            assert_fact("转发方单证据时差界 [12,15] 且可证在先",
                        (pair_r["min"], pair_r["max"], pair_r["status"]) == (12, 15, "before"),
                        json.dumps(pair_r, ensure_ascii=False))
            assert_fact("转发方版本无绝对时间锚（事件范围无界）",
                        all(row["min"] is None and row["max"] is None for row in tl_r["events"]),
                        json.dumps(tl_r, ensure_ascii=False))
            relay_packet = op.call(f"folios/{RELAY_ID}/handoffs", {
                "revision": 3,
                "memo": "编审专用前提版：仅采信转发方自报链路见证 links/relay-claim，两本站校时均搁置；无绝对时间锚，时差界 [12,15] ms 不得作为现场方通告结论。",
                "pairs": [list(PAIR)]})
            log("09 编审专用转发方版本", {"folio": RELAY_ID, "revision": 3, "held": rev_r2["held"],
                                     "pair": pair_r, "timeline": tl_r,
                                     "handoff_digest": relay_packet["digest"]})

        # 10. 独立实例（独立临时库）离线复算两份交接件，且不写入事故事实
        with instance(Path(tmp) / "recipient.sqlite3") as rp:
            v_site = rp.call("verify", site_packet)
            v_relay = rp.call("verify", relay_packet)
            folios_after = rp.call("folios")
            assert_fact("现场方交接件独立复算一致", v_site["digest"] == site_packet["digest"],
                        json.dumps(v_site, ensure_ascii=False))
            assert_fact("转发方交接件独立复算一致", v_relay["digest"] == relay_packet["digest"],
                        json.dumps(v_relay, ensure_ascii=False))
            assert_fact("验收端不写入事故事实", folios_after == [], json.dumps(folios_after, ensure_ascii=False))
            # 篡改必须被摘要/重算拦截
            tampered = json.loads(json.dumps(relay_packet))
            tampered["payload"]["memo"] = tampered["payload"]["memo"] + "（篡改）"
            bad = rp.call("verify", tampered, code=400)
            assert_fact("篡改交接件被拒绝", "摘要不一致" in bad["error"], json.dumps(bad, ensure_ascii=False))
            log("10 独立实例离线复算与防篡改",
                {"site_verify": v_site, "relay_verify": v_relay,
                 "recipient_folios": folios_after, "tampered_rejected": bad})

        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        record["database_dir"] = str(tmp)
        record["site_handoff_digest"] = site_packet["digest"]
        record["relay_handoff_digest"] = relay_packet["digest"]

    (OUT / "review-record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"复核记录：{OUT / 'review-record.json'}")
    print(f"断言通过 {sum(1 for a in record['assertions'] if a['passed'])}/{len(record['assertions'])}")
    return record


if __name__ == "__main__":
    run()
