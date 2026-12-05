from .. import catalog
from ..chronology.analysis import Chronology
from ..errors import Missing
from ..records import folios, packets, revisions
from ..records.snapshot import with_facts, with_hold
from ..review.handoff import seal, verify
from ..review.joint import JOINT_VIEWS, joint_impact, parse_selection
from ..values import fields, integer, token


def write(database, parts, data):
    if parts == ["verify"]:
        return verify(data)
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
        packet = seal(snapshot, data["memo"], data["pairs"])
        with database.writer() as db:
            packets.remember(db, packet)
        return packet
    if action in JOINT_VIEWS:
        fields(data, ("revision", "start", "end", "events"), optional=("limit",))
        selected = parse_selection(data["events"])
        with database.connection() as db:
            snapshot = revisions.find(db, identity, integer(data["revision"], 1))
        return joint_impact(Chronology(snapshot), integer(data["start"]), integer(data["end"]),
                            selected, data.get("limit"))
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
