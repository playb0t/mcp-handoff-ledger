"""Grafana-style late history gaps on a previously pinned one-effect handoff."""
from __future__ import annotations

import copy
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator

from flightrecord import case, cli, provider, queue
from flightrecord.codec import digest

T0, T1, T2, T3 = (f"2026-01-01T10:00:0{i}Z" for i in range(4))
SUBJECT = {"dashboard": "local-1", "intent": "save-one-panel"}


class GrafanaHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.keys = {name: Ed25519PrivateKey.generate() for name in ("reader", "other")}
        self.plan = {"id": "panel-handoff", "title": "Handoff after a lost response", "steward": "lab",
                     "rules": case.RULES,
                     "effects": [{"id": "panel", "title": "The panel was written", "profile": "dashboard",
                                  "subject": SUBJECT}],
                     "profiles": {"dashboard": {
                         "witness": "independent",
                         "observers": {name: case.encode(key.public_key().public_bytes_raw())
                                       for name, key in self.keys.items()},
                         "outcomes": {"seen": "confirmed", "unresolved": "unknown", "many": "repeated"},
                         "resources": None, "fresh_for_ms": None,
                     }}}
        self.anchor = digest(self.plan)
        self.initial = self.sign(case.empty(self.plan), "seen", T0, facts={"panel": "1"})

    @staticmethod
    def coverage(checked_at: str = T2, status: str = "incomplete", from_at: str = T0) -> case.Doc:
        return {"from_at": from_at, "through_at": T1, "checked_at": checked_at, "status": status,
                "reason": "receiver history reread"}

    def sign(self, pack: case.Doc, outcome: str, at: str, *, observer: str = "reader",
             coverage: case.Doc | None = None, facts: case.Doc | None = None) -> case.Doc:
        observation = dict(subject=SUBJECT, outcome=outcome, outcome_at=at,
                           resource=None, resource_at=None, facts=facts or {})
        if coverage is not None:
            observation["history_coverage"] = coverage
        return case.attest(pack, self.anchor, "panel", observer, at, observation, self.keys[observer])

    def test_late_gap_keeps_the_first_write_and_blocks_complete_review(self) -> None:
        after = self.sign(self.initial, "unresolved", T2, coverage=self.coverage())
        self.assertEqual(after["plan"], self.initial["plan"])
        self.assertEqual(after["receipts"][0], self.initial["receipts"][0])

        before_cut = case.assess(after, self.anchor, T1)
        self.assertEqual(before_cut["status"], "effects_confirmed")
        self.assertNotIn("history_gaps", before_cut)

        report = case.assess(after, self.anchor, T2, digest(after))
        self.assertEqual((report["status"], report["effects"][0]["outcome"]), ("open", "confirmed"))
        self.assertEqual(report["effects"][0]["outcome_evidence"], [digest(self.initial["receipts"][0]["body"])])
        self.assertEqual(report["tape"], [])
        gap, = report["history_gaps"]
        self.assertEqual((gap["effect"], gap["observer"], gap["from_at"], gap["through_at"], gap["checked_at"]),
                         ("panel", "reader", T0, T1, T2))
        self.assertEqual(gap["evidence"], digest(after["receipts"][-1]["body"]))
        self.assertIn("history gap  panel", cli.summary(report))

        with tempfile.TemporaryDirectory() as tmp:
            filename = Path(tmp) / "case.json"
            filename.write_text(json.dumps(after), encoding="utf-8")
            output = io.StringIO()
            with redirect_stdout(output):
                status = cli.main(["review", str(filename), "--anchor", self.anchor, "--snapshot", digest(after),
                                   "--at", T2, "--require-complete", "--json"])
            self.assertEqual(status, 3)
            self.assertEqual(json.loads(output.getvalue())["history_gaps"], [gap])

    def test_queue_keeps_the_late_gap_through_import_and_escapes_its_reason(self) -> None:
        coverage = {**self.coverage(), "reason": "history missed <b>the tail</b>"}
        late = self.sign(self.initial, "unresolved", T2, coverage=coverage)
        with tempfile.TemporaryDirectory() as tmp:
            with queue.connection(Path(tmp) / "queue.sqlite", writing=True) as db:
                queue.ingest(db, self.initial, self.anchor, digest(self.initial))
                self.assertEqual(queue.listing(db, T1, None)[0]["status"], "effects_confirmed")
                queue.ingest(db, late, self.anchor, digest(late))
                reports = queue.listing(db, T2, None)
                report, = reports
                self.assertEqual((report["revision"], report["status"]), (2, "open"))
                self.assertEqual(report["effects"][0]["outcome"], "confirmed")
                self.assertEqual(report["history_gaps"][0]["evidence"], digest(late["receipts"][-1]["body"]))
                html = queue.render(reports, T2).decode()
                self.assertIn("History gap for panel", html)
                self.assertIn("history missed &lt;b&gt;the tail&lt;/b&gt;", html)
                self.assertNotIn("<b>the tail</b>", html)

    def test_resolution_requires_a_later_check_from_the_same_observer_and_interval(self) -> None:
        gap = self.sign(self.initial, "unresolved", T2, coverage=self.coverage())
        tied = self.sign(gap, "unresolved", T3, coverage=self.coverage(T2, "complete"))
        different_source = self.sign(tied, "unresolved", T3, observer="other", coverage=self.coverage(T3, "complete"))
        different_window = self.sign(different_source, "unresolved", T3,
                                     coverage=self.coverage(T3, "complete", T1))
        self.assertEqual(case.assess(different_window, self.anchor, T3)["status"], "open")
        recovered = self.sign(different_window, "unresolved", T3, coverage=self.coverage(T3, "complete"))
        report = case.assess(recovered, self.anchor, T3)
        self.assertEqual(report["status"], "effects_confirmed")
        self.assertNotIn("history_gaps", report)

    def test_a_known_repeat_still_requires_review(self) -> None:
        pack = self.sign(self.initial, "many", T1, facts={"panels": "1,2"})
        pack = self.sign(pack, "unresolved", T2, coverage=self.coverage())
        report = case.assess(pack, self.anchor, T2)
        self.assertEqual((report["status"], report["effects"][0]["outcome"]), ("needs_review", "repeated"))
        self.assertEqual(len(report["history_gaps"]), 1)

    def test_old_facts_continue_to_be_opaque(self) -> None:
        pack = self.sign(self.initial, "unresolved", T2, facts={"history_coverage": "incomplete"})
        report = case.assess(pack, self.anchor, T2)
        self.assertEqual(report["status"], "effects_confirmed")
        self.assertNotIn("history_gaps", report)

    def test_numbered_receipts_preserve_the_tape_and_validate_the_extension(self) -> None:
        observation = dict(subject=SUBJECT, outcome="unresolved", outcome_at=T2,
                           resource=None, resource_at=None, facts={}, history_coverage=self.coverage())
        pack = case.attest(case.empty(self.plan), self.anchor, "panel", "reader", T2, observation,
                           self.keys["reader"], dict(seq=1, prev=None, challenge=None, run="run-1"))
        schema = json.loads(Path(case.__file__).with_name("case.schema.json").read_bytes())
        validator = Draft202012Validator(schema)
        validator.validate(self.initial)
        validator.validate(pack)
        validator.validate(self.sign(self.initial, "unresolved", T2, coverage=self.coverage()))
        self.assertEqual(case.assess(pack, self.anchor, T2)["tape"], [])
        modified = copy.deepcopy(pack)
        modified["receipts"][0]["body"]["history_coverage"]["status"] = "complete"
        with self.assertRaisesRegex(ValueError, "signature"):
            case.validate(modified, self.anchor)

    def test_invalid_interval_or_check_after_receipt_is_rejected(self) -> None:
        for coverage in ({**self.coverage(), "from_at": T3}, self.coverage(T3)):
            with self.subTest(coverage=coverage), self.assertRaisesRegex(ValueError, "history coverage time"):
                self.sign(self.initial, "unresolved", T2, coverage=coverage)

    def test_caller_only_or_legacy_plans_cannot_assert_coverage(self) -> None:
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                plan = copy.deepcopy(self.plan)
                if legacy:
                    del plan["rules"]
                else:
                    plan["profiles"]["dashboard"]["witness"] = "caller"
                self.anchor = digest(plan)
                with self.assertRaisesRegex(ValueError, "history coverage needs"):
                    self.sign(case.empty(plan), "unresolved", T2, coverage=self.coverage())

    def test_reader_can_supply_coverage_without_changing_the_plan(self) -> None:
        source = {"outcome": "unresolved", "outcome_at": T2, "history_coverage": self.coverage()}
        child = [sys.executable, "-c", f"print({json.dumps(json.dumps(source))})"]
        observation = provider.read_command(child, SUBJECT)
        self.assertEqual(observation["history_coverage"], self.coverage())
        pack = case.attest(self.initial, self.anchor, "panel", "reader", T2, observation, self.keys["reader"])
        self.assertEqual(case.assess(pack, self.anchor, T2)["status"], "open")
