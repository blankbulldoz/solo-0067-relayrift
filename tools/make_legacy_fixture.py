#!/usr/bin/env python3
"""Generate the checked-in legacy handoff fixture with the *baseline* contract.

The r005 segment extension is additive.  This script pins a sealed
``relayrift-handoff/1`` packet produced from the shipped old volume
``examples/night-arc.json`` (revision 1, pair queue -> degrade) so that the
extended workbench can be checked for import / history / independent replay
compatibility.

Run from the repository root:

    python3 tools/make_legacy_fixture.py

The output is deterministic (canonical JSON + sha256 digest).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from relayrift.encoding import read_json  # noqa: E402
from relayrift.records.folios import create  # noqa: E402
from relayrift.records.schema import Database  # noqa: E402
from relayrift.records.revisions import find  # noqa: E402
from relayrift.review.handoff import seal  # noqa: E402
from tempfile import TemporaryDirectory  # noqa: E402

MEMO = "r005 兼容性基线：由初始基线代码（提交 18b2ca4）封存的旧版交接件"
PAIRS = [["queue", "degrade"]]
OUT = ROOT / "fixtures" / "legacy" / "handoff-night-arc-r1-baseline.json"


def main():
    payload = read_json((ROOT / "examples" / "night-arc.json").read_bytes())
    with TemporaryDirectory(prefix="relayrift-legacy-") as folder:
        database = Database(Path(folder) / "legacy.sqlite3")
        with database.writer() as db:
            snapshot = create(db, payload)
            pinned = find(db, "night-arc", 1)
            assert pinned == snapshot
            packet = seal(pinned, MEMO, PAIRS)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(packet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")
    print(f"digest {packet['digest']}")
    print(f"format {packet['payload']['format']}")
    for claim in packet["payload"]["claims"]:
        print(f"claim {claim['left']} -> {claim['right']}: "
              f"status={claim['status']} min={claim['min']} max={claim['max']}")


if __name__ == "__main__":
    main()
