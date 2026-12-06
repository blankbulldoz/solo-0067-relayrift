"""Persistent switch boundary shared by both local instances.

A boundary row is written once per database.  The outgoing entry writes it as
``sealed`` in the same transaction that freezes the head revision; all later
writes on that entry raise :class:`Fenced`.  The incoming entry writes the
same record as ``active`` when it adopts the transfer, and raises the row's
frontier as it accepts replayed writes.  A frontier only ever moves forward.
"""
import json
from datetime import datetime, timezone

from ..encoding import packed
from ..errors import Fenced, Missing

ROLES = ("sealed", "active")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def get(db):
    row = db.execute("SELECT * FROM boundary WHERE id=1").fetchone()
    return dict(row) if row is not None else None


def require_open(db):
    row = get(db)
    if row is not None and row["role"] == "sealed":
        raise Fenced("该入口已封存交接边界，只读，不再接受写入")


def save(db, record, role, frontier, closed_at=None):
    if role not in ROLES:
        raise ValueError("unknown boundary role")
    payload = record["payload"]
    sealed = payload["handoff"]["payload"]["snapshot"]
    db.execute("INSERT OR REPLACE INTO boundary VALUES (1, :era, :role, :folio, :sealed_revision, :digest, "
               ":title, :memo, :pairs, :sealed_at, :frontier, :adopted_at, :transfer)", {
        "era": payload["era"], "role": role, "folio": payload["folio"],
        "sealed_revision": payload["sealed_revision"], "digest": payload["sealed_digest"],
        "title": sealed["title"], "memo": payload["handoff"]["payload"]["memo"],
        "pairs": packed(payload["handoff"]["payload"]["pairs"]),
        "sealed_at": now(), "frontier": frontier,
        "adopted_at": now() if role == "active" else None,
        "transfer": packed(record),
    })
    return get(db)


def advance(db, frontier):
    db.execute("UPDATE boundary SET frontier=MAX(frontier, ?) WHERE id=1", (frontier,))


def describe(row):
    if row is None:
        return None
    record = json.loads(row["transfer"])
    payload = record["payload"]
    return {
        "era": row["era"],
        "role": row["role"],
        "folio": row["folio"],
        "sealed_revision": row["sealed_revision"],
        "sealed_digest": row["digest"],
        "title": row["title"],
        "memo": row["memo"],
        "pairs": json.loads(row["pairs"]),
        "sealed_at": row["sealed_at"],
        "frontier": row["frontier"],
        "adopted_at": row["adopted_at"],
        "transfer_digest": record["transfer_digest"],
        "snapshot_digest": payload["snapshot_digest"],
        "head_at_close": payload["head_at_close"],
    }


def transfer_of(db):
    row = get(db)
    if row is None:
        raise Missing("该入口还没有交接边界")
    return json.loads(row["transfer"])


def log(db, action, detail, special=None):
    db.execute("INSERT INTO handover_log (at, era, action, detail, special) VALUES (?, ?, ?, ?, ?)",
               (now(), detail.get("era"), action, packed(detail),
                packed(special) if special is not None else None))


def log_entries(db, limit=200):
    rows = db.execute("SELECT seq, at, era, action, detail, special FROM handover_log "
                      "ORDER BY seq DESC LIMIT ?", (limit,))
    return [{"seq": row["seq"], "at": row["at"], "era": row["era"], "action": row["action"],
             "detail": json.loads(row["detail"]),
             "special": json.loads(row["special"]) if row["special"] else None} for row in reversed(list(rows))]
