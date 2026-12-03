import json

from ..encoding import packed
from ..errors import Missing


def remember(db, packet):
    snapshot = packet["payload"]["snapshot"]
    db.execute("INSERT OR IGNORE INTO handoffs VALUES (?, ?, ?, ?)",
               (packet["digest"], snapshot["folio"], snapshot["revision"], packed(packet)))


def retrieve(db, identity):
    row = db.execute("SELECT packet FROM handoffs WHERE id=?", (identity,)).fetchone()
    if row is None:
        raise Missing("未找到指定交接件")
    return json.loads(row["packet"])


def list_for(db, folio):
    return [dict(row) for row in db.execute(
        "SELECT id, revision FROM handoffs WHERE folio=? ORDER BY revision DESC, id", (folio,))]
