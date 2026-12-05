from .. import catalog
from ..errors import InputError, Missing
from ..records import crossviews, folios, packets, revisions
from ..records.snapshot import with_facts, with_hold
from ..review.handoff import seal, verify
from ..crossreview.review import check_review
from ..crossreview.run import run_review, split_cursors
from ..values import fields, integer, token


def write(database, parts, data):
    if parts == ["verify"]:
        return verify(data)
    if parts == ["cross-verify"]:
        return crossviews.verify_packet(data)
    if parts == ["folios"]:
        with database.writer() as db:
            return folios.create(db, data)
    if len(parts) == 2 and parts[0] == "demos":
        fields(data, ())
        with database.writer() as db:
            return folios.create(db, catalog.intake(token(parts[1])), replay_demo=True)
    if len(parts) == 2 and parts[0] == "cross-demos":
        fields(data, ())
        with database.writer() as db:
            return catalog.load_cross_demo(db, token(parts[1]))
    if parts == ["cross-reviews"]:
        review = check_review(data)
        with database.writer() as db:
            return crossviews.save_review(db, review)
    if len(parts) == 3 and parts[0] == "cross-reviews" and parts[2] == "run":
        fields(data, (), ("time_budget", "max_nodes", "cursors", "folio_key"))
        identity = token(parts[1])
        budget = min(10.0, max(0.05, float(data.get("time_budget", 10.0))))
        max_nodes = integer(data["max_nodes"], 1) if data.get("max_nodes") is not None else None
        cursors = data.get("cursors") or {}
        if not isinstance(cursors, dict):
            raise InputError("续查游标结构无效")
        folio_key = data.get("folio_key")
        if folio_key is not None and not isinstance(folio_key, str):
            raise InputError("卷标识格式无效")
        with database.writer() as db:
            review, saved = crossviews.load(db, identity)
            merged = {**saved, **cursors}
            results = run_review(db, review, time_budget=budget, max_nodes=max_nodes,
                                 cursors=merged, folio_only=folio_key)
            next_cursors = split_cursors(results)
            crossviews.save_cursors(db, identity, {**merged, **next_cursors})
            _, current = crossviews.load(db, identity)
        return {"results": results, "cursors": current}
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
