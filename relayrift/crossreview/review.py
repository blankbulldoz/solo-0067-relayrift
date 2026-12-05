from ..errors import InputError
from ..values import fields, integer, sequence, text, token

FORMAT = "relayrift-cross-review/1"
ROLE_CAP = 8
CONDITION_CAP = 16
FOLIO_CAP = 12
CANDIDATE_CAP = 24


def condition(row, roles):
    parsed = fields(row, ("id", "left", "right", "low", "high"), ("note",))
    identity = token(parsed["id"])
    left, right = token(parsed["left"]), token(parsed["right"])
    if left == right:
        raise InputError("时差条件的两个角色须不同")
    if left not in roles or right not in roles:
        raise InputError(f"条件 {identity} 引用了未登记的角色")
    low, high = integer(parsed["low"]), integer(parsed["high"])
    if low > high:
        raise InputError(f"条件 {identity} 的下界不能大于上界")
    note = text(parsed["note"], 240) if "note" in parsed else ""
    return {"id": identity, "left": left, "right": right, "low": low, "high": high, "note": note}


def folio_entry(row, roles):
    parsed = fields(row, ("folio", "revision", "candidates"), ("label",))
    identity = token(parsed["folio"])
    revision = integer(parsed["revision"], 1)
    label = text(parsed["label"], 160) if "label" in parsed else identity
    raw = parsed["candidates"]
    if not isinstance(raw, dict) or set(raw) != set(roles):
        raise InputError(f"卷 {identity} 必须为每个角色给出候选事件，且不得多出角色")
    candidates = {}
    seen = set()
    for role in roles:
        events = sequence(raw[role], CANDIDATE_CAP)
        if not events:
            raise InputError(f"卷 {identity} 的角色 {role} 至少需要一个候选事件")
        chosen = []
        for event_id in events:
            event_id = token(event_id)
            if event_id in seen:
                raise InputError(f"卷 {identity} 的候选事件 {event_id} 被多个角色或重复列出")
            seen.add(event_id)
            chosen.append(event_id)
        candidates[role] = chosen
    return {"folio": identity, "revision": revision, "label": label, "candidates": candidates}


def check_review(value):
    fields(value, ("format", "id", "title", "roles", "conditions", "folios"), ("memo",))
    if value["format"] != FORMAT:
        raise InputError("跨案复核文档格式不受支持")
    identity, title = token(value["id"]), text(value["title"])
    memo = text(value["memo"], 600) if "memo" in value else ""
    roles = sequence(value["roles"], ROLE_CAP)
    if len(roles) < 2:
        raise InputError("跨案复核至少需要两个角色")
    roles = [token(role) for role in roles]
    if len(set(roles)) != len(roles):
        raise InputError("角色标识重复")
    conditions = sequence(value["conditions"], CONDITION_CAP)
    if not conditions:
        raise InputError("至少需要一条角色间时差条件")
    parsed_conditions = []
    condition_ids = set()
    for row in conditions:
        item = condition(row, set(roles))
        if item["id"] in condition_ids:
            raise InputError(f"条件标识 {item['id']} 重复")
        condition_ids.add(item["id"])
        parsed_conditions.append(item)
    folios = sequence(value["folios"], FOLIO_CAP)
    if not folios:
        raise InputError("跨案复核至少需要指定一个卷")
    parsed_folios = [folio_entry(row, roles) for row in folios]
    folio_keys = [(row["folio"], row["revision"]) for row in parsed_folios]
    if len(set(folio_keys)) != len(folio_keys):
        raise InputError("同一卷的同一修订不得重复加入复核")
    return {"format": FORMAT, "id": identity, "title": title, "memo": memo,
            "roles": roles, "conditions": parsed_conditions, "folios": parsed_folios}


def canonical(value):
    # check_review already normalises role order and rejects extra roles.
    return check_review(value)
