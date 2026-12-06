"""Tier contracts for a candidate probe.

A probe measures ``O[right] - O[left]``.  Its contract partitions every integer
into 4–6 *reply tiers*: the first tier reaches −∞ and the last +∞, expressing a
reading below or above the instrument's measuring range.  Tiers are pairwise
disjoint integer intervals, and adjacent tiers meet exactly
(``next.low == previous.high + 1``) so that a boundary value belongs to one and
only one tier — never to two, and never to a silent gap.
"""

from ..errors import InputError
from ..values import fields, sequence, text

TIER_MIN = 4
TIER_MAX = 6


def optional_integer(value):
    if value is None:
        return None
    if type(value) is not int or not -(10 ** 12) <= value <= 10 ** 12:
        raise InputError("回包档位边界须为 1e12 内的整数或 null")
    return value


def tier(row):
    fields(row, ("code", "low", "high"))
    low, high = optional_integer(row["low"]), optional_integer(row["high"])
    if low is None and high is None:
        raise InputError("回包档位不能两端都无界")
    if low is not None and high is not None and low > high:
        raise InputError("回包档位的整数下界大于上界")
    return {"code": text(row["code"], 24), "low": low, "high": high}


def contract(rows):
    entries = [tier(row) for row in sequence(rows, TIER_MAX)]
    if len(entries) < TIER_MIN:
        raise InputError(f"候选探针需要 {TIER_MIN} 至 {TIER_MAX} 个回包档位")
    if len({entry["code"] for entry in entries}) != len(entries):
        raise InputError("候选探针的回包档位代号重复")
    last = len(entries) - 1
    if entries[0]["low"] is not None:
        raise InputError("首个回包档位须下界无界，以表达低于测量范围")
    if entries[0]["high"] is None:
        raise InputError("回包档位只能在一端无界")
    if entries[last]["high"] is not None:
        raise InputError("末个回包档位须上界无界，以表达高于测量范围")
    if entries[last]["low"] is None:
        raise InputError("回包档位只能在一端无界")
    for index in range(1, len(entries)):
        before, after = entries[index - 1], entries[index]
        if before["high"] is None:
            raise InputError("只有末个回包档位可以上界无界")
        if after["low"] is None:
            raise InputError("只有首个回包档位可以下界无界")
        if after["low"] != before["high"] + 1:
            raise InputError("相接的回包档位必须连续：交界整数只归属下侧一档，且不得留空档")
    return entries


def edges(entry, left, right, fact):
    result = []
    if entry["high"] is not None:
        result.append((left, right, entry["high"], fact))
    if entry["low"] is not None:
        result.append((right, left, -entry["low"], fact))
    return result
