"""Assertions for the two-instance handover rehearsal.

Imported by the driver after the live cutover, and runnable on its own with
``python3 -m relayrift.rehearsal.checks --root DIR``.  Every check reads a
persisted artifact (transfer record, report, fault log, main-only copies) and
re-derives the expected outcome, so running it twice must agree and it does
not depend on the rehearsal's in-memory state.
"""
import json
from pathlib import Path

from ..encoding import digest
from ..records import transfer


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def steps(root):
    report = json.loads((Path(root) / "report.json").read_text(encoding="utf-8"))
    return {row["step"]: row for row in report["steps"]}


def verify_fault_log(root):
    """Every injection names its route and the stage where it fired."""
    path = Path(root) / "fault.log"
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    expected = {"wal-tear": "before-write", "lose-request": "before-write", "lose-response": "after-commit"}
    for fault, stage in expected.items():
        check(any(row["fault"] == fault and row["stage"] == stage for row in lines),
              f"故障 {fault} 未记录在 {stage}")
    tears = [row for row in lines if row["fault"] == "wal-tear" and row["stage"] == "before-write"]
    check(len(tears) == 2, f"预期两次 WAL 断层，实际 {len(tears)}")
    for row in lines:
        if row["fault"] == "wal-tear":
            check(row["main_only_copy"].endswith(".sqlite3"), "WAL 断层没有留下主库副本")


def verify_wal(root):
    """The main-only copy stops short of the revision the API already serves."""
    report = steps(root)
    row = report["WAL 已提交、主库未同步"]
    check(row["head_via_api"] == 2, "WAL 断层后 API 未读到已提交修订")
    check(row["main_only_rows"] == [{"head": 1}], "主库单独打开竟读到了仅存于 WAL 的修订")
    check(row["wal_aware_rows"] == [{"head": 2}], "WAL 感知读取未看到已提交修订")
    check(row["main_only_sha256"] == row["live_main_sha256"], "主库副本与当前主库字节不一致")


def verify_transfer_file(root):
    record = json.loads((Path(root) / "transfer.json").read_text(encoding="utf-8"))
    payload = transfer.check(record)
    sealed = payload["handoff"]["payload"]["snapshot"]
    check(payload["sealed_revision"] == sealed["revision"] == 1, "封存修订不符")
    check(payload["handoff"]["payload"]["memo"] == "旧实例封存结论", "封存说明不符")
    check(payload["head_at_close"] == payload["revisions"][-1]["revision"] == 4, "关闭水位不符")
    check(len(payload["revisions"]) == 4, "交接记录未携带完整修订链")
    check(payload["sealed_digest"] == payload["handoff"]["digest"], "封存摘要与交接件不一致")
    check(digest(payload) == record["transfer_digest"], "交接记录摘要不可复算")


def verify_evaluate(root):
    report = steps(root)
    evaluated = report["接班前核对可查卷号、修订、事实与封存摘要"]
    check(evaluated["verdict"] in {"confirm", "replay"}, "接班前核对给出了意外判定")
    readable = evaluated["readable"]
    check(readable["sealed_revision"] == 1 and readable["head_at_close"] == 4, "核对丢失卷号或修订")
    check(readable["sealed_snapshot_digest"] == report["旧端先封存结论"]["sealed_digest"]
          or readable["sealed_snapshot_digest"] == report["关闭切换边界"]["boundary"]["snapshot_digest"],
          "核对丢失封存摘要")
    check(readable["conflicts"] == [], "核对把一致事实判成冲突")


def verify_confirmation(root):
    report = steps(root)
    adopt = report["接班记录验收"]
    check(adopt["verdict"] == "replay", "空接班库应从第一修订重放")
    check(adopt["revision"] == 4, "接班后修订不等于关闭水位")
    readable = report["新入口可查的卷号、修订与事实"]
    check(readable["folio"] == "night-arc", "新入口卷号不符")
    chain = {row["revision"]: row["snapshot_digest"] for row in readable["revision_chain"]}
    sealed = {row["revision"]: row["snapshot_digest"] for row in report["关闭切换边界"]["revision_chain"]}
    check(chain == sealed, "新入口修订摘要与旧端记录不一致")
    check(readable["boundary"]["role"] == "active", "新入口边界未标记为 active")


def verify_replay_and_conflict(root):
    report = steps(root)
    late = report["旧 expected 的迟到追加"]["response"]
    check(late["state"] == "replayed", "旧 expected 的迟到追加没有被重放")
    check(late["revision"] == 5, f"迟到追加落到了意外修订 {late['revision']}")
    stopped = report["同一证据 ID 已是不同内容"]
    check(stopped["status"] == 400 and stopped["body"].get("conflict") is True,
          "同号异内容没有以冲突停止")
    detail = stopped["body"]["detail"]
    check(detail["id"] == "cutover-check" and detail["existing"]["low"] == 0 and detail["incoming"]["low"] == 2,
          "冲突详情未同时显示两侧内容")
    duplicate = report["重复验收同一记录"]
    check(duplicate["duplicate"] is True and duplicate["revision"] == 5, "重复验收没有停在当前水位")


def verify_no_rollback(root):
    report = steps(root)
    fenced = report["旧入口写入被拒"]
    check(fenced["status"] == 423, f"旧入口仍接受写入：{fenced['status']}")
    check(fenced["body"].get("boundary") == "sealed", "旧入口拒绝原因未标明边界")
    rolled = report["误回切到较旧状态"]
    check(rolled["status"] in {410, 409}, f"回切没有被拒绝：{rolled['status']}")
    check("拒绝回切" in rolled["body"].get("error", "") or rolled["body"].get("rollback") == "refused",
          "回切拒绝缺少原因")


def validate(root):
    verify_fault_log(root)
    verify_wal(root)
    verify_transfer_file(root)
    verify_evaluate(root)
    verify_confirmation(root)
    verify_replay_and_conflict(root)
    verify_no_rollback(root)
    return True


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="独立复验交接演习产物")
    parser.add_argument("--root", type=Path, default=Path(".relayrift-drill"))
    args = parser.parse_args()
    validate(args.root.resolve())
    print("交接演习复验通过")
