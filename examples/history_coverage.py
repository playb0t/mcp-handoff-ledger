"""Hand off a confirmed write when the history of later effects becomes incomplete."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flightrecord import case, cli
from flightrecord.codec import digest

FIRST = "2026-01-01T10:00:00Z"
COVERED = "2026-01-01T10:00:01Z"
GAP = "2026-01-01T10:00:02Z"


def build() -> tuple[str, case.Doc, case.Doc]:
    writer = Ed25519PrivateKey.generate()
    historian = Ed25519PrivateKey.generate()
    subject = {"operation": "archive-item-42", "resource": "archive/42"}

    def public(key: Ed25519PrivateKey) -> str:
        return case.encode(key.public_key().public_bytes_raw())

    plan = case.declared({
        "id": "archive-handoff",
        "title": "Archive an item and establish history coverage through handoff",
        "steward": "archive-team",
        "rules": case.RULES,
        "effects": [
            {"id": "archived", "title": "The archive write took place", "profile": "archive", "subject": subject},
            {"id": "history", "title": "History coverage for this interval", "profile": "history",
             "requires": "state", "subject": {**subject, "interval": FIRST + "/" + COVERED}},
        ],
        "profiles": {
            "archive": {"witness": "independent", "observers": {"reader": public(writer)},
                        "outcomes": {"seen": "confirmed", "repeated": "repeated", "absent": "ruled_out"},
                        "resources": None, "fresh_for_ms": None},
            "history": {"witness": "independent", "observers": {"history-reader": public(historian)},
                        "outcomes": {"checked": "confirmed", "unresolved": "unknown"},
                        "resources": {"covered": "matches", "outside": "different", "missing-tail": "unknown"},
                        "fresh_for_ms": 60000},
        },
    })
    anchor = digest(plan)
    initial = case.attest(case.empty(plan), anchor, "archived", "reader", FIRST,
                          {"subject": subject, "outcome": "seen", "outcome_at": FIRST,
                           "resource": None, "resource_at": None, "facts": {"record": "archive/42"}},
                          writer)
    history = plan["effects"][1]["subject"]
    before = case.attest(initial, anchor, "history", "history-reader", COVERED,
                         {"subject": history, "outcome": "checked", "outcome_at": COVERED,
                          "resource": "covered", "resource_at": COVERED, "facts": {}}, historian)
    after = case.attest(before, anchor, "history", "history-reader", GAP,
                        {"subject": history, "outcome": "unresolved", "outcome_at": GAP,
                         "resource": "missing-tail", "resource_at": GAP,
                         "facts": {"reason": "archive history has an unobserved interval"}}, historian)
    return anchor, before, after


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="directory for the signed snapshots and their pins")
    args = parser.parse_args()
    anchor, before, after = build()
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    for name, bundle, at in (("before", before, COVERED), ("after", after, GAP)):
        pin = digest(bundle)
        report = case.assess(bundle, anchor, at, pin)
        expected = ("effects_confirmed", "confirmed") if name == "before" else ("open", "unknown")
        assert (report["status"], report["effects"][1]["outcome"]) == expected
        assert report["effects"][0]["outcome"] == "confirmed"
        print(f"{name}\n{cli.summary(report)}")
        if args.out:
            for suffix, value in (("json", bundle), ("pins.json", {"anchor": anchor, "snapshot": pin, "at": at})):
                with (args.out / f"{name}.{suffix}").open("x", encoding="utf-8") as stream:
                    json.dump(value, stream, indent=2)
                    stream.write("\n")


if __name__ == "__main__":
    main()
