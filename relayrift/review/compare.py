from ..chronology.analysis import Chronology


def compare(old, new, left, right):
    def evidence(snapshot):
        return {f"{kind}/{row['id']}" for kind, rows in snapshot["facts"].items() for row in rows}

    return {"before": {"revision": old["revision"], **Chronology(old).pair(left, right, missing=True)},
            "after": {"revision": new["revision"], **Chronology(new).pair(left, right, missing=True)},
            "added": sorted(evidence(new) - evidence(old)), "absent": sorted(evidence(old) - evidence(new)),
            "held": sorted(set(new["held"]) - set(old["held"])), "restored": sorted(set(old["held"]) - set(new["held"]))}
