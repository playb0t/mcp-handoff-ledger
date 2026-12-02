"""The tape through the shipped collector and a shipped provider, without the MCP transport.

`collect.ask` is the only transport call. Here it is replaced by a function that runs the provider's own
`observe` on a real SQLite registry, so the collector's and the observer's code paths are the shipped ones.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case, cli, collect, provider, queue
from flightrecord.codec import digest, read
from flightrecord.release import observe_registry, registry_profile

SUBJECT = {"operation": "release-204", "artifact": "b-204", "registry": "release-registry"}


def public(key: Ed25519PrivateKey) -> str:
    return case.encode(key.public_key().public_bytes_raw())


class WiringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = self.folder / "registry.sqlite"
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("CREATE TABLE releases(operation TEXT PRIMARY KEY, artifact TEXT)")
            db.execute("INSERT INTO releases VALUES (?, ?)", (SUBJECT["operation"], SUBJECT["artifact"]))
            db.commit()
        self.observer_key, self.collector_key = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.plan = {"id": "register-204", "title": "Register the build", "steward": "release-on-call", "rules": case.RULES,
                     "collectors": {"shift-collector": public(self.collector_key)},
                     "profiles": {"sqlite-registry/1": registry_profile(public(self.observer_key))},
                     "effects": [{"id": "register", "title": "Build registered", "profile": "sqlite-registry/1",
                                  "subject": SUBJECT}]}
        self.anchor = digest(self.plan)
        self.state = self.folder / "registry-reader.state.json"
        self.seed = case.empty(case.declared(self.plan))

    def answer(self, tamper=None):
        """Stands in for the MCP call: the provider's own `observe`, optionally followed by a change."""
        async def ask(command, make_arguments):
            arguments = make_arguments()
            receipt = provider.observe(self.seed, self.anchor, "register", "registry-reader",
                                       observe_registry(self.database, SUBJECT), self.observer_key, self.state,
                                       arguments.get("challenge"), arguments.get("head"))
            return receipt if tamper is None else tamper(receipt, arguments)
        return ask

    def request(self, bundle, tamper=None):
        with mock.patch.object(collect, "ask", self.answer(tamper)):
            return asyncio.run(collect.request(bundle, self.anchor, "register", ["provider"], "shift-collector",
                                               self.collector_key))

    def review(self, bundle) -> tuple[str, list[str], str]:
        report = case.assess(bundle, self.anchor, case.now())
        return report["status"], sorted({m["kind"] for m in report["tape"]}), report["receipt_form"]

    def test_two_requests_continue_one_tape_and_leave_the_source_untouched(self) -> None:
        before = hashlib.sha256(self.database.read_bytes()).hexdigest()
        first, problem = self.request(self.seed)
        self.assertIsNone(problem)
        second, problem = self.request(first)
        self.assertIsNone(problem)
        numbered = sorted((r["body"] for r in second["receipts"]), key=lambda b: b["seq"])
        self.assertEqual([b["seq"] for b in numbered], [1, 2])
        self.assertEqual((numbered[1]["prev"], numbered[0]["run"]), (digest(numbered[0]), numbered[1]["run"]))
        self.assertEqual([n["body"]["challenge"] for n in second["requests"]], [b["challenge"] for b in numbered])
        self.assertEqual(self.review(second), ("effects_confirmed", [], "numbered"))
        self.assertEqual(hashlib.sha256(self.database.read_bytes()).hexdigest(), before)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["registry-reader.state.json", "registry.sqlite"])

    def test_lost_observer_state_shows_as_a_restart_that_names_the_held_receipt(self) -> None:
        first, _ = self.request(self.seed)
        self.state.unlink()
        second, problem = self.request(first)
        self.assertIsNone(problem)
        held = case.head_of(first, "register", "registry-reader")
        (last,) = [r["body"] for r in second["receipts"] if digest(r["body"]) != held]
        self.assertEqual((last["seq"], last["prev"]), (1, held))
        self.assertEqual(self.review(second), ("needs_review", ["restart"], "numbered"))

    def test_a_restart_does_not_erase_a_withheld_receipt(self) -> None:
        def withhold(receipt, arguments):
            raise ValueError("no answer")
        first, _ = self.request(self.seed)
        held, problem = self.request(first, withhold)
        self.assertEqual(problem, "no answer")
        self.state.unlink()
        again, problem = self.request(held)
        self.assertIsNone(problem)
        status, kinds, _ = self.review(again)
        # The observer issued a receipt it never handed over, then restarted: the request stays unanswered.
        self.assertEqual((status, "unanswered" in kinds), ("needs_review", True))

    def test_a_receipt_that_does_not_carry_the_challenge_is_refused_and_noted(self) -> None:
        first, _ = self.request(self.seed)
        old = first["receipts"][0]
        replayed, problem = self.request(first, lambda receipt, arguments: old)
        self.assertEqual(problem, "provider did not answer this request")
        self.assertEqual(len(replayed["receipts"]), 1)
        self.assertEqual(self.review(replayed)[:2], ("needs_review", ["unanswered"]))

    def test_a_state_file_edited_by_hand_leaves_a_mark(self) -> None:
        first, _ = self.request(self.seed)
        second, _ = self.request(first)
        original = json.loads(self.state.read_text(encoding="utf-8"))
        for change, expected in (({"seq": 1}, "fork"), ({"seq": 7}, "gap"),
                                 ({"head": "sha256:" + "0" * 64}, "broken_link")):
            self.state.write_text(json.dumps({**original, **change}), encoding="utf-8")
            third, problem = self.request(second)
            self.assertIsNone(problem)
            status, kinds, _ = self.review(third)
            self.assertEqual((status, expected in kinds), ("needs_review", True), change)

    def test_two_processes_on_one_state_show_as_a_fork(self) -> None:
        first, _ = self.request(self.seed)
        snapshot = self.state.read_text(encoding="utf-8")
        second, _ = self.request(first)
        self.state.write_text(snapshot, encoding="utf-8")  # the other process had read the same state
        third, _ = self.request(second)
        status, kinds, _ = self.review(third)
        self.assertEqual((status, "fork" in kinds), ("needs_review", True))

    def test_state_is_bound_to_its_plan_and_kept_outside_the_source(self) -> None:
        self.request(self.seed)
        with self.assertRaisesRegex(ValueError, "another plan or observer"):
            provider.load_state(self.state, "sha256:" + "1" * 64, "registry-reader")
        with self.assertRaisesRegex(ValueError, "outside the observed source"):
            provider.outside(self.folder, self.folder / "inside.json")
        with self.assertRaisesRegex(ValueError, "outside the observed source"):
            provider.outside(self.database, self.database)
        provider.outside(self.database, self.state)

    def test_without_a_collector_or_a_state_file_the_receipt_is_plain(self) -> None:
        plain = provider.observe(self.seed, self.anchor, "register", "registry-reader",
                                 observe_registry(self.database, SUBJECT), self.observer_key, None)
        self.assertEqual(plain["body"]["type"], case.SIGNED)
        bundle = {**self.seed, "receipts": [plain]}
        self.assertEqual(self.review(bundle), ("needs_review", ["unchained"], "unnumbered"))
        with self.assertRaisesRegex(ValueError, "collector key differs"):
            with mock.patch.object(collect, "ask", self.answer()):
                asyncio.run(collect.request(self.seed, self.anchor, "register", ["provider"], "shift-collector",
                                            self.observer_key))


class QueueTests(unittest.TestCase):
    """The local custody queue keeps up with the new status and with a file whose only news is a request note."""

    def test_the_queue_lists_an_acknowledged_case_and_takes_in_a_new_request_note(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        key, collector = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        plan = {"id": "reply-1", "title": "Answer", "steward": "ops", "rules": case.RULES,
                "collectors": {"shift-collector": public(collector)},
                "profiles": {"reply/1": {"observers": {"client": public(key)}, "witness": "caller", "resources": None,
                                         "fresh_for_ms": None, "outcomes": {"answered": "confirmed"}}},
                "effects": [{"id": "reply", "title": "Reply", "profile": "reply/1", "subject": {"k": "v"}}]}
        anchor = digest(plan)
        asked = {"effect": "reply", "observer": "client", "challenge": "challenge-0001-0123456789", "head": None,
                 "asked_at": "2026-01-01T00:00:01Z"}
        receipt = case.attest(case.empty(plan), anchor, "reply", "client", "2026-01-01T00:00:02Z",
                              {"subject": {"k": "v"}, "outcome": "answered", "resource": None, "facts": {},
                               "outcome_at": "2026-01-01T00:00:02Z", "resource_at": None}, key,
                              {"seq": 1, "prev": None, "challenge": asked["challenge"], "run": "run-a"})
        first = case.note_request(receipt, anchor, "shift-collector", collector, asked,
                                  digest(receipt["receipts"][0]["body"]), "2026-01-01T00:00:03Z")
        later = case.note_request(first, anchor, "shift-collector", collector,
                                  {**asked, "challenge": "challenge-0002-0123456789", "asked_at": "2026-01-01T00:00:05Z",
                                   "head": digest(receipt["receipts"][0]["body"])}, None, None)
        with queue.connection(folder / "queue.sqlite", writing=True) as db:
            cid = queue.ingest(db, first, anchor, None)
            self.assertEqual([r["status"] for r in queue.listing(db, "2026-01-01T00:00:10Z", None)], ["acknowledged_only"])
            queue.ingest(db, later, anchor, None)
            self.assertEqual(queue.find(db, cid)["revision"], 2)
            self.assertEqual([r["status"] for r in queue.listing(db, "2026-01-01T00:00:10Z", None)], ["needs_review"])
            queue.ingest(db, later, anchor, None)
            self.assertEqual(queue.find(db, cid)["revision"], 2)


class StatusOrderTests(unittest.TestCase):
    """The order of case statuses, one row of the guide's table per case."""

    def setUp(self) -> None:
        self.key = Ed25519PrivateKey.generate()

    def report(self, outcomes: list[tuple[str, str]]) -> str:
        profiles, effects = {}, []
        for index, (witness, _) in enumerate(outcomes):
            profiles[f"p/{index}"] = {"observers": {"reader": public(self.key)}, "witness": witness, "resources": None,
                                      "fresh_for_ms": None,
                                      "outcomes": {"once": "confirmed", "twice": "repeated", "none": "unknown"}}
            effects.append({"id": f"e{index}", "title": "effect", "profile": f"p/{index}", "subject": {"n": str(index)}})
        plan = {"id": "order", "title": "order", "steward": "ops", "rules": case.RULES, "profiles": profiles,
                "effects": effects}
        bundle, anchor = case.empty(plan), digest(plan)
        for index, (_, native) in enumerate(outcomes):
            bundle = case.attest(bundle, anchor, f"e{index}", "reader", "2026-01-01T00:00:00Z",
                                 {"subject": {"n": str(index)}, "outcome": native, "resource": None, "facts": {},
                                  "outcome_at": "2026-01-01T00:00:00Z", "resource_at": None}, self.key)
        return case.assess(bundle, anchor, "2026-01-01T00:00:01Z")["status"]

    def test_first_matching_row_wins(self) -> None:
        self.assertEqual(self.report([("actor", "twice"), ("caller", "once"), ("actor", "none")]), "needs_review")
        self.assertEqual(self.report([("actor", "once"), ("independent", "once")]), "effects_confirmed")
        self.assertEqual(self.report([("actor", "once"), ("caller", "once")]), "acknowledged_only")
        self.assertEqual(self.report([("actor", "once"), ("caller", "once"), ("actor", "none")]), "open")


class LegacyFileTests(unittest.TestCase):
    def test_files_written_before_the_tape_keep_their_verdicts_and_carry_the_legacy_label(self) -> None:
        samples = Path(cli.__file__).parent / "samples"
        pins = read(samples / "pins.json")
        for window, status in (("before-0.3", "open"), ("after-0.3", "effects_confirmed")):
            bundle = read(samples / f"{window}.json")
            report = case.assess(bundle, pins[window]["anchor"], pins[window]["at"], pins[window]["snapshot"])
            self.assertEqual((report["status"], report["receipt_form"], report["tape"]), (status, "legacy", []))
            self.assertNotIn("Receipts:", cli.summary(report))
            self.assertNotIn("cannot report", cli.summary(report))
        for window in ("before", "after"):
            bundle = read(samples / f"{window}.json")
            report = case.assess(bundle, pins[window]["anchor"], pins[window]["at"], pins[window]["snapshot"])
            self.assertEqual((report["receipt_form"], report["tape"]), ("numbered", []))


if __name__ == "__main__":
    unittest.main()
