"""The numbered tape: what can be done to receipts and request notes, and whether the offline check marks it."""
from __future__ import annotations

import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case
from flightrecord.codec import digest

SUBJECT = {"channel": "release", "build": "b-204"}
ABSENT = "sha256:" + "0" * 64


def t(n: int) -> str:
    return f"2026-01-01T00:00:{n:02d}Z"


def challenge(n: int) -> str:
    return f"challenge-{n:04d}-0123456789"


def public(key: Ed25519PrivateKey) -> str:
    return case.encode(key.public_key().public_bytes_raw())


class Rig:
    """One observer and its collectors, fixed times. Receipts are made one at a time; notes go into one book."""

    def __init__(self, collectors: tuple[str, ...] = ("shift-collector",), rules: bool = True) -> None:
        self.observer_key = Ed25519PrivateKey.generate()
        self.collector_keys = {name: Ed25519PrivateKey.generate() for name in collectors}
        profile = {"observers": {"channel-reader": public(self.observer_key)}, "resources": None, "fresh_for_ms": None,
                   "outcomes": {"once": "confirmed", "twice": "repeated", "never": "ruled_out", "none": "unknown"}}
        self.plan = {"id": "activate-204", "title": "Activate the build on the release channel",
                     "steward": "release-on-call", "profiles": {"channel-log/1": profile},
                     "effects": [{"id": "activate", "title": "The build went live once", "profile": "channel-log/1",
                                  "subject": SUBJECT}]}
        if rules:
            self.plan["rules"] = case.RULES
            profile["witness"] = "actor"
        if collectors:
            self.plan["collectors"] = {name: public(key) for name, key in self.collector_keys.items()}
        self.anchor = digest(self.plan)
        self.fresh()

    def fresh(self) -> None:
        """Start a new book of request notes: another history on the same plan."""
        self.book = case.empty(self.plan)

    def receipt(self, native: str, at: str, seq: int | None = 1, prev: str | None = None, ask: int | None = 1,
                run: str = "run-a", read_at: str | None = None) -> case.Doc:
        observation = {"subject": SUBJECT, "outcome": native, "resource": None, "facts": {},
                       "outcome_at": read_at or at, "resource_at": None}
        chain = None if seq is None else {"seq": seq, "prev": prev, "run": run,
                                          "challenge": None if ask is None else challenge(ask)}
        made = case.attest(case.empty(self.plan), self.anchor, "activate", "channel-reader", at, observation,
                           self.observer_key, chain)
        return made["receipts"][0]

    def note(self, ask: int, asked_at: str, head: str | None, answer: case.Doc | None = None,
             accepted_at: str | None = None, collector: str = "shift-collector") -> case.Doc:
        request = {"effect": "activate", "observer": "channel-reader", "challenge": challenge(ask), "head": head,
                   "asked_at": asked_at}
        self.book = case.note_request(self.book, self.anchor, collector, self.collector_keys[collector], request,
                                      None if answer is None else digest(answer["body"]), accepted_at)
        return self.book["requests"][-1]

    def check(self, receipts: list[case.Doc], notes: list[case.Doc] | None = None, at: str = t(50),
              snapshot: str | None = None) -> tuple[str, list[str]]:
        bundle = {"format": case.FORMAT, "plan": self.plan, "receipts": receipts}
        if notes is not None:
            bundle["requests"] = notes
        report = case.assess(bundle, self.anchor, at, snapshot)
        return report["status"], sorted({m["kind"] for m in report["tape"]})


class TamperTableTests(unittest.TestCase):
    """Six things an observer can do to its own receipts, each against the offline check."""

    def setUp(self) -> None:
        self.rig = Rig()
        self.r1 = self.rig.receipt("once", t(2), 1, None, 1)
        self.r2 = self.rig.receipt("once", t(6), 2, digest(self.r1["body"]), 2)

    def test_control_the_honest_run_is_clean(self) -> None:
        notes = [self.rig.note(1, t(1), None, self.r1, t(3)), self.rig.note(2, t(5), digest(self.r1["body"]), self.r2, t(7))]
        self.assertEqual(self.rig.check([self.r1, self.r2], notes), ("effects_confirmed", []))

    def test_act_1_a_withheld_receipt_leaves_an_unanswered_request(self) -> None:
        notes = [self.rig.note(1, t(1), None, self.r1, t(3)), self.rig.note(2, t(5), digest(self.r1["body"]))]
        self.assertEqual(self.rig.check([self.r1], notes), ("needs_review", ["unanswered"]))

    def test_act_2_observing_twice_and_handing_over_the_second(self) -> None:
        # The first reading was dropped and the numbers started again: the first request stays unanswered.
        kept = self.rig.receipt("once", t(6), 1, None, 2)
        notes = [self.rig.note(1, t(1), None), self.rig.note(2, t(5), None, kept, t(7))]
        self.assertEqual(self.rig.check([kept], notes), ("needs_review", ["unanswered"]))
        # The observer kept counting and handed over receipt 2 only: the number is missing as well.
        self.rig.fresh()
        notes = [self.rig.note(1, t(1), None), self.rig.note(2, t(5), None, self.r2, t(7))]
        self.assertEqual(self.rig.check([self.r2], notes), ("needs_review", ["gap", "unanswered"]))

    def test_acts_3_and_4_a_stamp_outside_the_request_and_its_acceptance(self) -> None:
        def stamped(at: str) -> tuple[str, list[str]]:
            self.rig.fresh()
            moved = self.rig.receipt("once", at, 1, None, 1)
            return self.rig.check([moved], [self.rig.note(1, t(15), None, moved, t(17))])
        self.assertEqual(stamped(t(2)), ("needs_review", ["time"]))    # act 3: earlier than the request
        self.assertEqual(stamped(t(40)), ("needs_review", ["time"]))   # act 4: later than the acceptance
        # Two clocks on two machines: a stamp within the allowance on either side is not a mark.
        self.assertEqual(stamped(t(10)), ("effects_confirmed", []))
        self.assertEqual(stamped(t(22)), ("effects_confirmed", []))
        self.assertEqual(stamped(t(9)), ("needs_review", ["time"]))
        self.assertEqual(stamped(t(23)), ("needs_review", ["time"]))

    def test_a_fresh_stamp_on_an_old_reading_is_marked(self) -> None:
        stale = self.rig.receipt("once", t(16), 1, None, 1, read_at=t(1))
        self.assertEqual(self.rig.check([stale], [self.rig.note(1, t(15), None, stale, t(17))]),
                         ("needs_review", ["time"]))

    def test_act_5_a_code_outside_the_pinned_mapping_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown native outcome"):
            self.rig.receipt("blessed", t(2), 1, None, 1)

    def test_act_6_a_history_signed_again_afterwards(self) -> None:
        clean = self.rig.receipt("once", t(2), 1, None, 1)
        # The request notes are stripped from the file.
        self.assertEqual(self.rig.check([clean], []), ("needs_review", ["unrequested"]))
        self.assertEqual(self.rig.check([clean]), ("needs_review", ["unrequested"]))
        # The request notes are kept: they name a receipt that is no longer there.
        never = self.rig.receipt("never", t(2), 1, None, 1)
        notes = [self.rig.note(1, t(1), None, never, t(3))]
        self.assertEqual(self.rig.check([clean], notes), ("needs_review", ["missing", "unrequested"]))
        # The history is signed again as a receipt without a number.
        plain = self.rig.receipt("once", t(2), None)
        self.assertEqual(self.rig.check([plain], []), ("needs_review", ["unchained"]))

    def test_acts_7_and_8_a_source_changed_before_the_reading_is_not_marked(self) -> None:
        # The observer reports what it read. One reader of one record is one word; the tape does not change that.
        self.assertEqual(self.rig.check([self.r1], [self.rig.note(1, t(1), None, self.r1, t(3))]),
                         ("effects_confirmed", []))


class FileHolderTests(unittest.TestCase):
    """What someone holding the file, and no key, can do to it."""

    def setUp(self) -> None:
        self.rig = Rig()
        self.r1 = self.rig.receipt("once", t(2), 1, None, 1)
        self.n1 = self.rig.note(1, t(1), None, self.r1, t(3))

    def test_removing_a_request_note_leaves_a_gap_in_the_notes(self) -> None:
        unanswered = self.rig.note(2, t(5), digest(self.r1["body"]))
        r2 = self.rig.receipt("once", t(10), 2, digest(self.r1["body"]), 3)
        n3 = self.rig.note(3, t(9), digest(self.r1["body"]), r2, t(11))
        self.assertEqual(self.rig.check([self.r1, r2], [self.n1, unanswered, n3]), ("needs_review", ["unanswered"]))
        self.assertEqual(self.rig.check([self.r1, r2], [self.n1, n3]), ("needs_review", ["note_gap"]))

    def test_cutting_the_end_of_the_file_needs_a_pin_from_outside(self) -> None:
        twice = self.rig.receipt("twice", t(6), 2, digest(self.r1["body"]), 2)
        n2 = self.rig.note(2, t(5), digest(self.r1["body"]), twice, t(7))
        whole = {"format": case.FORMAT, "plan": self.rig.plan, "receipts": [self.r1, twice], "requests": [self.n1, n2]}
        self.assertEqual(self.rig.check([self.r1, twice], [self.n1, n2]), ("needs_review", []))
        # The last receipt and its note are removed together. Nothing inside the file points past its end.
        self.assertEqual(self.rig.check([self.r1], [self.n1]), ("effects_confirmed", []))
        # A snapshot digest kept outside the file shows the cut.
        with self.assertRaisesRegex(ValueError, "snapshot differs"):
            self.rig.check([self.r1], [self.n1], snapshot=digest(whole))

    def test_request_notes_are_numbered_and_linked(self) -> None:
        n2 = self.rig.note(2, t(5), digest(self.r1["body"]))
        self.assertEqual([(n["body"]["seq"], n["body"]["prev"]) for n in (self.n1, n2)],
                         [(1, None), (2, digest(self.n1["body"]))])
        other = Rig()
        twin = {"body": {**n2["body"], "prev": ABSENT}}
        twin["signature"] = case.encode(self.rig.collector_keys["shift-collector"].sign(case.canonical(twin["body"])))
        status, kinds = self.rig.check([self.r1], [self.n1, twin])
        self.assertEqual((status, "note_link" in kinds), ("needs_review", True))
        again = {"body": {**n2["body"], "asked_at": t(6)}}
        again["signature"] = case.encode(self.rig.collector_keys["shift-collector"].sign(case.canonical(again["body"])))
        status, kinds = self.rig.check([self.r1], [self.n1, n2, again])
        self.assertEqual((status, "note_fork" in kinds), ("needs_review", True))
        self.assertNotEqual(other.anchor, self.rig.anchor)

    def test_a_request_note_dated_after_the_review_time_is_marked(self) -> None:
        self.assertEqual(self.rig.check([self.r1], [self.n1], at=t(50)), ("effects_confirmed", []))
        status, kinds = self.rig.check([self.r1], [self.n1], at="2025-12-31T00:00:00Z")
        self.assertEqual(kinds, ["time"])


class TapeRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rig = Rig()
        self.r1 = self.rig.receipt("once", t(2), 1, None, 1)
        self.n1 = self.rig.note(1, t(1), None, self.r1, t(3))
        self.head = digest(self.r1["body"])

    def test_a_receipt_that_answers_another_request_is_marked(self) -> None:
        twice = [self.n1, self.rig.note(1, t(1), None, self.r1, t(4))]  # the same challenge, noted twice
        self.assertEqual(self.rig.check([self.r1], twice), ("needs_review", ["challenge"]))
        self.rig.fresh()
        other = self.rig.receipt("once", t(2), 1, None, 9)
        self.assertEqual(self.rig.check([other], [self.rig.note(1, t(1), None, other, t(3))]),
                         ("needs_review", ["challenge"]))

    def test_a_broken_link(self) -> None:
        stray = self.rig.receipt("once", t(6), 2, ABSENT, 2)
        notes = [self.n1, self.rig.note(2, t(5), self.head, stray, t(7))]
        self.assertEqual(self.rig.check([self.r1, stray], notes), ("needs_review", ["broken_link", "head"]))

    def test_each_fork_rule_fires_alone(self) -> None:
        # Two receipts follow receipt 1 under different numbers: only the shared predecessor shows it.
        r2 = self.rig.receipt("once", t(6), 2, self.head, 2)
        r3 = self.rig.receipt("once", t(8), 3, self.head, 3)
        notes = [self.n1, self.rig.note(2, t(5), self.head, r2, t(7)), self.rig.note(3, t(7), self.head, r3, t(9))]
        self.assertEqual(self.rig.check([self.r1, r2, r3], notes), ("needs_review", ["broken_link", "fork"]))
        # Two receipts carry number 1 and neither follows anything: only the repeated number shows it.
        self.rig.fresh()
        n1 = self.rig.note(1, t(1), None, self.r1, t(3))
        other = self.rig.receipt("never", t(2), 1, None, 2)
        notes = [n1, self.rig.note(2, t(1), None, other, t(3))]
        self.assertEqual(self.rig.check([self.r1, other], notes), ("needs_review", ["fork"]))

    def test_a_new_run_is_always_a_mark(self) -> None:
        # It names the receipt the collector held: a declared restart.
        again = self.rig.receipt("once", t(6), 1, self.head, 2, run="run-b")
        notes = [self.n1, self.rig.note(2, t(5), self.head, again, t(7))]
        self.assertEqual(self.rig.check([self.r1, again], notes), ("needs_review", ["restart"]))
        # It names nothing although the collector held a receipt.
        self.rig.fresh()
        n1 = self.rig.note(1, t(1), None, self.r1, t(3))
        blank = self.rig.receipt("once", t(6), 1, None, 2, run="run-b")
        notes = [n1, self.rig.note(2, t(5), self.head, blank, t(7))]
        self.assertEqual(self.rig.check([self.r1, blank], notes), ("needs_review", ["head", "restart"]))
        # It names a receipt that is not in the file.
        self.rig.fresh()
        lost = self.rig.receipt("once", t(6), 1, ABSENT, 1, run="run-b")
        self.assertEqual(self.rig.check([lost], [self.rig.note(1, t(5), None, lost, t(7))]),
                         ("needs_review", ["broken_link"]))

    def test_the_held_receipt_may_lie_further_back_on_the_tape(self) -> None:
        # Two collectors ask one observer in turn. The second holds nothing; the first then holds receipt 1
        # while the observer is already past receipt 2. Neither is a mark.
        rig = Rig(collectors=("day-collector", "night-collector"))
        r1 = rig.receipt("once", t(2), 1, None, 1)
        r2 = rig.receipt("once", t(6), 2, digest(r1["body"]), 2)
        r3 = rig.receipt("once", t(10), 3, digest(r2["body"]), 3)
        notes = [rig.note(1, t(1), None, r1, t(3), "day-collector"),
                 rig.note(2, t(5), None, r2, t(7), "night-collector"),
                 rig.note(3, t(9), digest(r1["body"]), r3, t(11), "day-collector")]
        self.assertEqual(rig.check([r1, r2, r3], notes), ("effects_confirmed", []))
        self.assertEqual([n["body"]["seq"] for n in notes], [1, 1, 2])

    def test_a_tape_follows_the_observer_key_not_the_observer_name(self) -> None:
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        profile = lambda key: {"observers": {"reader": public(key)}, "witness": "actor", "resources": None,  # noqa: E731
                               "fresh_for_ms": None, "outcomes": {"once": "confirmed"}}
        plan = {"id": "two-readers", "title": "Two effects", "steward": "ops", "rules": case.RULES,
                "profiles": {"a/1": profile(keys[0]), "b/1": profile(keys[1])},
                "effects": [{"id": "a", "title": "a", "profile": "a/1", "subject": {"k": "a"}},
                            {"id": "b", "title": "b", "profile": "b/1", "subject": {"k": "b"}}]}
        bundle, anchor = case.empty(plan), digest(plan)
        for effect, key in zip("ab", keys):
            bundle = case.attest(bundle, anchor, effect, "reader", t(2),
                                 {"subject": {"k": effect}, "outcome": "once", "resource": None, "facts": {},
                                  "outcome_at": t(2), "resource_at": None}, key,
                                 {"seq": 1, "prev": None, "challenge": None, "run": "run-a"})
        report = case.assess(bundle, anchor, t(50))
        self.assertEqual((report["status"], report["tape"], report["receipt_form"]), ("effects_confirmed", [], "numbered"))

    def test_receipts_without_numbers(self) -> None:
        plain = self.rig.receipt("once", t(2), None)
        # Under a plan that names a collector a receipt without a number is a mark.
        self.assertEqual(self.rig.check([plain]), ("needs_review", ["unchained"]))
        # A plan under the current rules that names no collector takes either kind of receipt.
        alone = Rig(collectors=())
        report = case.assess({**case.empty(alone.plan), "receipts": [alone.receipt("once", t(2), None)]}, alone.anchor, t(50))
        self.assertEqual((report["status"], report["tape"], report["receipt_form"]), ("effects_confirmed", [], "unnumbered"))
        r1 = alone.receipt("once", t(2), 1, None, None)
        r3 = alone.receipt("once", t(6), 3, digest(r1["body"]), None)
        self.assertEqual(alone.check([r1, r3]), ("needs_review", ["gap"]))
        self.assertEqual(case.assess(case.empty(alone.plan), alone.anchor, t(50))["receipt_form"], "empty")

    def test_a_plan_without_the_current_rules_is_read_as_before(self) -> None:
        old = Rig(collectors=(), rules=False)
        report = case.assess({**case.empty(old.plan), "receipts": [old.receipt("once", t(2), None)]}, old.anchor, t(50))
        self.assertEqual((report["status"], report["tape"], report["receipt_form"]), ("effects_confirmed", [], "legacy"))
        # The newer shapes cannot ride on such a plan, so a legacy file is never a taped one.
        with self.assertRaisesRegex(ValueError, "needs a plan that carries the current rules"):
            old.receipt("once", t(2), 1, None, None)
        for extra, message in (({"collectors": {"c": public(old.observer_key)}}, "collectors need"),
                               ({"rules": "flight-record/rules-9"}, "unknown rules edition")):
            with self.assertRaisesRegex(ValueError, message):
                case.empty({**old.plan, **extra})
        with self.assertRaisesRegex(ValueError, "declares no witness class"):
            case.empty({**old.plan, "rules": case.RULES})
        # A witness class written by the earlier version keeps the meaning it had: a reply still confirms there.
        caller = {**old.plan, "profiles": {"channel-log/1": {**old.plan["profiles"]["channel-log/1"], "witness": "caller"}}}
        bundle = case.attest(case.empty(caller), digest(caller), "activate", "channel-reader", t(2),
                             {"subject": SUBJECT, "outcome": "once", "resource": None, "facts": {}, "outcome_at": t(2),
                              "resource_at": None}, old.observer_key)
        report = case.assess(bundle, digest(caller), t(50))
        self.assertEqual((report["status"], report["effects"][0]["outcome"]), ("effects_confirmed", "confirmed"))

    def test_request_notes_are_signed_by_a_collector_of_the_plan_and_survive_a_merge(self) -> None:
        bundle = {"format": case.FORMAT, "plan": self.rig.plan, "receipts": [self.r1], "requests": [self.n1]}
        merged = case.merge([{**bundle, "requests": []}, bundle], self.rig.anchor)
        self.assertEqual(len(merged["requests"]), 1)
        self.assertEqual(case.head_of(merged, "activate", "channel-reader"), self.head)
        forged = {"body": {**self.n1["body"], "asked_at": t(0)}, "signature": self.n1["signature"]}
        with self.assertRaisesRegex(ValueError, "invalid collector signature"):
            case.validate({**bundle, "requests": [forged]}, self.rig.anchor)
        stranger = Ed25519PrivateKey.generate()
        with self.assertRaisesRegex(ValueError, "invalid collector signature"):
            case.note_request(case.empty(self.rig.plan), self.rig.anchor, "shift-collector", stranger,
                              {"effect": "activate", "observer": "channel-reader", "challenge": challenge(1),
                               "head": None, "asked_at": t(1)}, None, None)
        with self.assertRaisesRegex(ValueError, "invalid challenge"):
            case.note_request(case.empty(self.rig.plan), self.rig.anchor, "shift-collector",
                              self.rig.collector_keys["shift-collector"],
                              {"effect": "activate", "observer": "channel-reader", "challenge": "\u00e9\u00e8\u00ea\u00eb-0123456789abcdef",
                               "head": None, "asked_at": t(1)}, None, None)


if __name__ == "__main__":
    unittest.main()
