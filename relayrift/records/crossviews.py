import json

from ..encoding import digest, packed
from ..errors import InputError, Missing
from ..values import fields
from ..crossreview.review import FORMAT, canonical


def save_review(db, document):
    review = canonical(document)
    body = packed(review)
    db.execute("INSERT INTO cross_reviews(id, document, cursors) VALUES(?, ?, '{}') "
               "ON CONFLICT(id) DO UPDATE SET document=excluded.document",
               (review["id"], body))
    return review


def listing(db):
    return [dict(row) for row in db.execute("SELECT id FROM cross_reviews ORDER BY id")]


def load(db, identity):
    row = db.execute("SELECT document, cursors FROM cross_reviews WHERE id=?", (identity,)).fetchone()
    if row is None:
        raise Missing("未找到跨案复核文档")
    return json.loads(row["document"]), json.loads(row["cursors"])


def save_cursors(db, identity, cursors):
    load(db, identity)
    db.execute("UPDATE cross_reviews SET cursors=? WHERE id=?", (packed(cursors), identity))


def packet(db, identity):
    review, cursors = load(db, identity)
    payload = {"format": FORMAT, "review": review, "cursors": cursors}
    return {"digest": digest(payload), "payload": payload}


def verify_packet(data):
    fields(data, ("digest", "payload"))
    payload = fields(data["payload"], ("format", "review", "cursors"))
    if payload["format"] != FORMAT:
        raise InputError("跨案交接卷格式不受支持")
    if data["digest"] != digest(payload):
        raise InputError("跨案交接卷摘要不一致")
    review = canonical(payload["review"])
    if not isinstance(payload["cursors"], dict):
        raise InputError("续查游标结构无效")
    return {"digest": data["digest"], "id": review["id"],
            "folios": len(review["folios"]), "roles": len(review["roles"])}
