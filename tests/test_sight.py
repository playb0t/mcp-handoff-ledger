"""What a witness can report, the reply-only cap and requirements that are a state at review time."""
from __future__ import annotations

import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case, cli
from flightrecord.codec import digest

T0, T1 = "2026-01-01T00:00:00Z", "2026-01-01T00:00:01Z"
SUBJECT = {"grant": "g-1"}


class SightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.public = case.encode(self.key.public_key().public_bytes_raw())

    def plan(self, profile: case.Doc, **effect: object) -> case.Doc:
        return {"id": "case-1", "title": "One commitment", "steward": "ops", "rules": case.RULES,
                "profiles": {"p/1": {"observers": {"reader": self.public}, **profile}},
                "effects": [{"id": "e", "profile": "p/1", "title": "One effect", "subject": SUBJECT, **effect}]}

    def report(self, plan: case.Doc, outcome: str, resource: str | None = None) -> case.Doc:
        pack, pin = case.empty(plan), digest(plan)
        pack = case.attest(pack, pin, "e", "reader", T0,
                           {"subject": SUBJECT, "outcome": outcome, "resource": resource, "outcome_at": T0,
                            "resource_at": None if resource is None else T0, "facts": {}}, self.key)
        return case.assess(pack, pin, T1)

    def test_blind_lists_what_the_mapping_cannot_reach(self) -> None:
        reply = {"witness": "caller", "resources": None, "fresh_for_ms": None,
                 "outcomes": {"answered": "confirmed", "silent": "pending"}}
        row = case.blind(self.plan(reply))[0]
        self.assertEqual((row["cannot_report"], row["reply_only"]), (["repeated", "ruled_out"], True))
        full = {"witness": "actor", "resources": None, "fresh_for_ms": None,
                "outcomes": {"once": "confirmed", "twice": "repeated", "never": "ruled_out"}}
        self.assertEqual(case.blind(self.plan(full))[0]["cannot_report"], [])

    def test_a_reply_acknowledges_and_does_not_confirm(self) -> None:
        reply = {"witness": "caller", "resources": None, "fresh_for_ms": None,
                 "outcomes": {"answered": "confirmed", "silent": "pending"}}
        report = self.report(self.plan(reply), "answered")
        self.assertEqual((report["status"], report["effects"][0]["outcome"]), ("acknowledged_only", "acknowledged"))
        self.assertIn("its witness cannot report: repeated, ruled_out", cli.summary(report))
        for witness in ("actor", "independent"):
            report = self.report(self.plan({**reply, "witness": witness}), "answered")
            self.assertEqual(report["status"], "effects_confirmed")

    def test_a_state_requirement_follows_the_fresh_resource_reading(self) -> None:
        upstream = {"witness": "independent", "fresh_for_ms": 60000,
                    "outcomes": {"end_recorded": "confirmed", "unresolved": "unknown"},
                    "resources": {"rejected": "matches", "accepted": "different", "unavailable": "unknown"}}
        plan = self.plan(upstream, requires="state")
        for native, outcome, status in (("accepted", "ruled_out", "needs_review"),
                                        ("rejected", "confirmed", "effects_confirmed"),
                                        ("unavailable", "unknown", "open")):
            report = self.report(plan, "unresolved", native)
            self.assertEqual((report["effects"][0]["outcome"], report["status"]), (outcome, status))
        # The same reading under an occurrence requirement leaves the case open, as in version 0.3.
        report = self.report(self.plan(upstream), "unresolved", "accepted")
        self.assertEqual((report["effects"][0]["resource"], report["status"]), ("different", "open"))

    def test_a_state_requirement_needs_a_resource_dimension(self) -> None:
        flat = {"witness": "actor", "resources": None, "fresh_for_ms": None, "outcomes": {"once": "confirmed"}}
        with self.assertRaisesRegex(ValueError, "state requirement"):
            case.empty(self.plan(flat, requires="state"))
        with self.assertRaisesRegex(ValueError, "invalid effect requirement"):
            case.empty(self.plan(flat, requires="forever"))

    def test_a_new_plan_declares_its_witness_and_an_old_one_still_reads(self) -> None:
        old = {"resources": None, "fresh_for_ms": None, "outcomes": {"once": "confirmed"}}
        with self.assertRaisesRegex(ValueError, "profile p/1 declares no witness class"):
            case.declared(self.plan(old))
        self.assertEqual(case.declared(self.plan({**old, "witness": "actor"}))["id"], "case-1")
        earlier = {key: value for key, value in self.plan(old).items() if key != "rules"}
        with self.assertRaisesRegex(ValueError, "a new plan carries"):
            case.declared(earlier)
        report = self.report(earlier, "once")
        self.assertEqual((report["status"], report["receipt_form"], report["blind"][0]["witness"]),
                         ("effects_confirmed", "legacy", "undeclared"))


if __name__ == "__main__":
    unittest.main()
