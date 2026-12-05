import json

from ..encoding import packed
from ..errors import Missing, Rejected
from ..review.supplement import kind_of, reference
from .snapshot import checked_snapshot, fingerprint


def content_digest(packet):
    """The snapshot's canonical content fingerprint, independent of packet framing."""
    return fingerprint(checked_snapshot(packet["payload"]["snapshot"]))


def remember(db, packet):
    snapshot = packet["payload"]["snapshot"]
    db.execute("INSERT OR IGNORE INTO packets VALUES (?, ?, ?, ?)",
               (packet["digest"], snapshot["folio"], snapshot["revision"], packed(packet)))


def retrieve(database, identity):
    with database.connection() as db:
        row = db.execute("SELECT packet FROM packets WHERE id=?", (identity,)).fetchone()
    if row is None:
        raise Missing("未找到指定交接件")
    return json.loads(row["packet"])


def list_for(db, folio):
    rows = []
    for row in db.execute("SELECT id, revision, packet FROM packets WHERE folio=? ORDER BY revision DESC, id",
                          (folio,)):
        packet = json.loads(row["packet"])
        payload = packet.get("payload", {})
        parent = payload.get("parent")
        rows.append({"id": row["id"], "revision": row["revision"], "kind": kind_of(packet),
                     "digest": payload.get("snapshot_digest"),
                     "parent": parent.get("digest") if isinstance(parent, dict) else None,
                     "change_count": len(payload.get("added", [])) if kind_of(packet) != "relayrift-handoff/1" else None})
    return rows


def _snapshot_of(packet):
    payload = packet.get("payload", {})
    return payload.get("snapshot", {})


class Archive:
    """An instance's verified store, addressed by packet digest.

    Reads see the stored packets; admission compares the *snapshot* content of
    same-folio/same-revision packets, so two instances that independently
    numbered the same revision differently are detectable.
    """

    def __init__(self, database):
        self.database = database

    def _rows(self, db, folio, revision):
        return db.execute("SELECT id, packet FROM packets WHERE folio=? AND revision=?",
                          (folio, revision)).fetchall()

    def lookup(self, identity):
        with self.database.connection() as db:
            row = db.execute("SELECT packet FROM packets WHERE id=?", (identity,)).fetchone()
            return json.loads(row["packet"]) if row is not None else None

    def same_revision(self, folio, revision):
        with self.database.connection() as db:
            return [{"digest": row["id"], "format": kind_of(json.loads(row["packet"])),
                     "content": content_digest(json.loads(row["packet"]))}
                    for row in self._rows(db, folio, revision)]

    def admit(self, packet, verified):
        """Store a verified packet atomically, refusing an occupied revision."""
        with self.database.writer() as db:
            content = content_digest(packet)
            stored = [row for row in self._rows(db, verified["folio"], verified["revision"])
                      if content_digest(json.loads(row["packet"])) == content]
            foreign = [row for row in self._rows(db, verified["folio"], verified["revision"])
                       if content_digest(json.loads(row["packet"])) != content]
            if foreign and not stored:
                raise Rejected("本实例已有同卷同修订号却内容不同的交接件：" +
                               "、".join(row["id"][:12] for row in foreign), "revision_occupied")
            remember(db, packet)
        return {"digest": verified["digest"], "kind": verified["kind"],
                "folio": verified["folio"], "revision": verified["revision"],
                "parent": verified.get("parent"), "chain": verified["chain"],
                "changes": verified.get("changes")}


def lineage_of(archive, digest):
    """Walk a stored packet's declared ancestors back to the base handoff.

    Returns the ordered trail that is present plus the first missing digest, so
    值班台 can show a gap instead of guessing.
    """
    seen, trail = set(), []
    while digest:
        if digest in seen or len(trail) > 32:
            return {"trail": list(reversed(trail)), "missing": digest, "complete": False}
        seen.add(digest)
        packet = archive.lookup(digest)
        if packet is None:
            return {"trail": list(reversed(trail)), "missing": digest, "complete": False}
        trail.append(reference(packet))
        payload = packet.get("payload", {})
        parent = payload.get("parent")
        digest = parent.get("digest") if isinstance(parent, dict) else None
    return {"trail": list(reversed(trail)), "missing": None, "complete": True}
