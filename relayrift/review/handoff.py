from ..chronology.analysis import Chronology
from ..encoding import digest, packed
from ..errors import InputError
from ..records.snapshot import checked_snapshot, fingerprint
from ..values import fields, text
from .claims import claim_pairs, results

FORMAT = "relayrift-handoff/1"


def seal(snapshot, memo, pairs):
    chronology = Chronology(snapshot)
    if chronology.cycle:
        raise InputError("证据冲突的修订无法封存")
    ordered = claim_pairs(pairs)
    payload = {"format": FORMAT, "snapshot": snapshot, "snapshot_digest": fingerprint(snapshot),
               "memo": text(memo, 600), "pairs": ordered, "report": chronology.report(),
               "claims": results(chronology, ordered)}
    return {"digest": digest(payload), "payload": payload}


def verify(packet):
    fields(packet, ("digest", "payload"))
    payload = fields(packet["payload"], ("format", "snapshot", "snapshot_digest", "memo", "pairs", "report", "claims"))
    if payload["format"] != FORMAT:
        raise InputError("交接件格式不受支持")
    try:
        matches = packet["digest"] == digest(payload)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InputError("交接件无法规范编码") from exc
    if not matches:
        raise InputError("交接件摘要不一致")
    snapshot = checked_snapshot(payload["snapshot"])
    rebuilt = seal(snapshot, payload["memo"], payload["pairs"])
    if packed(rebuilt) != packed(packet):
        raise InputError("交接件与重新计算的报告不一致")
    return {"digest": rebuilt["digest"], "folio": snapshot["folio"], "revision": snapshot["revision"],
            "claims": rebuilt["payload"]["claims"]}
