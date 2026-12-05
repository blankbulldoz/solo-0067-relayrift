#!/usr/bin/env python3
"""r005 值班台端到端走查：回跳采集段扩展的完整演示与兼容核验。

通过**正在运行的值班台 HTTP 入口**（与浏览器工作台同一套 /api 路由）完成：

1. 导入旧卷 night-arc，查询历史修订，并用独立接班实例复验基线封存的旧交接件；
2. 导入「回跳双 840」新卷，核对跨段链路对两条本地 840 事件的真实先后约束，
   搁置/恢复链路展示其作用，并封存新交接件到独立实例复算；
3. 导入「跳变与迟到归段」基线卷，追加跳变证据与乱序迟到事件，展示按序号归段、
   旧裸校时的歧义提示与处置，以及修订对照；
4. 导入「归段歧义」材料，展示材料不足/归属歧义时的可操作提示。

用法：
    python3 tools/segment_walkthrough.py \
        --base http://127.0.0.1:8976 --peer http://127.0.0.1:8977 \
        --out reports

需要先启动两个实例，例如：
    python3 -m relayrift --port 8976 --data /tmp/r005/duty.sqlite3
    python3 -m relayrift --port 8977 --data /tmp/r005/peer.sqlite3
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
FIXTURE = ROOT / "fixtures" / "legacy" / "handoff-night-arc-r1-baseline.json"

transcript = []


class Desk:
    def __init__(self, base, name):
        self.base = base.rstrip("/")
        self.name = name

    def call(self, route, body=None, method=None):
        url = f"{self.base}/api/{route}"
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
            method = method or "POST"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        started = time.time()
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                raw = response.read().decode("utf-8")
                status = response.status
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            status = exc.code
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        record = {"desk": self.name, "route": route, "method": method or ("GET" if body is None else "POST"),
                  "http": status, "ms": round((time.time() - started) * 1000)}
        if body is not None and route not in {"verify"}:
            record["request"] = body
        transcript.append(record)
        if status >= 400:
            raise RuntimeError(f"{self.name} {route} -> HTTP {status}: {raw[:500]}")
        return value, record


def q(params):
    from urllib.parse import urlencode
    return urlencode(params)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8976")
    parser.add_argument("--peer", default="http://127.0.0.1:8977")
    parser.add_argument("--out", default=str(ROOT / "reports"))
    args = parser.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    desk = Desk(args.base, "值班台")
    peer = Desk(args.peer, "接班实例")
    md = ["# r005 采集段扩展 · 值班台走查记录", "",
          f"- 值班台：`{args.base}`", f"- 独立接班实例：`{args.peer}`",
          f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    checks = []

    def check(label, condition, detail=""):
        checks.append((label, bool(condition), detail))
        print(f"[{'OK' if condition else 'FAIL'}] {label} {detail}")
        if not condition:
            raise RuntimeError(f"断言失败：{label} {detail}")

    def section(title):
        md.extend(["", f"## {title}", ""])

    # 0. 入口与目录 -------------------------------------------------------
    ready, _ = desk.call("ready")
    check("值班台 ready", ready == {"status": "ready"}, str(ready))
    demos, _ = desk.call("demos")
    demo_ids = [d["id"] for d in demos]
    check("演习目录含三个新样本", {"back-jump", "segment-arrival", "segment-ambiguous"} <= set(demo_ids),
          str(demo_ids))
    md.append("### 0. 入口")
    md.append(f"- `GET /api/ready` → `{ready['status']}`")
    md.append(f"- `GET /api/demos` → {', '.join(demo_ids)}")

    # 1. 旧卷 + 旧版封存交接件兼容 --------------------------------------
    section("1. 旧卷导入、历史查询与旧交接件独立复验")
    old_volume = json.loads((EXAMPLES / "night-arc.json").read_text(encoding="utf-8"))
    snap_old, _ = desk.call("folios", old_volume)
    check("旧卷 night-arc 导入为修订 1", snap_old["revision"] == 1)
    snap_r1, _ = desk.call("folios/night-arc?revision=1")
    legacy_packet = json.loads(FIXTURE.read_text(encoding="utf-8"))
    check("新代码导入旧卷的快照与基线封存快照一致", snap_r1 == legacy_packet["payload"]["snapshot"])
    timeline_old, _ = desk.call(f"folios/night-arc/timeline?revision=1")
    old_rows = {r["id"]: (r["min"], r["max"]) for r in timeline_old["events"]}
    check("旧卷历史时序不变 queue=(995,1014)", old_rows["queue"] == (995, 1014), str(old_rows["queue"]))
    verify_main, _ = desk.call("verify", legacy_packet)
    check("值班台复验基线旧交接件摘要一致",
          verify_main["digest"] == legacy_packet["digest"]
          == "2afcdd02272a279f8f368238c061f3229ac4244c7f04a415c0f24038ee4ed38d")
    check("旧交接件结论 queue→degrade = before [9,15]",
          (verify_main["claims"][0]["status"], verify_main["claims"][0]["min"],
           verify_main["claims"][0]["max"]) == ("before", 9, 15))
    verify_peer, _ = peer.call("verify", legacy_packet)
    check("独立接班实例复验旧交接件一致", verify_peer["digest"] == legacy_packet["digest"])
    peer_folios, _ = peer.call("folios")
    check("独立复验未写入事故事实", peer_folios == [])
    md.append("| 事项 | 结果 |")
    md.append("| --- | --- |")
    md.append("| 旧卷 `examples/night-arc.json` 导入 | 修订 1，快照与基线封存件逐键一致 |")
    md.append(f"| 历史时序 `queue` | `{old_rows['queue']}`（基线期望值 (995,1014)） |")
    md.append(f"| 旧交接件摘要 | `{legacy_packet['digest'][:16]}…`（format {legacy_packet['payload']['format']}） |")
    md.append("| 旧结论 `queue → degrade` | `before [9,15]`，值班台与独立实例复算一致 |")
    md.append("| 接班库 `GET /api/folios` | 空（复验不写入事实） |")

    # 2. 回跳双 840 记录 --------------------------------------------------
    section("2. 同一钟域两条本地 840、序号分居跳变两侧（back-jump）")
    bj = json.loads((EXAMPLES / "back-jump.json").read_text(encoding="utf-8"))
    bj_snap, _ = desk.call("folios", bj)
    check("back-jump 导入修订 1", bj_snap["revision"] == 1)
    seg_bj, _ = desk.call("folios/back-jump/segments")
    assign = {a["event"]: a for a in seg_bj["assignments"]}
    check("tap-old(seq12) 归 pre", assign["tap-old"]["phase"] == "pre")
    check("tap-new(seq20=J) 归 post", assign["tap-new"]["phase"] == "post")
    check("完整段材料无归段提示", seg_bj["notices"] == [])
    pair_bj, _ = desk.call("folios/back-jump/pair?" + q({"left": "tap-old", "right": "tap-new"}))
    check("跨段链路约束双840真实先后 = before [6000,9000]",
          (pair_bj["status"], pair_bj["min"], pair_bj["max"]) == ("before", 6000, 9000),
          json.dumps({k: pair_bj[k] for k in ("status", "min", "max")}, ensure_ascii=False))
    # 搁置链路 → 宽界未定；恢复 → 复原
    hold1, _ = desk.call("folios/back-jump/hold",
                         {"expected": 1, "kind": "links", "id": "cross-840-order", "hold": True})
    check("搁置跨段链路生成修订 2", hold1["revision"] == 2)
    pair_no_link, _ = desk.call("folios/back-jump/pair?" + q({"left": "tap-old", "right": "tap-new"}))
    check("搁置链路后仅段校时 → open [-10000,10000]",
          (pair_no_link["status"], pair_no_link["min"], pair_no_link["max"]) == ("open", -10000, 10000),
          json.dumps({k: pair_no_link[k] for k in ("status", "min", "max")}, ensure_ascii=False))
    hold2, _ = desk.call("folios/back-jump/hold",
                         {"expected": 2, "kind": "links", "id": "cross-840-order", "hold": False})
    check("恢复链路生成修订 3", hold2["revision"] == 3 and hold2["held"] == [])
    pair_bj3, _ = desk.call("folios/back-jump/pair?" + q(
        {"left": "tap-old", "right": "tap-new", "revision": 3}))
    check("恢复后裁决复原 before [6000,9000]",
          (pair_bj3["status"], pair_bj3["min"], pair_bj3["max"]) == ("before", 6000, 9000))
    # 封存新段交接件并在独立实例复算、稳定下载
    packet_bj, _ = desk.call("folios/back-jump/handoffs",
                             {"revision": 3, "memo": "r005 双840跨段链路交接",
                              "pairs": [["tap-old", "tap-new"]]})
    bj_digest = packet_bj["digest"]
    check("新段交接件封存成功", packet_bj["payload"]["format"] == "relayrift-handoff/1")
    verify_bj_peer, _ = peer.call("verify", packet_bj)
    check("独立实例复算新段交接件摘要一致", verify_bj_peer["digest"] == bj_digest)
    listed, _ = desk.call("folios/back-jump/handoffs")
    downloaded, _ = desk.call(f"handoffs/{bj_digest}")
    check("交接件稳定下载与封存产物一致", downloaded == packet_bj and any(h["id"] == bj_digest for h in listed))

    md.append("归段判定（`GET /api/folios/back-jump/segments`）：")
    md.append("")
    md.append("| 事件 | 采集序号 | 归段 | 依据 |")
    md.append("| --- | --- | --- | --- |")
    for a in seg_bj["assignments"]:
        md.append(f"| {a['label']} `{a['event']}` | {a['seq']} | {a['phase_text']} | {a['detail']} |")
    md.append("")
    md.append("双 840 事件对照 `tap-old → tap-new`（时差 = 右 − 左）：")
    md.append(f"- 参与全部约束：**{pair_bj['status']}，[{pair_bj['min']}, {pair_bj['max']}] ms**")
    md.append("- 上界证明（紧界 9000）：" + "；".join(
        f"`{e['from']}` → `{e['to']}` 上界 {e['upper']}（{e['fact']}）" for e in pair_bj["upper_proof"]))
    md.append("- 下界证明（反向紧界 -6000）：" + "；".join(
        f"`{e['from']}` → `{e['to']}` 上界 {e['upper']}（{e['fact']}）" for e in pair_bj["lower_proof"]))
    md.append("- 端点段定位：" + "；".join(
        f"{side}={pair_bj['segments'][side]['phase_text']}（{pair_bj['segments'][side]['node']}）"
        for side in ("left", "right")))
    md.append(f"- 搁置 `links/cross-840-order` 后：`{pair_no_link['status']} "
               f"[{pair_no_link['min']}, {pair_no_link['max']}]`；恢复后回到 `before [6000,9000]`。")
    md.append(f"- 已封存交接件 `{bj_digest[:16]}…`，独立实例 `{args.peer}` 复验通过。")

    # 3. 追加材料：跳变证据 + 乱序迟到事件 --------------------------------
    section("3. 追加材料：跳变证据与迟到事件乱序送达的归段判定")
    base_arrival = json.loads((EXAMPLES / "segment-arrival.json").read_text(encoding="utf-8"))
    desk.call("folios", base_arrival)
    seg_a1, _ = desk.call("folios/segment-arrival/segments?revision=1")
    check("修订1无跳变证据，整域单段", seg_a1["active"] is False)
    pair_a1, _ = desk.call("folios/segment-arrival/pair?" + q(
        {"left": "pick-07", "right": "scan-18", "revision": 1}))
    check("修订1旧对照 before [359,361]",
          (pair_a1["status"], pair_a1["min"], pair_a1["max"]) == ("before", 359, 361))
    append_facts = json.loads((EXAMPLES / "segment-arrival-append.json").read_text(encoding="utf-8"))
    app_resp, _ = desk.call("folios/segment-arrival/append", {"expected": 1, "facts": append_facts})
    check("追加生成修订 2", app_resp["revision"] == 2)
    seg_a2, _ = desk.call("folios/segment-arrival/segments?revision=2")
    aa = {a["event"]: a for a in seg_a2["assignments"]}
    check("乱序批次：late-post-44(seq44)→post", aa["late-post-44"]["phase"] == "post")
    check("迟到积压 backlog-pre-37(seq37)→pre", aa["backlog-pre-37"]["phase"] == "pre")
    check("late-post-41(seq41)→post", aa["late-post-41"]["phase"] == "post")
    notice_codes = {n["code"]: n for n in seg_a2["notices"]}
    check("旧裸校时 line-anchor 触发未标段提示", "calibration-segment-missing" in notice_codes)
    pair_a2, _ = desk.call("folios/segment-arrival/pair?" + q(
        {"left": "backlog-pre-37", "right": "late-post-41", "revision": 2}))
    check("跨段迟到事件对 before [1500,1896]",
          (pair_a2["status"], pair_a2["min"], pair_a2["max"]) == ("before", 1500, 1896),
          json.dumps({k: pair_a2[k] for k in ("status", "min", "max")}, ensure_ascii=False))
    seg_proof = "；".join(f"{e['from']}→{e['to']}({e['fact']})" for e in pair_a2["upper_proof"])
    check("上界路径经过 seg/line/pre→seg/line/post 跳变校时",
          any(e["from"] == "seg/line/pre" and e["to"] == "seg/line/post"
              and e["fact"] == "calibrations/line-jump-sync"
              for e in pair_a2["upper_proof"]), seg_proof)
    # 按提示搁置旧裸校时 → 修订3，提示清空
    hold_a, _ = desk.call("folios/segment-arrival/hold",
                          {"expected": 2, "kind": "calibrations", "id": "line-anchor", "hold": True})
    check("搁置旧校时生成修订 3", hold_a["revision"] == 3)
    seg_a3, _ = desk.call("folios/segment-arrival/segments?revision=3")
    check("处置后归段提示清空", seg_a3["notices"] == [])
    cmp_res, _ = desk.call("folios/segment-arrival/compare?" + q(
        {"old": 1, "new": 3, "left": "backlog-pre-37", "right": "late-post-41"}))
    check("修订对照：旧修订事件缺失 → 新修订 before",
          cmp_res["before"]["status"] == "missing" and cmp_res["after"]["status"] == "before")
    check("对照列出新增跳变事实", "jumps/line-resync" in cmp_res["added"], str(cmp_res["added"]))

    md.append("追加批次（数组送达顺序刻意与序号不一致）归段结果：")
    md.append("")
    md.append("| 事件 | 送达批次顺序 | 采集序号 | 归段 |")
    md.append("| --- | --- | --- | --- |")
    delivery_order = ["late-post-44", "backlog-pre-37", "late-post-41"]
    for eid in delivery_order:
        a = aa[eid]
        md.append(f"| `{eid}` {a['label']} | 第 {delivery_order.index(eid) + 1} 个 | {a['seq']} | {a['phase_text']} |")
    md.append("")
    md.append(f"- 修订 2 提示：{notice_codes['calibration-segment-missing']['message']}")
    md.append(f"- 现场提示：{notice_codes['calibration-segment-missing']['hint']}")
    md.append("- 按提示搁置 `calibrations/line-anchor` 后生成修订 3，`/segments` 提示为空；"
              "关键对仍为 `before [1500,1896]`。")
    md.append("- 关键对上界证明（时差来源定位到段）：")
    for e in pair_a2["upper_proof"]:
        md.append(f"  - `{e['from']}` → `{e['to']}`，上界 {e['upper']}，来源 `{e['fact']}`")
    md.append("- 关键对下界证明：")
    for e in pair_a2["lower_proof"]:
        md.append(f"  - `{e['from']}` → `{e['to']}`，上界 {e['upper']}，来源 `{e['fact']}`")
    md.append(f"- 修订对照 1→3：旧修订中 `backlog-pre-37`/`late-post-41` 为「缺少事件」，"
              f"新修订 `{cmp_res['after']['status']} [{cmp_res['after']['min']}, {cmp_res['after']['max']}]`；"
              f"新增证据：{', '.join(cmp_res['added'])}；搁置：{', '.join(cmp_res['held'])}。")

    # 4. 歧义材料与可操作提示 ---------------------------------------------
    section("4. 材料不足 / 归属歧义的现场提示（segment-ambiguous）")
    amb = json.loads((EXAMPLES / "segment-ambiguous.json").read_text(encoding="utf-8"))
    desk.call("folios", amb)
    seg_amb, _ = desk.call("folios/segment-ambiguous/segments")
    amb_codes = {n["code"]: n for n in seg_amb["notices"]}
    check("歧义卷给出缺序号与未标段两类提示",
          {"event-seq-missing", "calibration-segment-missing"} <= set(amb_codes))
    pair_amb, _ = desk.call("folios/segment-ambiguous/pair?" + q(
        {"left": "probe-a", "right": "probe-b"}))
    check("歧义对保持未定并附提示", pair_amb["status"] == "open"
          and pair_amb.get("attribution") == "unresolved" and len(pair_amb["notices"]) >= 2)
    md.append("| 提示码 | 面向现场同事的处置建议 |")
    md.append("| --- | --- |")
    for code, notice in amb_codes.items():
        md.append(f"| `{code}` | {notice['hint']} |")
    md.append("")
    md.append(f"- 对照 `probe-a`（seq 12，pre）→ `probe-b`（缺 seq，未判定）："
              f"`{pair_amb['status']}`，`attribution=unresolved`，不输出虚假先后。")

    # 收尾：全部检查通过 ---------------------------------------------------
    section("5. 结论")
    md.append("全部端到端断言通过：旧卷与基线封存交接件兼容；双 840 记录由跨段链路约束出"
             " `before [6000,9000]`；追加材料按采集序号完成乱序归段，时差证明可定位到 "
             "`seg/line/pre → seg/line/post`；歧义材料给出可操作提示；新封存交接件可在独立实例复算。")
    report_path = out_dir / "r005-segment-walkthrough.md"
    report_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    transcript_path = out_dir / "r005-transcript.json"
    transcript_path.write_text(json.dumps(transcript, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
    print(f"\n报告已写入 {report_path}")
    print(f"交互记录已写入 {transcript_path}（{len(transcript)} 次 API 调用）")
    print(f"全部 {len(checks)} 项断言通过")


if __name__ == "__main__":
    main()
