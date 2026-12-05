"""Temporary engine verification: run the cross-review engine on generated fixtures."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relayrift.crossreview.review import check_review
from relayrift.crossreview.engine import evaluate_folio
from relayrift.crossreview.verdict import assemble

ROOT = Path(__file__).resolve().parents[1] / "examples" / "cross-cases"


def load(name):
    with open(ROOT / name, "rb") as handle:
        return json.load(handle)


def main(review_name):
    review = check_review(load(f"{review_name}.review.json"))
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0
    for entry in review["folios"]:
        snapshot = load(f"{entry['folio']}.json")
        snapshot = {"folio": snapshot["id"], "title": snapshot["title"],
                    "revision": 1, "facts": snapshot["facts"], "held": []}
        report = evaluate_folio(review, entry, snapshot, time_budget=budget)
        verdict = assemble(entry, review, report)
        print("=" * 70)
        print(entry["folio"], "->", verdict["verdict_label"])
        for line in verdict["basis"]:
            print("  -", line)
        print(f"  nodes={report['nodes_visited']} leaves={report['leaves_checked']} "
              f"witnesses={len(report['witnesses'])} violations={report['violation_total']} "
              f"status={report['status']} material={report['material']}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "edge-cases")
