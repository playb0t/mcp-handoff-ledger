"""A reader sees no error on one page of a log. A case file shows what that page is able to say.

Two logs cover the same hour with 120 entries each, and their first 100 entries are equal. One of them holds
an error after that. A reader that stops at 100 entries sees the same page twice. A reader that goes on to the
end of the hour does not.

    python examples/log_window.py            print the four results
    python examples/log_window.py --out DIR  also write the case files and print each plan digest
                                             (DIR must not already hold them)

Standard library, this package and its dependency `cryptography`. No network, no clock: every time is fixed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case
from flightrecord.codec import digest, write_json

START, END = "2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z"
READ_AT, CUTOFF = "2026-01-01T11:05:00Z", "2026-01-01T11:05:01Z"


def log(name: str) -> list[case.Doc]:
    """One entry every 30 seconds for an hour. The two logs differ in entry 111 and nowhere else."""
    return [{"at": f"2026-01-01T10:{n // 2:02d}:{30 * (n % 2):02d}Z",
             "level": "ERROR" if name == "failing" and n == 110 else "INFO"} for n in range(120)]


def plan(name: str, public: str) -> case.Doc:
    """The effect is the event itself, "an error was logged". The case is asked whether it happened."""
    request = digest({"log": name, "query": "level = ERROR"})
    return {"id": f"{name}-hour", "title": "Errors in the log between 10:00 and 11:00", "steward": "on-call",
            "rules": case.RULES,
            "effects": [{"id": "error", "title": "An error was logged", "profile": "log-window",
                         "requires": case.HISTORY_ABSENCE,
                         "subject": {"request_binding": request, "start": START, "end": END}}],
            "profiles": {"log-window": {
                "observers": {"log-reader": public}, "witness": "actor", "resources": None, "fresh_for_ms": None,
                "outcomes": {"error_seen": "confirmed", "no_error": "ruled_out", "page_ended": "unknown"}}}}


def observe(subject: case.Doc, entries: list[case.Doc], limit: int) -> case.Doc:
    """What the reader can state: what it saw, and how much of the hour it covered."""
    page, truncated = entries[:limit], len(entries) > limit
    errors = sum(entry["level"] == "ERROR" for entry in page)
    return {"subject": subject, "outcome_at": READ_AT, "resource": None, "resource_at": None,
            "outcome": "error_seen" if errors else "page_ended" if truncated else "no_error",
            "facts": {"entries_read": str(len(page)), "errors_seen": str(errors)},
            "history_coverage": {
                "from_at": START, "through_at": END, "checked_at": READ_AT, "truncated": truncated,
                "status": "incomplete" if truncated else "complete",
                "reason": "the page ended before the hour did" if truncated else "the whole hour was read",
                "intervals": [] if truncated else [{"start": START, "end": END}]}}


def run(name: str, limit: int, out: Path | None = None) -> case.Doc:
    key = Ed25519PrivateKey.generate()
    bundle = case.empty(plan(name, case.encode(key.public_key().public_bytes_raw())))
    anchor = digest(bundle["plan"])
    entries = log(name)
    native = observe(bundle["plan"]["effects"][0]["subject"], entries, limit)
    refusal = None
    if native["history_coverage"]["truncated"]:
        try:  # the same cut page, signed as if it had settled the question
            case.attest(bundle, anchor, "error", "log-reader", READ_AT, {**native, "outcome": "no_error"}, key)
        except ValueError as exc:
            refusal = str(exc)
    bundle = case.attest(bundle, anchor, "error", "log-reader", READ_AT, native, key)
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{name}-{limit}.json"
        write_json(path, bundle)
        print(f"{path.name}  plan digest {anchor}")
    report = case.assess(bundle, anchor, CUTOFF)
    return {"log": name, "read": f"{min(limit, len(entries))} of {len(entries)}",
            "reader_saw": "an error" if native["facts"]["errors_seen"] != "0" else "no error",
            "outcome": report["effects"][0]["outcome"], "refusal": refusal}


EXPECTED = {("quiet", 100): "unknown", ("failing", 100): "unknown",
            ("quiet", 120): "ruled_out", ("failing", 120): "confirmed"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, help="directory for the case files")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    table = [run(name, limit, args.out) for name, limit in EXPECTED]
    if args.json:
        print(json.dumps(table, indent=1))
    else:
        print(f"{'log':<9}{'read':<13}{'the reader saw':<17}was an error logged?")
        for row in table:
            print(f"{row['log']:<9}{row['read']:<13}{row['reader_saw']:<17}{row['outcome']}")
    refused = [bool(row["refusal"]) for row in table] == [True, True, False, False]
    return 0 if refused and [row["outcome"] for row in table] == list(EXPECTED.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
