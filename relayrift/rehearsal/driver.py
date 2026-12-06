"""Two-instance handover rehearsal driver.

Starts the outgoing entry with fault injection, drives a real cutover in which
clients keep appending with the old ``expected``, then starts the incoming entry
from a separate persistent directory and proves the switch boundary.  Every
observed artifact is written under the run root so each result can be re-verified
independently.

Usage::

    python3 -m relayrift.rehearsal.driver --root /tmp/relayrift-drill

Layout::

    root/outgoing.sqlite3    old entry's persistent database (sealed at the end)
    root/incoming.sqlite3    new entry's independent persistent database
    root/faults.json         per-route fault rules
    root/fault.log           JSON-lines of every injected fault
    root/main-only/          main-file-only copies taken at fault time
    root/transfer.json       transfer record (卷号/修订/事实/封存摘要)
    root/report.json         step-by-step evidence of the drill
    root/commands.txt        copy-paste start, seal, adopt and re-verify commands
"""
import argparse
import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from ..encoding import digest

OLD_PORT = int(os.environ.get("RELAYRIFT_SWITCH_PORT", "8976"))
NEW_PORT = int(os.environ.get("RELAYRIFT_SWITCH_PORT", "8976")) + 1


def free_port(preferred):
    """Use the documented port when free, otherwise pick an ephemeral one."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", preferred))
            return preferred
    except OSError:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            return probe.getsockname()[1]


def sha(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


class Entry:
    """One live server process with an independent persistent directory."""

    def __init__(self, name, port, root, env=None):
        self.name, self.port = name, port
        self.data = root / f"{name}.sqlite3"
        self.process = subprocess.Popen(
            [sys.executable, "-m", "relayrift", "--port", str(port), "--data", str(self.data)],
            env={**os.environ, **(env or {})}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def __enter__(self):
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"{self.name} 未能启动：{self.process.stderr.read()}")
            if self.call("ready")[0] == 200:
                return self
            time.sleep(0.05)
        raise RuntimeError(f"{self.name} 启动超时")

    def __exit__(self, *_):
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    def call(self, route, body=None, timeout=10):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/{route}",
            data=None if body is None else json.dumps(body, ensure_ascii=False).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.code, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            return None, {"transport": type(exc).__name__, "error": str(exc)}

    def must(self, route, body=None, code=200):
        status, data = self.call(route, body)
        if status != code:
            raise RuntimeError(f"{self.name} {route} 预期 HTTP {code}，实际 {status}：{data}")
        return data

    def lossy(self, route, body, code):
        """Submit a write that may lose its response; report the client outcome."""
        status, data = self.call(route, body, timeout=3)
        if status == code:
            return {"transport": "ok", "status": status, "revision": data.get("revision")}
        return {"transport": "lost", "status": status, "detail": data}


def step(name, evidence):
    print(f"[{name}]", flush=True)
    print(json.dumps(evidence, ensure_ascii=False, sort_keys=True, indent=1), flush=True)
    return {"step": name, **evidence}


def plain_db(path, query):
    with sqlite3.connect(Path(path)) as db:
        db.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in db.execute(query)]
        except sqlite3.DatabaseError as exc:
            return [{"error": str(exc)}]


def fault_lines(root):
    path = root / "fault.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def config(root):
    return {
        "log": str(root / "fault.log"),
        "main_only_dir": str(root / "main-only"),
        "events": [
            {"route": "folios/night-arc/append", "faults": ["wal-tear"], "times": 1},
            {"route": "folios/night-arc/append", "faults": ["lose-request"], "times": 1},
            {"route": "folios/night-arc/append", "faults": ["lose-response"], "times": 1},
            {"route": "folios/night-arc/append", "faults": ["wal-tear"], "times": 1},
        ],
    }


def link(identity, low, high, source):
    return {"links": [{"id": identity, "left": "queue", "right": "degrade", "low": low, "high": high,
                       "source": source}]}


def run(root):
    old_port, new_port = free_port(OLD_PORT), free_port(NEW_PORT)
    (root / "main-only").mkdir(parents=True, exist_ok=True)
    for stale in ("fault.log", "report.json", "transfer.json", "seal.json", "commands.txt"):
        (root / stale).unlink(missing_ok=True)
    for name in ("outgoing", "incoming"):
        database = root / f"{name}.sqlite3"
        database.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            database.with_name(database.name + suffix).unlink(missing_ok=True)
    for leftover in (root / "main-only").iterdir():
        leftover.unlink()
    (root / "faults.json").write_text(json.dumps(config(root), ensure_ascii=False, indent=1), encoding="utf-8")
    evidence = []
    env = {"RELAYRIFT_FAULTS": str(root / "faults.json")}
    new_fact = link("cutover-check", 0, 1, "切换前现场追加")

    with Entry("outgoing", old_port, root, env) as old:
        old.must("demos/night-arc", {})
        evidence.append(step("旧端载入样本", {"head": old.must("folios/night-arc")["revision"]}))

        sealed_first = old.must("folios/night-arc/handoffs", {
            "revision": 1, "memo": "旧实例封存结论", "pairs": [["queue", "degrade"]]})
        evidence.append(step("旧端先封存结论", {
            "sealed_digest": sealed_first["digest"], "sealed_revision": 1}))

        first = old.lossy("folios/night-arc/append", {"expected": 1, "facts": new_fact}, 200)
        injection = fault_lines(root)[0]
        copy = injection["main_only_copy"]
        evidence.append(step("WAL 已提交、主库未同步", {
            "client": first, "injection": injection,
            "head_via_api": old.must("folios/night-arc")["revision"],
            "main_only_rows": plain_db(copy, "SELECT head FROM folios"),
            "wal_aware_rows": plain_db(old.data, "SELECT head FROM folios"),
            "main_only_sha256": sha(copy), "live_main_sha256": sha(old.data),
        }))

        lost = old.lossy("folios/night-arc/append", {"expected": 2,
                                                     "facts": link("never-committed", 9, 10, "请求在路上丢失")}, 200)
        evidence.append(step("请求未到达写入", {
            "client": lost, "head": old.must("folios/night-arc")["revision"],
            "injection": [row for row in fault_lines(root) if row.get("fault") == "lose-request"][-1]}))

        lost = old.lossy("folios/night-arc/append", {"expected": 2,
                                                     "facts": link("late-arrival", 4, 5, "响应丢失但已落盘")}, 200)
        evidence.append(step("已提交但响应丢失", {
            "client": lost, "head_after": old.must("folios/night-arc")["revision"],
            "injection": [row for row in fault_lines(root) if row.get("fault") == "lose-response"][-1]}))

        lost = old.lossy("folios/night-arc/append", {"expected": 3,
                                                     "facts": link("seal-edge", 6, 7, "封存后仍在途的写入")}, 200)
        evidence.append(step("封存后仍在途的写入", {
            "client": lost, "head": old.must("folios/night-arc")["revision"],
            "injection": [row for row in fault_lines(root) if row.get("fault") == "wal-tear"][-1]}))

        sealed = old.must("switch/seal", {"era": "交接演习", "digest": sealed_first["digest"]})
        record = sealed["transfer"]
        (root / "transfer.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        (root / "seal.json").write_text(json.dumps({"era": "交接演习", "digest": sealed_first["digest"]},
                                                   ensure_ascii=False), encoding="utf-8")
        evidence.append(step("关闭切换边界", {
            "boundary": sealed["boundary"],
            "transfer_digest": record["transfer_digest"],
            "revision_chain": [{"revision": row["revision"], "snapshot_digest": digest(row["snapshot"])}
                               for row in record["payload"]["revisions"]],
        }))

        late = old.call("folios/night-arc/append", {"expected": 2, "facts": new_fact})
        evidence.append(step("旧入口写入被拒", {"status": late[0], "body": late[1]}))
        evidence.append(step("旧入口日志", {"entries": old.must("switch/log")["entries"]}))

    with Entry("incoming", new_port, root) as new:
        evaluated = new.must("switch/evaluate", record)
        evidence.append(step("接班前核对可查卷号、修订、事实与封存摘要", {
            "verdict": evaluated["verdict"],
            "sealed_digest_recorded": record["payload"]["sealed_digest"],
            "readable": evaluated["decision"]["detail"]}))

        adopted = new.must("switch/adopt", record)
        evidence.append(step("接班记录验收", {
            "state": adopted["state"], "revision": adopted["revision"], "verdict": adopted["verdict"],
            "decision": adopted["decision"]["detail"]}))

        readable = new.must("folios/night-arc")
        evidence.append(step("新入口可查的卷号、修订与事实", {
            "folio": readable["folio"], "revision": readable["revision"],
            "revision_chain": [{"revision": row["revision"], "snapshot_digest": digest(row["snapshot"])}
                               for row in new.must("switch/transfer")["transfer"]["payload"]["revisions"]],
            "held": readable["held"],
            "boundary": new.must("switch/boundary")["boundary"],
        }))

        replayed = new.must("folios/night-arc/append", {"expected": 2,
                                                        "facts": link("after-cutover", 8, 9, "切换后才到的新增")})
        evidence.append(step("旧 expected 的迟到追加", {"response": replayed}))

        stopped = new.call("folios/night-arc/append", {"expected": 2,
                                                       "facts": link("cutover-check", 2, 3, "同号异内容")})
        evidence.append(step("同一证据 ID 已是不同内容", {"status": stopped[0], "body": stopped[1]}))

        again = new.must("switch/adopt", transfer_check(root))
        evidence.append(step("重复验收同一记录", {
            "state": again["state"], "duplicate": again["duplicate"],
            "revision": again["revision"], "frontier": new.must("switch/boundary")["boundary"]["frontier"]}))

        stale = older_record(root)
        rolled = new.call("switch/adopt", stale)
        evidence.append(step("误回切到较旧状态", {
            "record_head_at_close": stale["payload"]["head_at_close"],
            "status": rolled[0], "body": rolled[1]}))
        evidence.append(step("新入口日志", {"entries": new.must("switch/log")["entries"]}))

    (root / "report.json").write_text(json.dumps({"steps": evidence}, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    with open(root / "commands.txt", "w", encoding="utf-8") as stream:
        stream.write(commands(root, old_port, new_port))
    print(f"报告已写入 {root / 'report.json'}")
    print(f"复验命令已写入 {root / 'commands.txt'}")


def commands(root, old_port, new_port):
    return (
        "# 启动（两个独立持久目录，不同端口）\n"
        f"RELAYRIFT_FAULTS={root / 'faults.json'} python3 -m relayrift --port {old_port} "
        f"--data {root / 'outgoing.sqlite3'} --verbose\n"
        f"python3 -m relayrift --port {new_port} --data {root / 'incoming.sqlite3'} --verbose\n"
        "\n# 交接与切换\n"
        f"curl -s -X POST -H 'Content-Type: application/json' "
        f"http://127.0.0.1:{old_port}/api/switch/seal -d \"$(cat {root / 'seal.json'})\"\n"
        f"curl -s -X POST -H 'Content-Type: application/json' "
        f"http://127.0.0.1:{new_port}/api/switch/evaluate -d \"$(cat {root / 'transfer.json'})\"\n"
        f"curl -s -X POST -H 'Content-Type: application/json' "
        f"http://127.0.0.1:{new_port}/api/switch/adopt -d \"$(cat {root / 'transfer.json'})\"\n"
        "\n# 旧入口边界\n"
        f"curl -s -o /dev/null -w '%{{http_code}}\\n' -X POST -H 'Content-Type: application/json' "
        f"http://127.0.0.1:{old_port}/api/folios/night-arc/append -d "
        f"\"{{\\\"expected\\\":2,\\\"facts\\\":{{\\\"links\\\":[{{\\\"id\\\":\\\"post-seal\\\",\\\"left\\\":\\\"queue\\\","
        f"\\\"right\\\":\\\"degrade\\\",\\\"low\\\":0,\\\"high\\\":1,\\\"source\\\":\\\"封存后写入\\\"}}]}}}}\"\n"
        "\n# 主库单独打开与 WAL 感知读取\n"
        "python3 - <<'PY'\n"
        "import glob, sqlite3, json\n"
        f"copy = sorted(glob.glob({str(root / 'main-only')!r} + '/*.sqlite3'))[0]\n"
        "print('main-only', sqlite3.connect(copy).execute('select head from folios').fetchall())\n"
        f"print('wal-aware', sqlite3.connect({str(root / 'outgoing.sqlite3')!r}).execute('select head from folios').fetchall())\n"
        "PY\n"
        "\n# 独立复验（可重复运行）\n"
        f"python3 -m relayrift.rehearsal.checks --root {root}\n"
        f"python3 -m relayrift.rehearsal.driver --root {root}   # 从头重演，结果相同\n"
    )


def transfer_check(root):
    """Read the persisted record so the rollback attempt replays the real file."""
    return json.loads((root / "transfer.json").read_text(encoding="utf-8"))


def older_record(root):
    """Build a transfer record that stops at the sealed revision."""
    from ..records.snapshot import fingerprint
    source = transfer_check(root)
    payload = dict(source["payload"])
    payload["head_at_close"] = payload["sealed_revision"]
    payload["revisions"] = payload["revisions"][:payload["sealed_revision"]]
    payload["snapshot_digest"] = fingerprint(payload["revisions"][-1]["snapshot"])
    return {"transfer_digest": digest(payload), "payload": payload}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="relayrift.rehearsal", description="时岔双实例交接演习")
    parser.add_argument("--root", type=Path, default=Path(".relayrift-drill"))
    args = parser.parse_args(argv)
    root = args.root.resolve()
    run(root)
    from . import checks
    checks.validate(root)
    print("交接演习复验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
