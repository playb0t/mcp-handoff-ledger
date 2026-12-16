"""A ruled-out effect needs signed coverage for its specific query window."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator

from flightrecord import case, cli
from flightrecord.codec import digest

EARLIER = "2026-01-01T09:59:00Z"
START = "2026-01-01T10:00:00Z"
INNER = "2026-01-01T10:00:01Z"
END = "2026-01-01T10:01:00Z"
LATER = "2026-01-01T10:01:01Z"
READ = "2026-01-01T10:02:00Z"
RESPONSE = "a5" * 32


class HistoryAbsenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.subject = {"request_binding": digest({"query": "service=orders"}), "start": START, "end": END}
        self.plan = {
            "id": "read-history",
            "title": "Check for errors in one window",
            "steward": "operator",
            "rules": case.RULES,
            "effects": [{
                "id": "error",
                "title": "An error occurred",
                "profile": "reader",
                "subject": self.subject,
                "requires": "history-absence-v1",
            }],
            "profiles": {"reader": {
                "witness": "independent",
                "observers": {"reader": case.encode(self.key.public_key().public_bytes_raw())},
                "outcomes": {"seen": "confirmed", "absent": "ruled_out", "unresolved": "unknown"},
                "resources": None,
                "fresh_for_ms": None,
            }},
        }

    def coverage(self, **changes: object) -> case.Doc:
        return {
            "from_at": START, "through_at": END, "checked_at": READ,
            "status": "complete", "reason": "source coverage attested",
            "intervals": [{"start": START, "end": END}], "truncated": False,
            **changes,
        }

    def sign(self, outcome: str, coverage: case.Doc | None = None, *, facts: case.Doc | None = None) -> case.Doc:
        observation = {
            "subject": self.subject, "outcome": outcome, "outcome_at": READ,
            "resource": None, "resource_at": None, "facts": facts or {},
        }
        if coverage is not None:
            observation["history_coverage"] = coverage
        return case.attest(
            case.empty(self.plan), digest(self.plan), "error", "reader", READ, observation, self.key,
        )

    def test_unproven_absence_is_rejected(self) -> None:
        for label, coverage in (
            ("missing evidence", None),
            ("truncated but claimed full", self.coverage(truncated=True)),
            ("status says incomplete", self.coverage(status="incomplete")),
            ("declared for a wider window", self.coverage(from_at=EARLIER, through_at=LATER)),
            ("missing first second", self.coverage(intervals=[{"start": INNER, "end": END}])),
            ("shifted window", self.coverage(from_at=INNER, through_at=LATER,
                                             intervals=[{"start": INNER, "end": LATER}])),
        ):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "complete coverage of the bound window"):
                self.sign("absent", coverage)

    def test_interval_outside_the_window_is_rejected(self) -> None:
        for interval in ({"start": EARLIER, "end": END}, {"start": START, "end": LATER}, {"start": END, "end": START}):
            with self.subTest(interval=interval), self.assertRaisesRegex(ValueError, "interval outside its window"):
                self.sign("unresolved", self.coverage(intervals=[interval]))

    def test_plan_needs_a_real_window_and_a_witness_of_the_record(self) -> None:
        self.subject["end"] = self.subject["start"]
        with self.assertRaisesRegex(ValueError, "invalid history-absence subject"):
            case.empty(self.plan)
        self.subject["end"] = END
        self.plan["profiles"]["reader"]["witness"] = "caller"
        with self.assertRaisesRegex(ValueError, "witness capable of observing history"):
            case.empty(self.plan)

    def test_a_gap_seen_by_one_of_two_readers_withdraws_absence(self) -> None:
        other = Ed25519PrivateKey.generate()
        self.plan["profiles"]["reader"]["observers"]["second"] = case.encode(other.public_key().public_bytes_raw())
        bundle = case.attest(self.sign("absent", self.coverage()), digest(self.plan), "error", "second", READ, {
            "subject": self.subject, "outcome": "unresolved", "outcome_at": READ, "facts": {},
            "resource": None, "resource_at": None,
            "history_coverage": self.coverage(status="incomplete", intervals=[], truncated=True),
        }, other)
        row, = case.assess(bundle, digest(self.plan), READ, digest(bundle))["effects"]
        self.assertEqual(row["outcome"], "unknown")
        self.assertIs(row["coverage_admits_absence"], False)

    def test_review_differentiates_gap_and_adjacent_complete_intervals(self) -> None:
        fixtures = (
            (self.sign("unresolved", self.coverage(status="incomplete", intervals=[], truncated=True)), "unknown", False),
            (self.sign("absent", self.coverage(intervals=[
                {"start": INNER, "end": END}, {"start": START, "end": INNER},
            ]), facts={"response_sha256": RESPONSE}), "ruled_out", True),
        )
        schema = Path(case.__file__).with_name("case.schema.json")
        validator = Draft202012Validator(json.loads(schema.read_bytes()))
        for bundle, outcome, allowed in fixtures:
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as folder:
                validator.validate(bundle)
                path = Path(folder) / "case.json"
                path.write_text(json.dumps(bundle), encoding="utf-8")
                output = io.StringIO()
                with redirect_stdout(output):
                    status = cli.main(["review", str(path), "--anchor", digest(self.plan),
                                       "--snapshot", digest(bundle), "--at", READ, "--json"])
                self.assertEqual(status, 0)
                report = json.loads(output.getvalue())
                self.assertTrue(report["snapshot_pinned"])
                row, = report["effects"]
                self.assertEqual(row["outcome"], outcome)
                self.assertEqual(row["history_absence_subject"], self.subject)
                self.assertIs(row["coverage_admits_absence"], allowed)
                self.assertEqual(row["history_absence_response_digests"], [RESPONSE] if allowed else [])

    def test_later_gap_removes_current_absence_without_erasing_receipt(self) -> None:
        first = self.sign("absent", self.coverage(), facts={"response_sha256": RESPONSE})
        after = "2026-01-01T10:02:01Z"
        gap = self.coverage(checked_at=after, status="incomplete", intervals=[], truncated=True)
        latest = case.attest(first, digest(self.plan), "error", "reader", after, {
            "subject": self.subject, "outcome": "unresolved", "outcome_at": after, "facts": {},
            "resource": None, "resource_at": None, "history_coverage": gap,
        }, self.key)
        before, = case.assess(latest, digest(self.plan), READ, digest(latest))["effects"]
        current, = case.assess(latest, digest(self.plan), after, digest(latest))["effects"]
        self.assertEqual(before["outcome"], "ruled_out")
        self.assertEqual(current["outcome"], "unknown")
        self.assertIs(current["coverage_admits_absence"], False)
        self.assertEqual(current["history_absence_response_digests"], [])
        self.assertEqual(current["outcome_evidence"], [digest(latest["receipts"][1]["body"])])
        self.assertIn(digest(first["receipts"][0]["body"]), current["evidence"])
        self.assertEqual(latest["receipts"][0], first["receipts"][0])

    def test_unresolved_receipt_requires_coverage_even_after_proven_absence(self) -> None:
        previous = self.sign("absent", self.coverage())
        at = "2026-01-01T10:02:02Z"
        observation = {
            "subject": self.subject, "outcome": "unresolved", "outcome_at": at,
            "resource": None, "resource_at": None, "facts": {},
        }
        with self.assertRaisesRegex(ValueError, "history coverage required for a non-positive observation"):
            case.attest(previous, digest(self.plan), "error", "reader", at, observation, self.key)

    def test_positive_occurrence_may_omit_coverage(self) -> None:
        bundle = self.sign("seen")
        report = case.assess(bundle, digest(self.plan), READ, digest(bundle))
        effect, = report["effects"]
        self.assertEqual(effect["outcome"], "confirmed")
        self.assertIs(effect["coverage_admits_absence"], False)

    def test_coverage_flag_is_separate_from_the_outcome(self) -> None:
        self.plan["profiles"]["reader"]["outcomes"] |= {"twice": "repeated", "waiting": "pending"}
        for native, coverage, outcome, admits in (
            ("seen", self.coverage(), "confirmed", True),
            ("twice", None, "repeated", False),
            ("twice", self.coverage(), "repeated", True),
            ("waiting", self.coverage(), "pending", True),
            ("waiting", self.coverage(truncated=True), "pending", False),
        ):
            with self.subTest(native=native, admits=admits):
                bundle = self.sign(native, coverage)
                row, = case.assess(bundle, digest(self.plan), READ, digest(bundle))["effects"]
                self.assertEqual(row["outcome"], outcome)
                self.assertIs(row["coverage_admits_absence"], admits)

    def test_unknown_requirement_still_fails_closed(self) -> None:
        self.plan["effects"][0]["requires"] = "history-absence-future"
        with self.assertRaisesRegex(ValueError, "invalid effect requirement"):
            case.empty(self.plan)

    def test_ordinary_occurrence_keeps_legacy_negative_outcome(self) -> None:
        self.plan["effects"][0].pop("requires")
        bundle = self.sign("absent")
        row, = case.assess(bundle, digest(self.plan), READ, digest(bundle))["effects"]
        self.assertEqual(row["outcome"], "ruled_out")
        self.assertNotIn("coverage_admits_absence", row)


if __name__ == "__main__":
    unittest.main()
