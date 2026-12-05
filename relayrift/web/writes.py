from .. import catalog
from ..errors import Missing
from ..records import folios, packets, revisions
from ..records.snapshot import with_facts, with_hold
from ..review.handoff import seal as seal_handoff, verify as verify_handoff
from ..review.supplement import result as supplement_result, seal as seal_supplement, verify_packet
from ..values import checksum, fields, integer, token


def archive(database):
    return packets.Archive(database)


def write(database, parts, data):
    if parts == ["verify"]:
        verified = verify_packet(data, archive(database), verify_handoff)
        return supplement_result(verified)
    if parts == ["archive", "handoffs"]:
        fields(data, ("packet",))
        verified = verify_packet(data["packet"], archive(database), verify_handoff)
        return archive(database).admit(data["packet"], verified)
    if parts == ["folios"]:
        with database.writer() as db:
            return folios.create(db, data)
    if len(parts) == 2 and parts[0] == "demos":
        fields(data, ())
        with database.writer() as db:
            return folios.create(db, catalog.intake(token(parts[1])), replay_demo=True)
    if len(parts) != 3 or parts[0] != "folios":
        raise Missing("没有对应的写入入口")
    identity, action = token(parts[1]), parts[2]
    if action == "handoffs":
        fields(data, ("revision", "memo", "pairs"))
        with database.connection() as db:
            snapshot = revisions.find(db, identity, integer(data["revision"], 1))
        packet = seal_handoff(snapshot, data["memo"], data["pairs"])
        with database.writer() as db:
            packets.remember(db, packet)
        return packet
    if action == "supplements":
        fields(data, ("parent", "revision", "memo", "pairs"))
        parent = packets.retrieve(database, checksum(data["parent"]))
        with database.connection() as db:
            snapshot = revisions.find(db, identity, integer(data["revision"], 1))
        packet = seal_supplement(parent, snapshot, data["memo"], data["pairs"])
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
