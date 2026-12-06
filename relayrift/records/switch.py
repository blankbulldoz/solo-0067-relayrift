"""The switch boundary: sealing the outgoing entry, adopting on the incoming one.

Decision vocabulary used throughout the rehearsal:

``confirm``
    Every revision carried by the transfer record is already present on the
    incoming entry with identical facts, the sealed revision recomputes to the
    recorded sealed digest, and the local head is exactly the record's
    ``head_at_close``.  Nothing needs to be written.
``replay``
    The incoming entry is missing the record's revisions (fresh directory) or
    is behind the record's ``head_at_close``; the missing revisions are copied
    forward without touching existing history.
``conflict``
    A revision present on both sides holds different content for the same evidence
    identity.  The takeover stops and shows both sides.
``stale``
    The record's frontier is behind the local head; adopting it would roll
    the live case backwards, so it is refused.
"""
import re

from ..encoding import packed
from ..errors import Conflict, Expired, InputError, Missing, Stale
from ..review.handoff import seal, verify
from ..values import fields, integer, text
from . import boundary, packets, revisions, transfer
from .snapshot import fingerprint, make


def close(db, data):
    """Freeze the frontier around a conclusion that may already be sealed.

    Two shapes are accepted:

    ``{era, revision, memo, pairs}``
        Seal a fresh handover packet now and close the boundary around it.

    ``{era, digest}``
        Close the boundary around a packet that was sealed earlier and is
        already registered in this database.  This models the outgoing entry
        that handed off its conclusion *before* the cutover: in-flight client
        writes may still have advanced the head since then.

    Either way the same transaction arms the ``sealed`` boundary row, so no
    client can append after its facts were left out of the record.
    """
    if "digest" in data:
        fields(data, ("era", "digest"))
        era, existing = text(data["era"], 64), data["digest"]
        if not isinstance(existing, str) or not re.fullmatch(r"[0-9a-f]{64}", existing):
            raise InputError("封存摘要须为 64 位十六进制")
    else:
        fields(data, ("era", "revision", "memo", "pairs"))
        era = text(data["era"], 64)
    with db.writer() as writer:
        boundary.require_open(writer)
        if boundary.get(writer) is not None:
            raise Conflict("该入口已经建立交接边界，不能重复改封")
        rows = writer.execute("SELECT id, head FROM folios ORDER BY id").fetchall()
        if not rows:
            raise Missing("该入口还没有复盘卷")
        if len(rows) > 1:
            raise InputError("交接前须只保留一卷")
        identity, head = rows[0]["id"], rows[0]["head"]
        if "digest" in data:
            handoff = packets.retrieve(writer, existing)
            verify(handoff)
            sealed = handoff["payload"]["snapshot"]
            if sealed["folio"] != identity:
                raise Conflict("封存材料属于另一卷")
            if revisions.find(writer, identity, sealed["revision"]) != sealed:
                raise Conflict("封存材料与当前卷的历史修订不一致")
        else:
            sealed = revisions.find(writer, identity, integer(data["revision"], 1))
            handoff = seal(sealed, data["memo"], data["pairs"])
            packets.remember(writer, handoff)
        record = transfer.make(era, identity, handoff,
                               [{"revision": number, "snapshot": revisions.find(writer, identity, number)}
                                for number in range(1, head + 1)])
        boundary.save(writer, record, "sealed", head)
        boundary.log(writer, "seal", {"era": era, "folio": identity, "sealed_revision": sealed["revision"],
                                      "head_at_close": head, "sealed_digest": handoff["digest"],
                                      "transfer_digest": record["transfer_digest"]})
    with db.connection() as reader:
        return {"state": "sealed", "transfer": record, "boundary": boundary.describe(boundary.get(reader))}


def transfer_record(db):
    with db.connection() as reader:
        record = boundary.transfer_of(reader)
        return {"boundary": boundary.describe(boundary.get(reader)), "transfer": record}


def local_view(reader, folio):
    """The folio's revision chain as it is readable through this entry right now."""
    try:
        head = revisions.head(reader, folio)
    except Missing:
        return None, []
    return head, [revisions.find(reader, folio, number) for number in range(1, head + 1)]


def assess(payload, head, snapshots):
    """Classify a record against a locally readable revision chain."""
    rows = payload["revisions"]
    record = [row["snapshot"] for row in rows]
    clashes = []
    for index, local in enumerate(snapshots[:len(record)]):
        if fingerprint(local) == fingerprint(record[index]):
            continue
        for kind in ("clocks", "events", "calibrations", "links"):
            mine = {row["id"]: row for row in local["facts"].get(kind, [])}
            for row in record[index]["facts"].get(kind, []):
                if row["id"] in mine and mine[row["id"]] != row:
                    clashes.append({"revision": index + 1, "kind": kind, "id": row["id"],
                                    "existing": mine[row["id"]], "incoming": row})
    observed = (snapshots[payload["sealed_revision"] - 1]
                if len(snapshots) >= payload["sealed_revision"] else None)
    detail = {
        "folio": payload["folio"],
        "sealed_revision": payload["sealed_revision"],
        "sealed_digest_recorded": payload["sealed_digest"],
        "sealed_snapshot_digest": payload["snapshot_digest"],
        "sealed_digest_readable": fingerprint(observed) if observed is not None else None,
        "sealed_matches": fingerprint(observed) == payload["snapshot_digest"] if observed is not None else None,
        "head_at_close": payload["head_at_close"],
        "local_head": head,
        "revisions_recorded": [row["revision"] for row in rows],
        "revisions_readable": list(range(1, len(snapshots) + 1)),
        "conflicts": clashes,
    }
    if clashes:
        return {"verdict": "conflict", "detail": detail}
    if head is None:
        return {"verdict": "replay", "replay_from": 1, "detail": detail}
    if head > payload["head_at_close"]:
        return {"verdict": "stale", "detail": detail}
    if head < payload["head_at_close"]:
        return {"verdict": "replay", "replay_from": head + 1, "detail": detail}
    if fingerprint(snapshots[-1]) != fingerprint(record[-1]) or fingerprint(observed) != payload["snapshot_digest"]:
        return {"verdict": "conflict", "detail": detail}
    return {"verdict": "confirm", "detail": detail}


def evaluate(db, raw):
    """Dry-run a transfer record against the incoming entry, writing nothing."""
    record = transfer.load(raw)
    payload = transfer.check(record)
    result = verify(payload["handoff"])
    if result["folio"] != payload["folio"] or result["revision"] != payload["sealed_revision"]:
        raise Conflict("交接件与交接记录的卷或修订不一致")
    with db.connection() as reader:
        head, snapshots = local_view(reader, payload["folio"])
    return {"verdict": assess(payload, head, snapshots)["verdict"],
            "decision": assess(payload, head, snapshots), "transfer_digest": record["transfer_digest"]}


def adopt(db, raw):
    """Incoming entry: verify, classify, replay what is missing, arm the boundary."""
    record = transfer.load(raw)
    payload = transfer.check(record)
    result = verify(payload["handoff"])
    if result["folio"] != payload["folio"] or result["revision"] != payload["sealed_revision"]:
        raise Conflict("交接件与交接记录的卷或修订不一致")
    with db.writer() as writer:
        boundary.require_open(writer)
        current = boundary.get(writer)
        if current is not None:
            if current["role"] == "active" and current["transfer"] == packed(record):
                head, _ = local_view(writer, current["folio"])
                return {"state": "adopted", "duplicate": True, "folio": current["folio"],
                        "revision": head, "verdict": "confirm",
                        "transfer_digest": record["transfer_digest"]}
            head, snapshots = local_view(writer, payload["folio"])
            raise Expired("该入口已建立另一条边界，拒绝回切", assess(payload, head, snapshots)["detail"])
        head, snapshots = local_view(writer, payload["folio"])
        decision = assess(payload, head, snapshots)
        if decision["verdict"] == "conflict":
            raise Conflict("接班入口已有不同内容的事实", decision["detail"])
        if decision["verdict"] == "stale":
            raise Expired("交接记录落后于当前修订，拒绝回切", decision["detail"])
        if head is None:
            install(writer, payload)
        else:
            replay(writer, payload, head)
        packets.remember(writer, payload["handoff"])
        boundary.save(writer, record, "active", payload["head_at_close"])
        boundary.log(writer, "adopt", {"era": payload["era"], "folio": payload["folio"],
                                       "sealed_revision": payload["sealed_revision"],
                                       "head_before": head, "frontier": payload["head_at_close"],
                                       "verdict": decision["verdict"],
                                       "sealed_digest": payload["sealed_digest"],
                                       "transfer_digest": record["transfer_digest"]})
    with db.connection() as reader:
        head_after, _ = local_view(reader, payload["folio"])
    return {"state": "adopted", "duplicate": False, "folio": payload["folio"], "revision": head_after,
            "verdict": decision["verdict"], "decision": decision,
            "transfer_digest": record["transfer_digest"]}


def install(db, payload):
    """Copy the record's revisions verbatim onto an empty incoming entry."""
    for row in payload["revisions"]:
        snapshot = row["snapshot"]
        if snapshot["revision"] == 1:
            db.execute("INSERT INTO folios VALUES (?, ?, 1)", (payload["folio"], snapshot["title"]))
        revisions.save(db, snapshot)
    db.execute("UPDATE folios SET head=? WHERE id=?", (payload["head_at_close"], payload["folio"]))


def replay(db, payload, head):
    """Extend a partial local chain up to the record's frontier."""
    for row in payload["revisions"][head:]:
        revisions.save(db, row["snapshot"])
        head = row["revision"]
    db.execute("UPDATE folios SET head=? WHERE id=?", (head, payload["folio"]))
    return head


def late_write(db, identity, expected, snapshot_updater):
    """Apply a client write whose ``expected`` may predate the switch boundary.

    ``expected`` equal to the head keeps the strict baseline rule (exactly one
    winner, stale writers get 409).  An ``expected`` older than the head is
    replayed onto the current head only on an adopted entry, so a write that
    raced the switch is neither lost nor allowed to move history backwards.
    Different content for an existing identity still raises :class:`Conflict`.
    """
    with db.writer() as writer:
        boundary.require_open(writer)
        start = revisions.head(writer, identity)
        if expected == start:
            return revisions.revise(writer, identity, expected, snapshot_updater)
        active = boundary.get(writer)
        if active is None or active["role"] != "active" or expected > start:
            raise Stale(f"当前修订为 {start}，请重读后再次提交")
        head = revisions.head(writer, identity)
        current = revisions.find(writer, identity, head)
        merged, held = snapshot_updater(current)
        boundary.log(writer, "late-write", {"folio": identity, "expected": expected, "head": head,
                                            "identical": merged == current["facts"] and held == current["held"]})
        if merged == current["facts"] and held == current["held"]:
            return {"state": "confirmed", "folio": identity, "revision": head, "expected": expected}
        next_snapshot = make(identity, current["title"], head + 1, merged, held)
        revisions.save(writer, next_snapshot)
        writer.execute("UPDATE folios SET head=? WHERE id=?", (head + 1, identity))
        boundary.advance(writer, head + 1)
        return {"state": "replayed", "folio": identity, "revision": head + 1, "expected": expected}
