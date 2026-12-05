"""Sealed supplements: small handoff packets that extend a verified ancestor.

A supplement carries a complete revision snapshot, so a recipient holding the
verified ancestor can replay the whole chain offline.  It never restates the
ancestor's memo or claims: the parent is named by content digest, and every
inherited identifier must keep exactly its recorded content.
"""
from ..chronology.analysis import Chronology
from ..encoding import digest, packed
from ..errors import InputError, Rejected
from ..records.snapshot import checked_snapshot, fingerprint
from ..values import checksum, fields, integer, text, token
from .claims import claim_pairs
from .handoff import FORMAT as HANDOFF_FORMAT

FORMAT = "relayrift-supplement/1"
FORMATS = {HANDOFF_FORMAT, FORMAT}
MAX_DEPTH = 32


def kind_of(packet):
    payload = packet.get("payload") if isinstance(packet, dict) else None
    return payload.get("format") if isinstance(payload, dict) else None


def reference(packet):
    payload = packet.get("payload") if isinstance(packet, dict) else None
    if not isinstance(payload, dict) or not isinstance(payload.get("snapshot"), dict):
        raise Rejected("祖件缺少快照，无法按内容身份引用", "archive_corrupt")
    snapshot = payload["snapshot"]
    if not isinstance(packet.get("digest"), str):
        raise Rejected("祖件缺少内容摘要", "archive_corrupt")
    return {"format": kind_of(packet), "folio": token(snapshot["folio"]),
            "revision": integer(snapshot["revision"], 1), "digest": checksum(packet["digest"]),
            "content": fingerprint(checked_snapshot(snapshot))}


def _indexed(facts):
    return {f"{kind}/{row['id']}": (kind, row) for kind, rows in facts.items() for row in rows}


def _check_parent_reference(raw):
    reference = fields(raw, ("format", "folio", "revision", "digest", "content"))
    if reference["format"] not in FORMATS:
        raise Rejected("祖件格式不受支持", "unsupported_format")
    return {"format": reference["format"], "folio": token(reference["folio"]),
            "revision": integer(reference["revision"], 1), "digest": checksum(reference["digest"]),
            "content": checksum(reference["content"])}


def lineage(parent_snapshot, snapshot):
    """Return the delta between two canonical snapshots or reject the link.

    A child may add evidence and change participation, but every inherited
    identifier must keep exactly the recorded content.

    Differences are classified before they are reported: shared identifiers
    with different content are an identity conflict, while facts missing only
    on the child side are a lineage mismatch.  The two may coincide, but the
    reason names the more specific failure.
    """
    if snapshot["folio"] != parent_snapshot["folio"]:
        raise Rejected("补交件与祖件属于不同复盘卷", "ancestor_identity")
    if snapshot["revision"] <= parent_snapshot["revision"]:
        raise Rejected("补交修订必须晚于祖件修订", "lineage_mismatch")
    before, after = _indexed(parent_snapshot["facts"]), _indexed(snapshot["facts"])
    rewrites = sorted(key for key in before if key in after and before[key][1] != after[key][1])
    removed = sorted(key for key in before if key not in after)
    if rewrites:
        detail = "补交件试图改写祖件同标识记录：" + "、".join(rewrites)
        if removed:
            detail += "（并缺少 " + "、".join(removed) + "）"
        raise Rejected(detail, "identity_conflict")
    if removed:
        raise Rejected("补交件缺少祖件事实：" + "、".join(removed), "lineage_mismatch")
    added = sorted(set(after) - set(before))
    return {"added": added,
            "held": sorted(set(snapshot["held"]) - set(parent_snapshot["held"])),
            "restored": sorted(set(parent_snapshot["held"]) - set(snapshot["held"]))}


def claim_rows(chronology, pairs, absent=()):
    rows = []
    for pair in pairs:
        left, right = pair
        if (left, right) in absent:
            rows.append({"left": left, "right": right, "status": "absent", "min": None, "max": None})
            continue
        result = chronology.pair(left, right, missing=True)
        rows.append({"left": left, "right": right, "status": result["status"],
                     "min": result.get("min"), "max": result.get("max")})
    return rows


def changes(parent_packet, parent_snapshot, snapshot, pairs):
    delta = lineage(parent_snapshot, snapshot)
    pairs = [tuple(pair) for pair in pairs]
    old_pairs = {tuple(pair) for pair in parent_packet["payload"]["pairs"]}
    before = claim_rows(Chronology(parent_snapshot), pairs,
                         absent={pair for pair in pairs if pair not in old_pairs})
    after = claim_rows(Chronology(snapshot), pairs)
    return {**delta, "claims": [
        {"left": row["left"], "right": row["right"],
         "before": {"status": old["status"], "min": old["min"], "max": old["max"]},
         "after": {"status": row["status"], "min": row["min"], "max": row["max"]}}
        for old, row in zip(before, after)
    ]}


def _payload(parent_packet, parent_snapshot, snapshot, memo, pairs):
    chronology = Chronology(snapshot)
    if chronology.cycle:
        raise Rejected("证据冲突的修订无法封存", "replay_mismatch")
    ordered = claim_pairs(pairs)
    delta = lineage(parent_snapshot, snapshot)
    return {"format": FORMAT, "parent": reference(parent_packet),
            "snapshot": snapshot, "snapshot_digest": fingerprint(snapshot),
            "memo": text(memo, 600), "pairs": ordered, "report": chronology.report(),
            "claims": claim_rows(chronology, ordered), "changes": changes(parent_packet, parent_snapshot, snapshot, ordered),
            "added": delta["added"]}


def seal(parent_packet, snapshot, memo, pairs):
    if parent_packet.get("digest") != digest(parent_packet.get("payload", {})):
        raise Rejected("祖件归档内容已损坏", "archive_corrupt")
    parent_snapshot = checked_snapshot(parent_packet["payload"]["snapshot"])
    payload = _payload(parent_packet, parent_snapshot, snapshot, memo, pairs)
    return {"digest": digest(payload), "payload": payload}


def _replay_body(payload):
    try:
        snapshot = checked_snapshot(payload["snapshot"])
    except InputError as exc:
        raise Rejected("补交快照不符合规范：" + str(exc), "snapshot_invalid") from exc
    if payload["snapshot_digest"] != fingerprint(snapshot):
        raise Rejected("补交件内容摘要与快照不一致", "snapshot_invalid")
    chronology = Chronology(snapshot)
    if chronology.cycle:
        raise Rejected("补交件快照重新计算出现矛盾", "replay_mismatch")
    ordered = claim_pairs(payload["pairs"])
    if packed(payload["report"]) != packed(chronology.report()):
        raise Rejected("补交件报告与重新计算结果不一致", "replay_mismatch")
    if packed(payload["claims"]) != packed(claim_rows(chronology, ordered)):
        raise Rejected("补交件结论与重新计算结果不一致", "replay_mismatch")
    return snapshot, ordered


def verify(packet, archive, base_verify=None, depth=0):
    """Verify one supplement and every ancestor its chain names."""
    if depth > MAX_DEPTH:
        raise Rejected("补交链超过可追溯深度", "lineage_mismatch")
    fields(packet, ("digest", "payload"))
    payload = fields(packet["payload"], ("format", "parent", "snapshot", "snapshot_digest",
                                         "memo", "pairs", "report", "claims", "changes", "added"))
    if payload["format"] != FORMAT:
        raise Rejected("补交件格式不受支持", "unsupported_format")
    checksum(packet["digest"])
    try:
        matches = packet["digest"] == digest(payload)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise Rejected("补交件无法规范编码", "digest_mismatch") from exc
    if not matches:
        raise Rejected("补交件摘要不一致", "digest_mismatch")
    snapshot, ordered = _replay_body(payload)
    parent_ref = _check_parent_reference(payload["parent"])
    parent = archive.lookup(parent_ref["digest"]) if archive is not None else None
    if parent is None:
        clash = archive.same_revision(parent_ref["folio"], parent_ref["revision"]) if archive is not None else []
        if clash:
            same = [row for row in clash if row["content"] == parent_ref["content"]]
            detail = "（其中 " + "、".join(row["digest"][:12] for row in same) + " 内容相同但封装摘要不同）" if same else ""
            raise Rejected("办理收件时同号祖件身份不一致：声明 " + parent_ref["digest"][:12] +
                           "（" + parent_ref["format"] + "），归档中该卷修订 " +
                           str(parent_ref["revision"]) + " 为 " +
                           "、".join(row["digest"][:12] + "（" + str(row["format"]) + "）" for row in clash) + detail,
                           "ancestor_identity")
        raise Rejected("缺少祖件 " + parent_ref["digest"][:12] + "，请补齐中间补交件", "missing_ancestor")
    stored = reference(parent)
    if parent_ref["format"] != stored["format"] or parent_ref["folio"] != stored["folio"] \
            or parent_ref["revision"] != stored["revision"] or parent_ref["content"] != stored["content"]:
        raise Rejected("所声明的祖件身份与归档内容不一致", "ancestor_identity")
    if kind_of(parent) == HANDOFF_FORMAT:
        try:
            base_verify(parent)
        except InputError as exc:
            raise Rejected("归档整包无法复算：" + str(exc), "archive_corrupt") from exc
    elif kind_of(parent) == FORMAT:
        verify(parent, archive, base_verify, depth + 1)
    else:
        raise Rejected("所声明的祖件格式不受支持", "unsupported_format")
    try:
        rebuilt = seal(parent, snapshot, payload["memo"], payload["pairs"])
    except Rejected as exc:
        if exc.reason in {"identity_conflict", "lineage_mismatch", "ancestor_identity"}:
            raise
        raise Rejected(str(exc), "replay_mismatch") from exc
    except InputError as exc:
        raise Rejected(str(exc), "replay_mismatch") from exc
    if packed(rebuilt) != packed(packet):
        raise Rejected("补交件与按祖件重新计算的内容不一致", "replay_mismatch")
    expected = changes(parent, parent_snapshot_of(parent), rebuilt["payload"]["snapshot"], rebuilt["payload"]["pairs"])
    if packed(rebuilt["payload"]["changes"]) != packed(expected):
        raise Rejected("补交件变化摘要与重新计算结果不一致", "replay_mismatch")
    chain = _chain(parent, archive, base_verify, depth + 1)
    chain.append({"kind": "supplement", "digest": rebuilt["digest"],
                  "folio": snapshot["folio"], "revision": snapshot["revision"]})
    return {"kind": "supplement", "digest": rebuilt["digest"], "folio": snapshot["folio"],
            "revision": snapshot["revision"], "parent": stored, "chain": chain,
            "claims": rebuilt["payload"]["claims"], "changes": rebuilt["payload"]["changes"]}


def parent_snapshot_of(packet):
    return checked_snapshot(packet["payload"]["snapshot"])


def _chain(packet, archive, base_verify, depth):
    if kind_of(packet) == HANDOFF_FORMAT:
        try:
            result = base_verify(packet)
        except InputError as exc:
            raise Rejected("归档整包无法复算：" + str(exc), "archive_corrupt") from exc
        return [{"kind": "handoff", "digest": result["digest"],
                 "folio": result["folio"], "revision": result["revision"]}]
    verified = verify(packet, archive, base_verify, depth)
    return verified["chain"]


def result(verified):
    """Serialize a verified supplement (or base) for the console."""
    return {"kind": verified["kind"], "digest": verified["digest"],
            "folio": verified["folio"], "revision": verified["revision"],
            "chain": verified["chain"], "parent": verified.get("parent"),
            "claims": verified["claims"], "changes": verified.get("changes")}


def describe(packet, archive):
    """Read-only chain view: link, declared parent and local presence.

    Does not verify; the duty console uses it to show which supplements this
    instance is holding and where the chain is broken.
    """
    current = packet
    chain = []
    while current is not None and len(chain) <= MAX_DEPTH:
        payload = current.get("payload", {})
        snapshot = payload.get("snapshot")
        if not isinstance(snapshot, dict):
            break
        parent = payload.get("parent")
        entry = {"kind": kind_of(current), "digest": current.get("digest"),
                 "folio": snapshot.get("folio"), "revision": snapshot.get("revision")}
        if isinstance(parent, dict):
            entry["parent"] = {"format": parent.get("format"), "folio": parent.get("folio"),
                               "revision": parent.get("revision"), "digest": parent.get("digest")}
            entry["parent_present"] = bool(archive.lookup(parent.get("digest", "")))
        chain.append(entry)
        current = archive.lookup(parent["digest"]) if isinstance(parent, dict) and parent.get("digest") else None
    return {"complete": not isinstance(payload.get("parent"), dict) if chain else False,
            "packets": chain}


def verify_packet(packet, archive, base_verify):
    """Verify either a base handoff or a supplement with one uniform result."""
    if not isinstance(packet, dict):
        raise Rejected("交接件须为 JSON 对象", "unsupported_format")
    payload = packet.get("payload")
    if not isinstance(payload, dict) or payload.get("format") not in FORMATS:
        raise Rejected("交接件格式不受支持", "unsupported_format")
    if payload["format"] == FORMAT:
        return verify(packet, archive, base_verify)
    result = base_verify(packet)
    return {"kind": "handoff", "digest": result["digest"], "folio": result["folio"],
            "revision": result["revision"],
            "chain": [{"kind": "handoff", "digest": result["digest"],
                       "folio": result["folio"], "revision": result["revision"]}],
            "claims": result["claims"]}
