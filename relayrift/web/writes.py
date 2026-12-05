from .. import catalog
from ..errors import Missing
from ..records import folios, packets, revisions
from ..records.snapshot import with_facts, with_hold
from ..review import rehearsal
from ..review.handoff import seal, verify
from ..values import fields, integer, token


def write(database, parts, data):
    if parts == ["verify"]:
        return verify(data)
    if parts == ["rehearsals", "verify"]:
        return rehearsal.verify_ticket(data)
    if parts == ["folios"]:
        with database.writer() as db:
            return folios.create(db, data)
    if len(parts) == 2 and parts[0] == "demos":
        fields(data, ())
        with database.writer() as db:
            return folios.create(db, catalog.intake(token(parts[1])), replay_demo=True)
    if len(parts) == 2 and parts[0] == "rehearsal-demos":
        fields(data, ())
        demo = catalog.rehearsal_intake(token(parts[1]))
        with database.writer() as db:
            snapshot = folios.create(db, demo["folio"], replay_demo=True)
        return {"snapshot": snapshot, "plan": demo["plan"]}
    if len(parts) != 3 or parts[0] != "folios":
        raise Missing("没有对应的写入入口")
    identity, action = token(parts[1]), parts[2]
    if action == "rehearse":
        fields(data, ("revision", "plan"), ("budget_ms",))
        with database.connection() as db:
            snapshot = revisions.find(db, identity, integer(data["revision"], 1))
        budget = data["budget_ms"] if "budget_ms" in data else rehearsal.WINDOW_MS
        return rehearsal.rehearse(snapshot, data["plan"], budget)
    if action == "handoffs":
        fields(data, ("revision", "memo", "pairs"))
        with database.connection() as db:
            snapshot = revisions.find(db, identity, integer(data["revision"], 1))
        packet = seal(snapshot, data["memo"], data["pairs"])
        with database.writer() as db:
            packets.remember(db, packet)
        return packet
    if action == "append":
        fields(data, ("expected", "facts"))
        def delta(snapshot):
            return with_facts(snapshot, data["facts"])
    elif action == "hold":
        fields(data, ("expected", "kind", "id", "hold"))
        def delta(snapshot):
            return with_hold(snapshot, token(data["kind"]), data["id"], data["hold"])
    else:
        raise Missing("没有对应的卷操作")
    with database.writer() as db:
        return revisions.revise(db, identity, integer(data["expected"], 1), delta)
