"""Content-addressed transfer record passed between the two local entries.

The record is what the outgoing entry hands to the incoming one.  It carries
the sealed handover packet, the full revision log of the closed era (so the new
entry can expose the same 卷号/修订/事实/封存摘要 through its own API), and the
frontier revision the outgoing entry closed at.  Every part is digest-bound:
the transfer digest covers the payload, the handover digest covers the sealed
conclusions, and each revision carries its own snapshot digest.
"""
from ..encoding import digest, packed, read_json
from ..errors import InputError
from ..intake import merge
from ..review.handoff import verify
from ..values import fields, integer, sequence, text, token
from .snapshot import checked_snapshot, fingerprint

FORMAT = "relayrift-transfer/1"
KEYS = ("format", "era", "folio", "sealed_revision", "sealed_digest", "snapshot_digest",
        "head_at_close", "revisions", "handoff")
MAX_REVISIONS = 64


def make(era, folio, handoff, revisions):
    payload = {
        "format": FORMAT,
        "era": text(era, 64),
        "folio": token(folio),
        "sealed_revision": handoff["payload"]["snapshot"]["revision"],
        "sealed_digest": handoff["digest"],
        "snapshot_digest": handoff["payload"]["snapshot_digest"],
        "head_at_close": integer(revisions[-1]["revision"], 1),
        "revisions": revisions,
        "handoff": handoff,
    }
    return {"transfer_digest": digest(payload), "payload": payload}


def check(record):
    fields(record, ("transfer_digest", "payload"))
    payload = fields(record["payload"], KEYS)
    if payload["format"] != FORMAT:
        raise InputError("交接记录格式不受支持")
    try:
        matches = record["transfer_digest"] == digest(payload)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InputError("交接记录无法规范编码") from exc
    if not matches:
        raise InputError("交接记录摘要不一致")
    if payload["sealed_digest"] != payload["handoff"]["digest"]:
        raise InputError("交接记录引用的封存摘要不一致")
    rows = sequence(payload["revisions"], MAX_REVISIONS)
    if not rows:
        raise InputError("交接记录缺少修订")
    snapshots = []
    for number, row in enumerate(rows, 1):
        fields(row, ("revision", "snapshot"))
        if row["revision"] != number:
            raise InputError("交接记录的修订号不连续")
        snapshot = checked_snapshot(row["snapshot"])
        if snapshot["folio"] != payload["folio"]:
            raise InputError("交接记录的修订属于另一卷")
        if snapshots:
            previous = snapshots[-1]
            if merge(previous["facts"], snapshot["facts"]) != snapshot["facts"]:
                raise InputError("交接记录的修订不是从上一修订追加而来")
            if not set(previous["held"]) <= set(snapshot["held"]):
                raise InputError("交接记录的搁置范围在修订间回退")
        snapshots.append(snapshot)
    head = snapshots[-1]
    sealed_at = integer(payload["sealed_revision"], 1, len(snapshots))
    if head["revision"] != payload["head_at_close"]:
        raise InputError("交接记录的关闭水位与末修订不一致")
    sealed = snapshots[sealed_at - 1]
    if payload["snapshot_digest"] != fingerprint(sealed):
        raise InputError("交接记录快照摘要与封存修订不一致")
    if payload["head_at_close"] != payload["sealed_revision"] and fingerprint(head) == fingerprint(sealed):
        raise InputError("关闭水位宣称有追加事实但事实未变化")
    return payload


def load(raw):
    if isinstance(raw, dict):
        return raw
    try:
        return read_json(raw.encode("utf-8") if isinstance(raw, str) else raw)
    except InputError:
        raise
    except Exception as exc:
        raise InputError("交接记录不是有效 JSON") from exc


def rebuild(record):
    payload = check(record)
    verify(payload["handoff"])
    rebuilt = make(payload["era"], payload["folio"], payload["handoff"], payload["revisions"])
    if rebuilt["transfer_digest"] != record["transfer_digest"]:
        raise InputError("交接记录与重新封存的材料不一致")
    return rebuilt


def revision_facts(record):
    return [{"revision": row["revision"], "snapshot_digest": fingerprint(row["snapshot"]),
             "facts_digest": digest(packed(row["snapshot"]["facts"]))} for row in record["payload"]["revisions"]]
