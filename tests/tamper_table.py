"""Tamper table: six things an observer can do to its own receipts, and whether the offline check marks them.

    python tests/tamper_table.py                 this checkout
    python tests/tamper_table.py OTHER_CHECKOUT  another checkout of the package, for example the 0.3.0 release

On a checkout without the numbered tape the receipts are plain and there is no collector. On one with it the
observer numbers and links its receipts and a collector signs a request note for every request. One in-memory
observer, fixed times, no network.

An act counts as marked when the offline check refuses the file, reports the case as `needs_review`, or lists a
tape mark. The control row is the honest run. The unit suite asserts the same acts (`tests/test_tape.py`).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]).resolve()))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from flightrecord import __version__, case  # noqa: E402
from flightrecord.codec import digest  # noqa: E402

TAPE = hasattr(case, "note_request")
SUBJECT = {"channel": "release", "build": "b-204"}
observer_key, collector_key = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()


def t(n: int) -> str:
    return f"2026-01-01T00:00:{n:02d}Z"


def public(key: Ed25519PrivateKey) -> str:
    return case.encode(key.public_key().public_bytes_raw())


PROFILE = {"observers": {"channel-reader": public(observer_key)}, "resources": None, "fresh_for_ms": None,
           "outcomes": {"once": "confirmed", "twice": "repeated", "never": "ruled_out", "none": "unknown"}}
PLAN = {"id": "activate-204", "title": "Activate the build on the release channel", "steward": "release-on-call",
        "profiles": {"channel-log/1": PROFILE},
        "effects": [{"id": "activate", "title": "The build went live once", "profile": "channel-log/1",
                     "subject": SUBJECT}]}
if TAPE:
    PROFILE["witness"] = "actor"
    PLAN.update(rules=case.RULES, collectors={"shift-collector": public(collector_key)})
ANCHOR = digest(PLAN)


def challenge(n: int) -> str:
    return f"challenge-{n:04d}-0123456789"


def receipt(native: str, at: str, seq: int = 1, prev: str | None = None, ask: int = 1) -> case.Doc:
    observation = {"subject": SUBJECT, "outcome": native, "resource": None, "facts": {}, "outcome_at": at,
                   "resource_at": None}
    if TAPE:
        chain = {"seq": seq, "prev": prev, "challenge": challenge(ask), "run": "run-a"}
        return case.attest(case.empty(PLAN), ANCHOR, "activate", "channel-reader", at, observation, observer_key,
                           chain)["receipts"][0]
    return case.attest(case.empty(PLAN), ANCHOR, "activate", "channel-reader", at, observation, observer_key)["receipts"][0]


class Book:
    """The collector's request notes of one history."""

    def __init__(self) -> None:
        self.bundle = case.empty(PLAN)

    def note(self, ask: int, asked_at: str, head: str | None, answer: case.Doc | None = None,
             accepted_at: str | None = None) -> "Book":
        if TAPE:
            request = {"effect": "activate", "observer": "channel-reader", "challenge": challenge(ask), "head": head,
                       "asked_at": asked_at}
            self.bundle = case.note_request(self.bundle, ANCHOR, "shift-collector", collector_key, request,
                                            None if answer is None else digest(answer["body"]), accepted_at)
        return self

    @property
    def notes(self) -> list[case.Doc]:
        return self.bundle.get("requests", [])


def check(receipts: list[case.Doc], notes: list[case.Doc] | None) -> tuple[bool, str, str]:
    bundle = {"format": case.FORMAT, "plan": PLAN, "receipts": receipts}
    if TAPE and notes is not None:
        bundle["requests"] = notes
    try:
        report = case.assess(bundle, ANCHOR, t(50))
    except ValueError as exc:
        return True, "refused", str(exc)
    marks = sorted({m["kind"] for m in report.get("tape", [])})
    return bool(marks) or report["status"] == "needs_review", report["status"], ", ".join(marks) or "-"


def rows() -> list[tuple[str, tuple[bool, str, str]]]:
    r1 = receipt("once", t(2), 1, None, 1)
    r2 = receipt("once", t(6), 2, digest(r1["body"]), 2)
    out = [("control: the honest run", check([r1, r2], Book().note(1, t(1), None, r1, t(3))
                                             .note(2, t(5), digest(r1["body"]), r2, t(7)).notes))]
    # 1. The second reading says "twice"; the observer does not hand it over.
    out.append(("1 withhold a receipt", check([r1], Book().note(1, t(1), None, r1, t(3)).note(2, t(5), digest(r1["body"])).notes)))
    # 2. The first reading says "never"; the observer drops it, starts its numbers again and answers the next request.
    kept = receipt("once", t(6), 1, None, 2)
    out.append(("2 observe twice, hand over the second", check([kept], Book().note(1, t(1), None).note(2, t(5), None, kept, t(7)).notes)))
    # 3. Asked at second 15, the receipt is stamped at second 2.
    early = receipt("once", t(2), 1, None, 1)
    out.append(("3 stamp a receipt earlier", check([early], Book().note(1, t(15), None, early, t(17)).notes)))
    # 4. Accepted at second 17, the receipt is stamped at second 40.
    late = receipt("once", t(40), 1, None, 1)
    out.append(("4 stamp a receipt later", check([late], Book().note(1, t(15), None, late, t(17)).notes)))
    # 5. A native code the pinned mapping does not contain.
    try:
        bad = receipt("blessed", t(2), 1, None, 1)
        out.append(("5 report a class outside the mapping", check([bad], Book().note(1, t(1), None, bad, t(3)).notes)))
    except ValueError as exc:
        out.append(("5 report a class outside the mapping", (True, "refused", str(exc))))
    # 6. The history was "never" then "once"; afterwards the key holder signs one clean "once" and the notes are dropped.
    clean = receipt("once", t(2), 1, None, 1)
    out.append(("6 sign the history again afterwards", check([clean], [])))
    # 7, 8. The record in the source is changed before the reading; the observer reports what it read.
    out.append(("7, 8 change the source before the reading", check([r1], Book().note(1, t(1), None, r1, t(3)).notes)))
    return out


if __name__ == "__main__":
    print(f"flightrecord {__version__}   numbered tape: {'yes' if TAPE else 'no'}")
    marked = 0
    for label, (is_marked, status, detail) in rows():
        marked += is_marked and label[0] in "123456"
        print(f"  {label:<44} | {'MARKED' if is_marked else 'unmarked':<8} | {status:<17} | {detail[:60]}")
    print(f"  acts 1 to 6 marked: {marked} of 6")
