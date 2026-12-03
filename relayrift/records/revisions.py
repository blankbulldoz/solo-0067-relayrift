import json

from ..encoding import packed
from ..errors import Missing, Stale
from .snapshot import make


def head(db, identity):
    row = db.execute("SELECT head FROM folios WHERE id=?", (identity,)).fetchone()
    if row is None:
        raise Missing("未找到复盘卷")
    return row["head"]


def find(db, identity, revision=None):
    if revision is None:
        revision = head(db, identity)
    row = db.execute("SELECT snapshot FROM revisions WHERE folio=? AND number=?", (identity, revision)).fetchone()
    if row is None:
        raise Missing("未找到指定修订")
    return json.loads(row["snapshot"])


def save(db, snapshot):
    db.execute("INSERT INTO revisions VALUES (?, ?, ?)",
               (snapshot["folio"], snapshot["revision"], packed(snapshot)))


def revise(db, identity, expected, change):
    current = find(db, identity)
    if current["revision"] != expected:
        raise Stale(f"当前修订为 {current['revision']}，请重读后再次提交")
    facts, held = change(current)
    if facts == current["facts"] and held == current["held"]:
        return current
    next_snapshot = make(identity, current["title"], expected + 1, facts, held)
    save(db, next_snapshot)
    db.execute("UPDATE folios SET head=? WHERE id=?", (expected + 1, identity))
    return next_snapshot
