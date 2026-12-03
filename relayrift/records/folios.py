from ..errors import Stale
from ..intake import merge
from ..values import fields, text, token
from .revisions import find, save
from .snapshot import make


def listing(db):
    return [dict(row) for row in db.execute("SELECT id, title, head FROM folios ORDER BY id")]


def create(db, data, replay_demo=False):
    fields(data, ("id", "title", "facts"))
    identity, title, facts = token(data["id"]), text(data["title"]), merge({}, data["facts"])
    initial = make(identity, title, 1, facts, [])
    if db.execute("SELECT 1 FROM folios WHERE id=?", (identity,)).fetchone():
        if replay_demo and find(db, identity, 1) == initial:
            return find(db, identity)
        raise Stale("复盘卷标识已存在")
    db.execute("INSERT INTO folios VALUES (?, ?, 1)", (identity, title))
    save(db, initial)
    return initial
