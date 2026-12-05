"""Orchestrate one cross-case review over several fixed revisions."""
from ..records import revisions
from .engine import evaluate_folio
from .verdict import assemble


def run_review(db, review, time_budget=10.0, max_nodes=None, cursors=None, folio_only=None):
    cursors = cursors or {}
    results = []
    for entry in review["folios"]:
        key = f"{entry['folio']}@{entry['revision']}"
        if folio_only is not None and key != folio_only:
            continue
        snapshot = revisions.find(db, entry["folio"], entry["revision"])
        cursor = cursors.get(key)
        report = evaluate_folio(review, entry, snapshot,
                                time_budget=time_budget, max_nodes=max_nodes, cursor=cursor)
        assembled = assemble(entry, review, report)
        assembled["folio"] = entry["folio"]
        assembled["revision"] = entry["revision"]
        assembled["label"] = entry["label"]
        assembled["key"] = key
        results.append(assembled)
    return results


def split_cursors(results):
    cursors = {}
    for result in results:
        if result.get("cursor"):
            cursors[result["key"]] = result["cursor"]
    return cursors
