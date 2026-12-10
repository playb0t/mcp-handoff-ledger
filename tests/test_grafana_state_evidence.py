"""Regression for a Grafana-style handoff when history coverage is lost."""
from __future__ import annotations

import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case
from flightrecord.codec import digest

FIRST = "2026-01-01T10:00:00Z"
COVERED = "2026-01-01T10:00:01Z"
GAP_READ = "2026-01-01T10:00:02Z"
GAP_RECEIPT = "2026-01-01T10:00:03Z"
SCOPE = {"dashboard": "local-1", "intent": "save-one-panel"}


class GrafanaStateEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        public = case.encode(self.key.public_key().public_bytes_raw())
        self.plan = {"id": "panel-handoff", "title": "Handoff after a lost response", "steward": "lab",
                     "rules": case.RULES, "effects": [
                         {"id": "panel", "title": "Panel was written", "profile": "panel", "subject": SCOPE},
                         {"id": "history", "title": "History coverage is known", "profile": "history",
                          "subject": SCOPE, "requires": "state"},
                     ], "profiles": {
                         "panel": {"witness": "independent", "observers": {"reader": public},
                                   "outcomes": {"seen": "confirmed"}, "resources": None, "fresh_for_ms": None},
                         "history": {"witness": "independent", "observers": {"reader": public},
                                     "outcomes": {"checked": "confirmed", "unresolved": "unknown"},
                                     "resources": {"visible": "matches", "missing": "unknown", "other": "different"},
                                     "fresh_for_ms": 60000},
                     }}
        self.anchor = digest(self.plan)
        self.initial = self.sign(case.empty(self.plan), "panel", "seen", FIRST, FIRST, None, None)

    def sign(self, bundle: case.Doc, effect: str, outcome: str, at: str, outcome_at: str,
             resource: str | None, resource_at: str | None) -> case.Doc:
        return case.attest(bundle, self.anchor, effect, "reader", at,
                           dict(subject=SCOPE, outcome=outcome, outcome_at=outcome_at,
                                resource=resource, resource_at=resource_at, facts={}), self.key)

    def test_late_gap_uses_the_resource_receipt_for_the_state_outcome(self) -> None:
        before = self.sign(self.initial, "history", "checked", COVERED, COVERED, "visible", COVERED)
        self.assertEqual(case.assess(before, self.anchor, COVERED)["status"], "effects_confirmed")
        after = self.sign(before, "history", "unresolved", GAP_RECEIPT, GAP_RECEIPT, "missing", GAP_READ)
        report = case.assess(after, self.anchor, GAP_RECEIPT)
        panel, history = report["effects"]
        self.assertEqual((report["status"], panel["outcome"], history["outcome"]), ("open", "confirmed", "unknown"))
        self.assertEqual(panel["outcome_evidence"], [digest(self.initial["receipts"][0]["body"])])
        self.assertEqual(history["outcome_evidence"], [digest(after["receipts"][-1]["body"])])
        self.assertEqual(history["outcome_as_of"], GAP_READ)

    def test_conflicting_state_keeps_both_current_sources(self) -> None:
        pack = self.sign(self.initial, "history", "checked", COVERED, FIRST, "visible", COVERED)
        pack = self.sign(pack, "history", "unresolved", GAP_RECEIPT, GAP_RECEIPT, "other", COVERED)
        history = case.assess(pack, self.anchor, GAP_RECEIPT)["effects"][1]
        self.assertEqual(history["outcome"], "conflict")
        self.assertEqual(history["outcome_as_of"], COVERED)
        self.assertEqual(history["outcome_evidence"], sorted(digest(r["body"]) for r in pack["receipts"][1:]))

    def test_state_with_no_read_or_an_expired_read(self) -> None:
        missing = case.assess(self.initial, self.anchor, FIRST)["effects"][1]
        self.assertEqual((missing["outcome_evidence"], missing["outcome_as_of"]), ([], None))
        pack = self.sign(self.initial, "history", "checked", COVERED, FIRST, "visible", COVERED)
        expired = case.assess(pack, self.anchor, "2026-01-01T10:01:02Z")["effects"][1]
        self.assertEqual((expired["outcome"], expired["resource_reason"]), ("unknown", "expired_observation"))
        self.assertEqual(expired["outcome_as_of"], COVERED)
        self.assertEqual(expired["outcome_evidence"], [digest(pack["receipts"][-1]["body"])])
