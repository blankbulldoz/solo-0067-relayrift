from ..chronology.intervals import membership
from ..errors import InputError
from ..values import paired_bounds


def impact(chronology, start, end):
    start, end = paired_bounds(start, end)
    if start == end:
        raise InputError("影响窗口须有正长度")
    result = chronology.report()
    if result["status"] == "conflict":
        return result
    return {"status": "ready", "start": start, "end": end,
            "events": [{**row, "membership": membership(row, start, end)} for row in result["events"]]}
