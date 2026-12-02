from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "recorder-v0.1"))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator

from client_a import read
from flightrecord import case
from flightrecord.codec import digest
from import_recorder import project

EXAMPLES = ROOT / "spec" / "examples"


class RecorderCompatibilityTests(unittest.TestCase):
    def test_bundled_examples_match_schema_and_anchors(self) -> None:
        schema = read(ROOT / "flightrecord/case.schema.json")
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        pins = read(ROOT / "flightrecord/samples/pins.json")
        for window, pin in pins.items():
            bundle = read(ROOT / "flightrecord/samples" / (window + ".json"))
            validator.validate(bundle)
            result = case.assess(bundle, pin["anchor"], pin["at"], pin["snapshot"])
            self.assertEqual(result["status"], "effects_confirmed" if window.startswith("after") else "open")

    def test_legacy_replay_is_pinned_before_projection(self) -> None:
        key = Ed25519PrivateKey.generate()
        intent = read(EXAMPLES / "intent.json")
        profile = read(EXAMPLES / "profile.json")
        for filename, outcome in (("race-17-18.json", "confirmed"), ("unknown.json", "unknown")):
            record = read(EXAMPLES / filename)
            head = record["chain"][-1]["entry_hash"]
            bundle = project(record, intent, profile, key, head, "operator", at="2026-12-01T08:01:00Z")
            at = max(r["body"]["at"] for r in bundle["receipts"])
            result = case.assess(bundle, digest(bundle["plan"]), at)
            self.assertEqual(result["effects"][0]["outcome"], outcome)
            self.assertEqual(bundle["receipts"][-1]["body"]["facts"]["native_head"], head)
            with self.assertRaises(ValueError):
                project(record, intent, profile, key, "sha256:" + "0"*64, "operator")
