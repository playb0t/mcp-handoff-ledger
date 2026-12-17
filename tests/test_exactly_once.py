"""Repeated occurrences, the declared witness class and the bridge example."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case, cli
from flightrecord.codec import digest, read

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))

import bridge_retry  # noqa: E402

T0, T1, T2, T3 = (f"2026-01-01T00:00:0{n}Z" for n in range(4))
SUBJECT = {"order": "7"}


class RepeatedOccurrenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.public = case.encode(self.key.public_key().public_bytes_raw())

    def plan(self, **profile: object) -> case.Doc:
        return {"id": "delivery-7", "title": "Deliver order", "steward": "ops",
                "profiles": {"ledger/1": {"observers": {"issuer": self.public}, "resources": None, "fresh_for_ms": None,
                                          "outcomes": {"once": "confirmed", "twice": "repeated", "never": "ruled_out",
                                                       "none": "unknown"}, **profile}},
                "effects": [{"id": "delivery", "profile": "ledger/1", "title": "Deliver once", "subject": SUBJECT}]}

    def bundle(self, plan: case.Doc, *observations: tuple[str, str]) -> tuple[case.Doc, str]:
        pack, pin = case.empty(plan), digest(plan)
        for outcome, at in observations:
            pack = case.attest(pack, pin, "delivery", "issuer", at,
                               {"subject": SUBJECT, "outcome": outcome, "resource": None, "outcome_at": at,
                                "resource_at": None, "facts": {}}, self.key)
        return pack, pin

    def test_repeat_is_named_and_needs_review(self) -> None:
        pack, pin = self.bundle(self.plan(), ("once", T0), ("twice", T1))
        report = case.assess(pack, pin, T2)
        row = report["effects"][0]
        self.assertEqual((report["status"], row["outcome"]), ("needs_review", "repeated"))
        self.assertEqual(row["outcome_evidence"], [digest(pack["receipts"][1]["body"])])
        self.assertEqual(row["outcome_as_of"], T1)

    def test_repeat_is_invisible_before_its_receipt(self) -> None:
        pack, pin = self.bundle(self.plan(), ("once", T0), ("twice", T2))
        report = case.assess(pack, pin, T1)
        self.assertEqual((report["status"], report["effects"][0]["outcome"]), ("effects_confirmed", "confirmed"))

    def test_repeat_against_a_definitive_negative_is_a_conflict(self) -> None:
        pack, pin = self.bundle(self.plan(), ("twice", T0), ("never", T1))
        report = case.assess(pack, pin, T2)
        self.assertEqual((report["status"], report["effects"][0]["outcome"]), ("needs_review", "conflict"))
        self.assertEqual(report["effects"][0]["outcome_evidence"], sorted(digest(r["body"]) for r in pack["receipts"]))

    def test_witness_class_is_declared_or_reported_as_undeclared(self) -> None:
        pack, pin = self.bundle(self.plan(witness="caller"), ("once", T0))
        report = case.assess(pack, pin, T1)
        self.assertEqual(report["effects"][0]["witness"], "caller")
        self.assertIn("witness: caller", cli.summary(report))
        pack, pin = self.bundle(self.plan(), ("once", T0))
        report = case.assess(pack, pin, T1)
        self.assertEqual(report["effects"][0]["witness"], "undeclared")
        self.assertNotIn("witness", cli.summary(report))
        for bad in ("auditor", 1, None):
            with self.assertRaisesRegex(ValueError, "invalid witness class"):
                case.empty(self.plan(witness=bad))

    def test_bundled_samples_keep_their_verdicts(self) -> None:
        samples = Path(cli.__file__).parent / "samples"
        pins = read(samples / "pins.json")
        expected = {"before": ("open", ["confirmed", "unknown"]), "after": ("effects_confirmed", ["confirmed", "confirmed"])}
        for window, (status, outcomes) in expected.items():
            # The pair written by 0.3.0 declares no witness class; the pair written today declares one.
            for name, witness in ((window + "-0.3", "undeclared"), (window, "actor")):
                report = case.assess(read(samples / f"{name}.json"), pins[name]["anchor"], pins[name]["at"],
                                     pins[name]["snapshot"])
                self.assertEqual((report["status"], [row["outcome"] for row in report["effects"]]), (status, outcomes))
                self.assertEqual({row["witness"] for row in report["effects"]}, {witness})


class BridgeExampleTests(unittest.TestCase):
    def test_a_turn_log_exposes_the_repeat_and_a_lone_caller_cannot(self) -> None:
        for keep, turns in ((False, 2), (True, 1)):
            results = bridge_retry.run(keep)
            self.assertEqual(results.pop("turns the bridge really ran"), [{"count": turns}])
            for label, reports in results.items():
                self.assertEqual([r["status"] for r in reports], bridge_retry.EXPECTED[(keep, label)])
        rerun = bridge_retry.run(False)
        turn = {label: next(row for row in reports[-1]["effects"] if row["id"] == "turn")
                for label, reports in rerun.items() if label != "turns the bridge really ran"}
        self.assertEqual((turn["bridge keeps a turn log"]["outcome"], turn["bridge keeps a turn log"]["witness"]),
                         ("repeated", "actor"))
        self.assertEqual((turn["caller is the only witness"]["outcome"], turn["caller is the only witness"]["witness"]),
                         ("acknowledged", "caller"))


if __name__ == "__main__":
    unittest.main()
