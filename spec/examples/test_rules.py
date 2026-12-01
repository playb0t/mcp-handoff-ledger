"""Regression checks for the published recorder profile; no transport or simulator."""
from __future__ import annotations

import unittest
from copy import deepcopy
from typing import Any

from cryptography.exceptions import InvalidSignature
from jsonschema import ValidationError

import check_examples as fr

Doc = dict[str, Any]


def seal(entry: Doc) -> None:
    entry["entry_hash"] = fr.digest({k: v for k, v in entry.items() if k != "entry_hash"})


class RecorderRules(unittest.TestCase):
    def setUp(self) -> None:
        self.seed = fr.load("intent.json")
        self.profile = fr.load("profile.json")
        self.race = fr.load("race-17-18.json")
        self.unknown = fr.load("unknown.json")

    def prefix(self, last: int) -> Doc:
        return {**self.race, "chain": deepcopy(self.race["chain"][:last + 1])}

    def replay(self, record: Doc) -> list[Doc]:
        return fr.verify_journal(record, self.seed, self.profile)

    def test_published_vectors_and_open_prefix(self) -> None:
        self.assertEqual(self.replay(self.seed), [])
        self.assertEqual([x["current_resource"] for x in self.replay(self.race)], ["CONFIRMED_OWN", "FOREIGN"])
        self.assertEqual(self.replay(self.unknown)[0]["original_operation"], "unknown")
        self.assertEqual(self.replay(self.prefix(4))[-1]["seq"], 3)  # Only the refusal has arrived.

    def test_same_evidence_different_choices(self) -> None:
        record = self.prefix(3)
        decision = record["chain"][-1]
        expected = self.replay(record)
        self.assertEqual(decision["body"]["next_action"]["kind"], "send_conditional_cancel")
        for kind in ("observe_session", "read_again", "await_human_review"):
            with self.subTest(kind=kind):
                decision["body"]["next_action"] = {"kind": kind}
                seal(decision)
                self.assertEqual(self.replay(record), expected)
                self.assertEqual(record["chain"][:3], self.race["chain"][:3])
                self.assertNotIn("RESOLUTION", [entry["type"] for entry in record["chain"]])

    def test_observation_with_read_permission_only(self) -> None:
        record = self.prefix(3)
        entry = record["chain"][-1]
        self.profile["client_b_authorization"]["permissions"].remove("cancel_own_if_current")
        entry["body"]["profile_digest"] = fr.digest(self.profile)
        seal(entry)
        with self.assertRaisesRegex(ValueError, "cancel permission"):
            self.replay(record)
        entry["body"]["next_action"] = {"kind": "observe_session"}
        seal(entry)
        self.assertEqual(self.replay(record)[0]["current_resource"], "CONFIRMED_OWN")

    def test_unknown_and_foreign_disallow_intervention(self) -> None:
        for record in (self.unknown, self.prefix(7)):
            for kind in ("send_conditional_cancel", "observe_session"):
                with self.subTest(case=record["chain"][-1]["seq"], kind=kind):
                    entry = record["chain"][-1]
                    entry["body"]["next_action"] = (self.race["chain"][3]["body"]["next_action"]
                                                     if kind == "send_conditional_cancel" else {"kind": kind})
                    seal(entry)
                    with self.assertRaisesRegex(ValueError, "verified active own"):
                        self.replay(record)

    def test_shape_and_each_clock_and_evidence_link(self) -> None:
        for field in ("original_operation", "current_resource"):
            for name in ("as_of", "time_basis", "evidence_ref"):
                with self.subTest(field=field, name=name):
                    record = self.prefix(3)
                    entry = record["chain"][-1]
                    del entry["body"][field][name]
                    seal(entry)
                    with self.assertRaises(ValidationError):
                        self.replay(record)
        for field, name, value in (("current_resource", "as_of", "2026-12-01T07:59:59.915Z"),
                                    ("original_operation", "time_basis", "collector_receive"),
                                    ("current_resource", "evidence_ref", self.race["chain"][2]["entry_hash"])):
            with self.subTest(field=field, name=name):
                record = self.prefix(3)
                entry = record["chain"][-1]
                entry["body"][field][name] = value
                seal(entry)
                with self.assertRaises(ValueError):
                    self.replay(record)

    def test_post_refusal_needs_both_followup_reads(self) -> None:
        # History is available after entry 5. Try to name the current occupant prematurely.
        for wrong in (4, 1):  # signed refusal; authentic but superseded channel snapshot
            with self.subTest(wrong=wrong):
                record = self.prefix(5)
                new = deepcopy(self.race["chain"][7])
                source = record["chain"][wrong]
                new.update(seq=6, prev_hash=record["chain"][-1]["entry_hash"])
                new["body"]["current_resource"].update(evidence_ref=source["entry_hash"],
                                                       as_of=fr.payload(source)["observed_at"])
                new["body"]["evidence_refs"] = [record["chain"][5]["entry_hash"], source["entry_hash"]]
                seal(new)
                record["chain"].append(new)
                with self.assertRaisesRegex(ValueError, "not a state observation|new read after the command"):
                    self.replay(record)
        record = self.prefix(7)
        decision = record["chain"][-1]
        decision["body"]["original_operation"] = deepcopy(self.race["chain"][3]["body"]["original_operation"])
        decision["body"]["evidence_refs"].append(record["chain"][2]["entry_hash"])
        seal(decision)
        with self.assertRaisesRegex(ValueError, "newer read omitted|new read after the command"):
            self.replay(record)

    def test_conditional_request_binding(self) -> None:
        for name, value in (("target_id", "registrar-02"), ("channel_id", "ch-1"),
                            ("owner_binding", "owner-T"), ("operation_id", "00" * 16),
                            ("intent_hash", "sha256:" + "0" * 64), ("generation", 42), ("session_id", "s-18")):
            with self.subTest(name=name):
                record = self.prefix(3)
                entry = record["chain"][-1]
                request = entry["body"]["next_action"]["request"]
                target = request["if_current"] if name in ("generation", "session_id") else request
                target[name] = value
                seal(entry)
                with self.assertRaisesRegex(ValueError, "cancel selector"):
                    self.replay(record)
        record = self.prefix(3)
        del record["chain"][-1]["body"]["next_action"]["request"]["if_current"]["generation"]
        seal(record["chain"][-1])
        with self.assertRaises(ValidationError):
            self.replay(record)

    def test_valid_signature_on_a_different_request(self) -> None:
        record = self.prefix(4)
        plan, exchange = record["chain"][-2:]
        plan["body"]["next_action"]["request"]["request_id"] = "other-request"
        seal(plan)
        exchange["body"]["request"]["request_id"] = "other-request"
        exchange["prev_hash"] = exchange["body"]["verdict_ref"] = plan["entry_hash"]
        seal(exchange)
        with self.assertRaisesRegex(ValueError, "response binding"):
            self.replay(record)

    def test_broken_signature_or_nonce_never_downgrades(self) -> None:
        record = self.prefix(1)
        entry = record["chain"][-1]
        entry["body"]["request"]["challenge"] = self.race["chain"][2]["body"]["request"]["challenge"]
        seal(entry)
        with self.assertRaisesRegex(ValueError, "response binding"):
            self.replay(record)
        record = self.prefix(1)
        entry = record["chain"][-1]
        response = entry["body"]["response"]
        sig = response["signature"]
        response["signature"] = ("A" if sig[0] != "A" else "B") + sig[1:]
        seal(entry)
        with self.assertRaises(InvalidSignature):
            self.replay(record)
        del response["signature"]
        seal(entry)
        with self.assertRaises(ValidationError):
            self.replay(record)

    def test_age_limit_is_inclusive_and_grant_end_is_exclusive(self) -> None:
        record = self.prefix(3)
        decision = record["chain"][-1]
        decision["ts"] = "2026-12-01T08:00:00.410Z"  # 500 ms after channel observation
        seal(decision)
        self.assertEqual(self.replay(record)[0]["current_resource"], "CONFIRMED_OWN")
        decision["ts"] = "2026-12-01T08:00:00.411Z"
        seal(decision)
        with self.assertRaisesRegex(ValueError, "decision replay"):
            self.replay(record)
        decision["body"]["current_resource"]["verdict"] = "UNKNOWN"
        decision["body"].update(missing_evidence=["current.freshness"], next_action={"kind": "read_again"})
        seal(decision)
        self.assertEqual(self.replay(record)[0]["original_operation"], "active")
        record = self.prefix(3)
        decision = record["chain"][-1]
        self.profile["client_b_authorization"]["valid_before"] = decision["ts"]
        decision["body"]["profile_digest"] = fr.digest(self.profile)
        seal(decision)
        with self.assertRaisesRegex(ValueError, "current grant"):
            self.replay(record)

    def test_generation_is_independently_necessary(self) -> None:
        vectors = fr.load("session-fence-cases.json")
        src = vectors["request_source"]
        request = fr.load(src["record"])
        for component in src["pointer"].lstrip("/").split("/"):
            request = request[int(component)] if isinstance(request, list) else request[component]
        selector = request["if_current"]
        self.assertEqual(selector, vectors["expected_selector"])
        self.assertEqual({(c["at_atomic_check"]["session_id"], c["at_atomic_check"]["generation"])
                          for c in vectors["cases"]}, {("s-17", 41), ("s-17", 42), ("s-18", 41), ("s-18", 42)})
        for case in vectors["cases"]:
            with self.subTest(case=case["case"]):
                actual = case["at_atomic_check"]
                match = fr.session_matches(selector, actual)
                self.assertEqual(match, case["matches"])
                self.assertEqual((1, int(not match), int(match)), tuple(
                    case["expected_stand"][key] for key in ("b_sent", "rejected", "applied")))
                if case["case"] == "id_reused_generation_only_changed":
                    self.assertEqual(selector["session_id"], actual["session_id"])
                    self.assertNotEqual(selector["generation"], actual["generation"])
                    self.assertFalse(match)
                    self.assertTrue(case["expected_stand"]["new_generation_uninterrupted"])


if __name__ == "__main__":
    unittest.main()
