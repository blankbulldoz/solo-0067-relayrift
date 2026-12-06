"""Optional fault injection for the two-instance rehearsal.

Faults are armed per API route by a JSON config named in ``RELAYRIFT_FAULTS``.
Without that variable the process behaves exactly like a normal instance.  Each
injected fault is appended to the JSON-lines ``log`` file with its stage, route
and file digests, so the location can be re-verified after the run without
trusting stdout.

Rules are consumed in list order; each rule fires at most ``times`` requests
(default 1).  Supported faults:

``lose-request``
    Abort after reading the request body and before executing the write.  The
    client sees a timeout and nothing is committed.

``wal-tear``
    Runs in two stages.  Before the write it checkpoints the prior era into the
    main file and copies that file to ``main_only_dir`` (``stage: before-write``).
    After the commit it records the live file and WAL digests
    (``stage: after-commit``).  The copy lacks the just-committed revision while
    the WAL still holds it, so opening the copy alone proves the revision was
    WAL-resident; an idle connection held by the process stops SQLite from
    checkpointing the WAL when other connections close.

``lose-response``
    After the route's write commits, abort the connection without writing the
    response.  The client sees a timeout although the write is durable.
"""
import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path


def sha256(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


class Faults:
    def __init__(self, config=None):
        config = config or {}
        self.log_path = Path(config["log"]) if config.get("log") else None
        self.main_only = Path(config["main_only_dir"]) if config.get("main_only_dir") else None
        self.rules = config.get("events", [])
        self._counter = 0

    @classmethod
    def from_env(cls):
        path = os.environ.get("RELAYRIFT_FAULTS")
        return cls(json.loads(Path(path).read_text(encoding="utf-8"))) if path else cls()

    def armed(self):
        return bool(self.rules)

    def take(self, marker):
        """Return the faults for this request and consume one rule slot."""
        for rule in self.rules:
            if rule.get("route") != marker:
                continue
            used, times = rule.get("used", 0), rule.get("times", 1)
            if used < times:
                rule["used"] = used + 1
                return list(rule.get("faults", []))
        return []

    def record(self, entry):
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")

    def prepare_tear(self, database, marker):
        """Before the write: flush the prior era into the main file and copy it.

        The copy therefore contains the schema and every revision committed
        before this request, but not the revision the request is about to
        write.  After the commit ``finish_tear`` records the WAL digest; the
        main file still lacks the new revision, which proves it was WAL-resident.
        """
        prior = sqlite3.connect(database.path)
        prior.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        prior.close()
        self._counter += 1
        self._pending = {"copy": self.main_only / f"main-only-{self._counter:03d}.sqlite3", "route": marker}
        self._pending["copy"].parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(database.path, self._pending["copy"])
        for suffix in ("-wal", "-shm"):
            side = self._pending["copy"].with_name(self._pending["copy"].name + suffix)
            if side.exists():
                side.unlink()
        self.record({"fault": "wal-tear", "route": marker, "stage": "before-write",
                     "main_only_copy": str(self._pending["copy"]),
                     "main_sha256": sha256(database.path),
                     "main_only_sha256": sha256(self._pending["copy"])})

    def finish_tear(self, database):
        pending = getattr(self, "_pending", None)
        if pending is None:
            return None
        wal = database.path.with_name(database.path.name + "-wal")
        entry = {
            "fault": "wal-tear",
            "route": pending["route"],
            "stage": "after-commit",
            "main_only_copy": str(pending["copy"]),
            "main_sha256": sha256(database.path),
            "main_bytes": database.path.stat().st_size,
            "wal_sha256": sha256(wal),
            "wal_bytes": wal.stat().st_size if wal.exists() else 0,
            "main_only_sha256": sha256(pending["copy"]),
            "main_only_head": main_only_head(pending["copy"]),
        }
        self._pending = None
        self.record(entry)
        return entry


def main_only_head(path):
    """Head readable from the main-file-only copy, without consulting any WAL."""
    with sqlite3.connect(path) as copy:
        try:
            row = copy.execute("SELECT head FROM folios ORDER BY id LIMIT 1").fetchone()
        except sqlite3.DatabaseError:
            return None
    return row[0] if row else None
