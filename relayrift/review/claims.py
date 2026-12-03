from ..errors import InputError
from ..values import sequence, token


def claim_pairs(raw):
    pairs = []
    for pair in sequence(raw, 16):
        if len(sequence(pair, 2)) != 2:
            raise InputError("每条结论需要两个事件标识")
        left, right = map(token, pair)
        if (left, right) in pairs:
            raise InputError("交接的事件组合重复")
        pairs.append((left, right))
    if not pairs:
        raise InputError("至少选择一对需要交接的事件")
    return [list(pair) for pair in sorted(pairs)]


def results(chronology, pairs):
    return [{"left": left, "right": right, **chronology.pair(left, right)} for left, right in pairs]
