from ..encoding import digest
from ..errors import InputError
from ..intake import SWITCHABLE, merge
from ..values import fields, integer, sequence, text, token


def make(identity, title, rev, facts, held):
    return {"folio": identity, "title": title, "revision": rev, "facts": facts, "held": sorted(held)}


def checked_snapshot(value):
    fields(value, ("folio", "title", "revision", "facts", "held"))
    facts = merge({}, value["facts"])
    held = sequence(value["held"], 320)
    if any(type(key) is not str for key in held) or len(set(held)) != len(held) or not set(held) <= allowed_holds(facts):
        raise InputError("快照含未知或重复的搁置项")
    canonical = make(token(value["folio"]), text(value["title"]), integer(value["revision"], 1), facts, held)
    if canonical != value:
        raise InputError("快照内容未规范化")
    return canonical


def allowed_holds(facts):
    return {f"{kind}/{row['id']}" for kind in SWITCHABLE for row in facts.get(kind, [])}


def with_facts(snapshot, incoming):
    return merge(snapshot["facts"], incoming), snapshot["held"]


def with_hold(snapshot, kind, evidence_id, hold):
    key = f"{kind}/{token(evidence_id)}"
    if key not in allowed_holds(snapshot["facts"]) or type(hold) is not bool:
        raise InputError("只能搁置或恢复已经登记的校时或链路证据")
    held = set(snapshot["held"])
    if hold:
        held.add(key)
    else:
        held.discard(key)
    return snapshot["facts"], sorted(held)


def fingerprint(snapshot):
    return digest(snapshot)
