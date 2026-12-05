import re
from urllib.parse import parse_qs

from .. import catalog
from ..chronology.analysis import Chronology
from ..errors import InputError, Missing
from ..records import folios, packets, revisions
from ..review.compare import compare
from ..review.joint import JOINT_VIEWS, LIMIT_KEYS, joint_impact, parse_limit_text, parse_selection
from ..review.windows import impact
from ..values import integer, token


def query_number(query, key, optional=False):
    values = query.get(key)
    if values is None and optional:
        return None
    if values is None or len(values) != 1 or not re.fullmatch(r"-?[0-9]{1,14}", values[0]):
        raise InputError(f"参数 {key} 需要一个整数")
    return integer(int(values[0]), 1 if key in {"revision", "old", "new"} else -(10**12))


def id_param(query, key):
    values = query.get(key, [])
    if len(values) != 1:
        raise InputError(f"需要一个参数 {key}")
    return token(values[0])


def read(database, parts, search):
    query = parse_qs(search, keep_blank_values=True, max_num_fields=256)
    if parts == ["ready"]:
        with database.connection() as db:
            db.execute("SELECT head FROM folios LIMIT 1").fetchone()
        return {"status": "ready"}
    if parts == ["demos"]:
        return catalog.demos()
    with database.connection() as db:
        if parts == ["folios"]:
            return folios.listing(db)
        if len(parts) == 2 and parts[0] == "handoffs":
            return packets.retrieve(db, parts[1])
        if len(parts) not in {2, 3} or parts[0] != "folios":
            raise Missing("没有对应的读取入口")
        identity = token(parts[1])
        view = parts[2] if len(parts) == 3 else "snapshot"
        return folio_view(db, identity, view, query)


def joint_from_query(snapshot, query):
    raw_events = query.get("events", []) + query.get("event", []) + query.get("ids", [])
    selected = parse_selection(raw_events)
    limit_text = None
    for key in LIMIT_KEYS:
        if query.get(key):
            limit_text = query[key][0]
            break
    limit = parse_limit_text(limit_text)
    plan = Chronology(snapshot)
    return joint_impact(plan, query_number(query, "start"), query_number(query, "end"),
                         selected, limit)


def folio_view(db, identity, view, query):
    if view == "compare":
        old = revisions.find(db, identity, query_number(query, "old"))
        new = revisions.find(db, identity, query_number(query, "new"))
        return compare(old, new, id_param(query, "left"), id_param(query, "right"))
    if view == "handoffs":
        revisions.head(db, identity)
        return packets.list_for(db, identity)
    snapshot = revisions.find(db, identity, query_number(query, "revision", optional=True))
    if view == "snapshot":
        return snapshot
    if view in JOINT_VIEWS:
        return joint_from_query(snapshot, query)
    if view not in {"timeline", "pair", "window"}:
        raise Missing("没有对应的卷视图")
    plan = Chronology(snapshot)
    if view == "timeline":
        return plan.report()
    if view == "pair":
        return plan.pair(id_param(query, "left"), id_param(query, "right"))
    if view == "window" and (query.get("events") or query.get("event") or query.get("joint")):
        return joint_from_query(snapshot, query)
    return impact(plan, query_number(query, "start"), query_number(query, "end"))
