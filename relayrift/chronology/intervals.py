def range_between(closure, left, right):
    backward = closure.upper(right, left)
    return {"min": -backward if backward is not None else None, "max": closure.upper(left, right)}


def order(bounds):
    low, high = bounds["min"], bounds["max"]
    if low == high == 0:
        return "equal"
    if low is not None and low > 0:
        return "before"
    if high is not None and high < 0:
        return "after"
    return "open"


def membership(bounds, start, end):
    low, high = bounds["min"], bounds["max"]
    if (high is not None and high < start) or (low is not None and low >= end):
        return "outside"
    if low is not None and high is not None and low >= start and high < end:
        return "inside"
    return "open"
