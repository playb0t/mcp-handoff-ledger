from __future__ import annotations

import copy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from threading import Barrier
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case, queue
from flightrecord.codec import digest, publish

T0 = "2026-01-01T00:00:00Z"
T1 = "2026-01-01T00:00:01Z"
T2 = "2026-01-01T00:00:02Z"


class ContinuityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        key = case.encode(self.key.public_key().public_bytes_raw())
        self.plan = {"id": "delivery-7", "title": "Deliver order", "steward": "ops",
                     "profiles": {"third-party/7": {"observers": {"issuer": key},
                                  "outcomes": {"settled": "confirmed", "impossible": "ruled_out", "none": "unknown"},
                                  "resources": {"same": "matches", "new": "different"}, "fresh_for_ms": 1000}},
                     "effects": [{"id": "delivery", "profile": "third-party/7", "title": "Complete once",
                                  "subject": {"order": "7", "tenant": "red"}}]}
        self.base = case.empty(self.plan)
        self.pin = digest(self.plan)

    def signed(self, outcome: str = "settled", resource: str = "same", at: str = T0,
               when: str | None = None) -> case.Doc:
        return case.attest(self.base, self.pin, "delivery", "issuer", at,
                           {"subject": {"order": "7", "tenant": "red"}, "outcome": outcome, "resource": resource,
                            "outcome_at": when or at, "resource_at": when or at, "facts": {}}, self.key)

    def test_external_profile_and_freshness_boundary(self) -> None:
        pack = self.signed()
        self.assertEqual(case.assess(pack, self.pin, T1)["effects"][0]["resource"], "matches")
        row = case.assess(pack, self.pin, "2026-01-01T00:00:01.001Z")["effects"][0]
        self.assertEqual((row["outcome"], row["resource"]), ("confirmed", "unknown"))

    def test_replay_does_not_observe_future_receipt(self) -> None:
        pack = self.signed(at=T2, when=T0)
        self.assertEqual(case.assess(pack, self.pin, T1)["status"], "open")
        self.assertEqual(case.assess(pack, self.pin, T2)["effects"][0]["resource"], "unknown")

    def test_resource_uses_observation_time_not_arrival_order(self) -> None:
        pack = case.merge([self.signed(resource="new", at=T1), self.signed(at=T2, when=T0)], self.pin)
        self.assertEqual(case.assess(pack, self.pin, T2)["effects"][0]["resource"], "different")

    def test_conflicts_and_lossless_merge(self) -> None:
        a, b = self.signed(), self.signed("impossible", "new")
        merged = case.merge([b, a, b], self.pin)
        self.assertEqual(merged, case.merge([a, b], self.pin))
        row = case.assess(merged, self.pin, T0)["effects"][0]
        self.assertEqual((row["outcome"], row["resource"]), ("conflict", "conflict"))
        self.assertEqual(case.assess(merged, self.pin, T0)["status"], "needs_review")

    def test_plan_and_snapshot_anchors_are_different(self) -> None:
        pack = self.signed()
        with self.assertRaises(ValueError):
            case.validate(self.base, self.pin, digest(pack))
        changed = copy.deepcopy(pack)
        changed["plan"]["steward"] = "other"
        with self.assertRaises(ValueError):
            case.validate(changed, self.pin)

    def test_signed_data_and_subject_are_checked(self) -> None:
        for field, value in (("subject", {"order": "8"}), ("outcome", "impossible"), ("facts", {"x": "y"})):
            with self.subTest(field=field):
                pack = self.signed()
                pack["receipts"][0]["body"][field] = value
                with self.assertRaises(ValueError):
                    case.validate(pack, self.pin)

    def test_distinct_effects_and_not_applicable(self) -> None:
        other = copy.deepcopy(self.plan)
        other["profiles"]["no-resource"] = {**other["profiles"]["third-party/7"], "resources": None, "fresh_for_ms": None}
        other["effects"].append({"id": "other", "title": "Another obligation", "profile": "no-resource",
                                 "subject": {"order": "7"}})
        start = case.empty(other)
        self.assertEqual(case.assess(start, digest(other), T0)["effects"][1]["resource"], "not_applicable")
        with self.assertRaises(ValueError):
            case.merge([self.signed(), start], self.pin)

    def test_publication_never_replaces_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, "snapshot")
            publish(path, b"one")
            with self.assertRaises(FileExistsError):
                publish(path, b"two")
            self.assertEqual(path.read_bytes(), b"one")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_queue_transfer_and_stale_offer(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp, "queue.sqlite")
            with queue.connection(db_path, writing=True) as db:
                cid = queue.ingest(db, self.base, self.pin, None)
                queue.transfer(db, cid, 1, "ops", "shift-2")
                queue.ingest(db, self.signed(), self.pin, None)
                self.assertIsNone(queue.find(db, cid)["offered"])
                with self.assertRaises(ValueError):
                    queue.transfer(db, cid, 2, "shift-2", None)
                queue.transfer(db, cid, 3, "ops", "shift-2")
                with self.assertRaises(ValueError):
                    queue.transfer(db, cid, 4, "other", None)
                queue.transfer(db, cid, 4, "shift-2", None)
                self.assertEqual(queue.find(db, cid)["owner"], "shift-2")
            with queue.connection(db_path, writing=True) as db:
                queue.ingest(db, self.base, self.pin, None)
                self.assertEqual(queue.find(db, cid)["revision"], 5)
                self.assertEqual(len(queue.listing(db, T0, "shift-2")), 1)

    def test_html_escapes_shared_metadata(self) -> None:
        self.plan["title"] = "<script>alert(1)</script>"
        report = case.assess(self.base, digest(self.plan), T0)
        html = queue.render([{**report, "owner": "ops", "revision": 1, "offer": None}], T0)
        self.assertIn(b"&lt;script&gt;", html)
        self.assertNotIn(b"<script>", html)

    def test_two_connections_cannot_offer_the_same_revision_twice(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, "custody.sqlite")
            with queue.connection(path, writing=True) as db:
                cid = queue.ingest(db, self.base, self.pin, None)
            gate = Barrier(2)

            def propose(recipient: str) -> str:
                gate.wait(timeout=5)
                try:
                    with queue.connection(path, writing=True) as db:
                        queue.transfer(db, cid, 1, "ops", recipient)
                except ValueError as exc:
                    self.assertIn("case changed", str(exc))
                    return "stale"
                return "accepted"

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertCountEqual(pool.map(propose, ["shift-2", "shift-3"]), ["accepted", "stale"])
            with queue.connection(path, writing=False) as db:
                self.assertEqual(queue.find(db, cid)["revision"], 2)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM custody").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
