"""Rules an independent review found unguarded: each one here fails if its check is removed."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case, provider, queue
from flightrecord.codec import digest, read, write_json
from flightrecord.release import observe_registry, registry_profile

from test_tape import ABSENT, Rig, challenge, public, t

ROOT = Path(__file__).resolve().parents[1]


def signed(key: Ed25519PrivateKey, body: case.Doc) -> case.Doc:
    return {"body": body, "signature": case.encode(key.sign(case.canonical(body)))}


class HiddenRestartTests(unittest.TestCase):
    def test_two_runs_that_both_start_from_nothing_are_a_mark(self) -> None:
        # No collector: the observer drops its state after a receipt it did not hand over and starts again.
        alone = Rig(collectors=())
        first = alone.receipt("once", t(2), 1, None, None, run="run-a")
        again = alone.receipt("once", t(9), 1, None, None, run="run-b")
        self.assertEqual(alone.check([first, again]), ("needs_review", ["restart"]))
        # Two collectors, each with its own copy and holding nothing, around a lost state; then the copies merge.
        rig = Rig(collectors=("day-collector", "night-collector"))
        r1 = rig.receipt("once", t(2), 1, None, 1, run="run-a")
        r2 = rig.receipt("once", t(6), 1, None, 2, run="run-b")
        notes = [rig.note(1, t(1), None, r1, t(3), "day-collector"), rig.note(2, t(5), None, r2, t(7), "night-collector")]
        self.assertEqual(rig.check([r1, r2], notes), ("needs_review", ["restart"]))


class OneLinePerCollectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.keys = {"x": Ed25519PrivateKey.generate(), "y": Ed25519PrivateKey.generate()}
        self.collector = Ed25519PrivateKey.generate()
        self.plan = {"id": "two-readers", "title": "One effect, two readers", "steward": "ops", "rules": case.RULES,
                     "collectors": {"shift-collector": public(self.collector)},
                     "profiles": {"log/1": {"observers": {name: public(key) for name, key in self.keys.items()},
                                            "witness": "actor", "resources": None, "fresh_for_ms": None,
                                            "outcomes": {"once": "confirmed", "never": "ruled_out"}}},
                     "effects": [{"id": "e", "title": "effect", "profile": "log/1", "subject": {"k": "v"}}]}
        self.anchor = digest(self.plan)

    def history(self, x_answers: bool) -> case.Doc:
        bundle = case.empty(self.plan)
        for number, (name, native) in enumerate((("x", "never"), ("y", "once")), start=1):
            asked = {"effect": "e", "observer": name, "challenge": challenge(number), "head": None, "asked_at": t(number * 10)}
            if name == "x" and not x_answers:
                bundle = case.note_request(bundle, self.anchor, "shift-collector", self.collector, asked, None, None)
                continue
            bundle = case.attest(bundle, self.anchor, "e", name, t(number * 10 + 1),
                                 {"subject": {"k": "v"}, "outcome": native, "resource": None, "facts": {},
                                  "outcome_at": t(number * 10 + 1), "resource_at": None}, self.keys[name],
                                 {"seq": 1, "prev": None, "challenge": challenge(number), "run": "run-a"})
            bundle = case.note_request(bundle, self.anchor, "shift-collector", self.collector, asked,
                                       digest(bundle["receipts"][-1]["body"]), t(number * 10 + 2))
        return bundle

    def kinds(self, bundle: case.Doc) -> tuple[str, list[str]]:
        report = case.assess(bundle, self.anchor, t(50))
        return report["status"], sorted({m["kind"] for m in report["tape"]})

    def test_removing_one_observers_receipt_and_note_shows_in_the_collectors_line(self) -> None:
        whole = self.history(x_answers=True)
        self.assertEqual(self.kinds(whole), ("needs_review", []))  # x says never, y says once
        cut = {**whole, "receipts": [r for r in whole["receipts"] if r["body"]["observer"] == "y"],
               "requests": [n for n in whole["requests"] if n["body"]["observer"] == "y"]}
        self.assertEqual(self.kinds(cut), ("needs_review", ["note_gap"]))

    def test_removing_one_observers_unanswered_note_shows_in_the_collectors_line(self) -> None:
        whole = self.history(x_answers=False)
        self.assertEqual(self.kinds(whole), ("needs_review", ["unanswered"]))
        cut = {**whole, "requests": [n for n in whole["requests"] if n["body"]["observer"] == "y"]}
        self.assertEqual(self.kinds(cut), ("needs_review", ["note_gap"]))
        self.assertEqual([n["body"]["seq"] for n in whole["requests"]], [1, 2])

    def test_an_accepted_receipt_must_be_of_the_noted_observer_and_effect(self) -> None:
        whole = self.history(x_answers=True)
        x_note, y_note = whole["requests"]
        y_receipt = next(r for r in whole["receipts"] if r["body"]["observer"] == "y")
        # The note about x names y's receipt and carries y's challenge: another key answered.
        swapped = signed(self.collector, {**x_note["body"], "challenge": y_note["body"]["challenge"],
                                          "receipt": digest(y_receipt["body"])})
        bundle = {**whole, "receipts": [y_receipt], "requests": [swapped]}
        self.assertEqual(self.kinds(bundle), ("needs_review", ["challenge"]))


class OneKeyTwoEffectsTests(unittest.TestCase):
    def test_a_receipt_for_another_effect_does_not_answer_the_request(self) -> None:
        key, collector = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        plan = {"id": "two-effects", "title": "Two effects, one reader", "steward": "ops", "rules": case.RULES,
                "collectors": {"shift-collector": public(collector)},
                "profiles": {"log/1": {"observers": {"reader": public(key)}, "witness": "actor", "resources": None,
                                       "fresh_for_ms": None, "outcomes": {"once": "confirmed"}}},
                "effects": [{"id": name, "title": name, "profile": "log/1", "subject": {"k": name}} for name in "ab"]}
        anchor = digest(plan)
        bundle = case.attest(case.empty(plan), anchor, "b", "reader", t(2),
                             {"subject": {"k": "b"}, "outcome": "once", "resource": None, "facts": {},
                              "outcome_at": t(2), "resource_at": None}, key,
                             {"seq": 1, "prev": None, "challenge": challenge(1), "run": "run-a"})
        asked = {"effect": "a", "observer": "reader", "challenge": challenge(1), "head": None, "asked_at": t(1)}
        bundle = case.note_request(bundle, anchor, "shift-collector", collector, asked,
                                   digest(bundle["receipts"][0]["body"]), t(3))
        report = case.assess(bundle, anchor, t(50))
        self.assertEqual(sorted({m["kind"] for m in report["tape"]}), ["challenge"])


class NoteAndReceiptValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rig = Rig()
        self.r1 = self.rig.receipt("once", t(2), 1, None, 1)
        self.n1 = self.rig.note(1, t(1), None, self.r1, t(3))
        self.collector = self.rig.collector_keys["shift-collector"]
        self.bundle = {"format": case.FORMAT, "plan": self.rig.plan, "receipts": [self.r1], "requests": [self.n1]}

    def refused(self, message: str, change: case.Doc, key: Ed25519PrivateKey | None = None) -> None:
        note = signed(key or self.collector, {**self.n1["body"], **change})
        with self.assertRaisesRegex(ValueError, message):
            case.validate({**self.bundle, "requests": [note]}, self.rig.anchor)

    def test_a_request_note_is_checked_field_by_field(self) -> None:
        self.refused("another plan or format", {"plan": ABSENT})
        self.refused("invalid acceptance", {"accepted_at": t(0)})
        self.refused("acceptance needs a receipt and a time", {"receipt": None})
        self.refused("collector outside the plan", {"collector": "night-collector"})
        self.refused("unknown effect or observer", {"observer": "someone-else"})
        self.refused("invalid request-note number", {"seq": 0})
        self.refused("invalid challenge", {"challenge": "short"})
        with self.assertRaisesRegex(ValueError, "duplicate request note"):
            case.validate({**self.bundle, "requests": [self.n1, self.n1]}, self.rig.anchor)

    def test_a_numbered_receipt_is_checked_field_by_field(self) -> None:
        for chain, message in (({"seq": 0, "prev": None, "challenge": challenge(1), "run": "run-a"}, "invalid sequence number"),
                               ({"seq": 1, "prev": None, "challenge": "short", "run": "run-a"}, "invalid challenge"),
                               ({"seq": 1, "prev": "nothing", "challenge": None, "run": "run-a"}, "previous-receipt digest")):
            with self.assertRaisesRegex(ValueError, message):
                case.attest(case.empty(self.rig.plan), self.rig.anchor, "activate", "channel-reader", t(2),
                            {"subject": {"channel": "release", "build": "b-204"}, "outcome": "once", "resource": None,
                             "facts": {}, "outcome_at": t(2), "resource_at": None}, self.rig.observer_key, chain)

    def test_the_newer_shapes_need_the_rules_marker(self) -> None:
        old = Rig(collectors=(), rules=False)
        with self.assertRaisesRegex(ValueError, "request notes need a plan"):
            case.validate({**case.empty(old.plan), "requests": []}, old.anchor)
        stateful = {**old.plan, "effects": [{**old.plan["effects"][0], "requires": "occurrence"}]}
        with self.assertRaisesRegex(ValueError, "state requirement needs a plan"):
            case.empty(stateful)

    def test_an_unnumbered_receipt_is_no_answer_and_note_one_points_at_nothing(self) -> None:
        plain = self.rig.receipt("once", t(2), None)
        note = signed(self.collector, {**self.n1["body"], "receipt": digest(plain["body"])})
        report = case.assess({**self.bundle, "receipts": [plain], "requests": [note]}, self.rig.anchor, t(50))
        self.assertEqual(sorted({m["kind"] for m in report["tape"]}), ["challenge", "unchained"])
        back = signed(self.collector, {**self.n1["body"], "prev": ABSENT})
        report = case.assess({**self.bundle, "requests": [back]}, self.rig.anchor, t(50))
        self.assertEqual(sorted({m["kind"] for m in report["tape"]}), ["note_link"])

    def test_the_held_receipt_is_the_latest_accepted_one(self) -> None:
        r2 = self.rig.receipt("once", t(6), 2, digest(self.r1["body"]), 2)
        n2 = self.rig.note(2, t(5), digest(self.r1["body"]), r2, t(7))
        whole = {**self.bundle, "receipts": [self.r1, r2], "requests": [self.n1, n2]}
        self.assertEqual(case.head_of(whole, "activate", "channel-reader"), digest(r2["body"]))


class StateReadingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.key, self.collector = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.plan = {"id": "ended", "title": "End access", "steward": "ops", "rules": case.RULES,
                     "collectors": {"shift-collector": public(self.collector)},
                     "profiles": {"state/1": {"observers": {"upstream": public(self.key)}, "witness": "independent",
                                              "fresh_for_ms": 60000, "outcomes": {"unresolved": "unknown"},
                                              "resources": {"rejected": "matches", "accepted": "different"}}},
                     "effects": [{"id": "ended", "title": "No access", "profile": "state/1", "subject": {"g": "1"},
                                  "requires": "state"}]}
        self.anchor = digest(self.plan)

    def reading(self, bundle: case.Doc, native: str, at: str, read_at: str, seq: int, prev: str | None) -> case.Doc:
        return case.attest(bundle, self.anchor, "ended", "upstream", at,
                           {"subject": {"g": "1"}, "outcome": "unresolved", "resource": native, "facts": {},
                            "outcome_at": at, "resource_at": read_at}, self.key,
                           {"seq": seq, "prev": prev, "challenge": challenge(seq), "run": "run-a"})

    def noted(self, bundle: case.Doc, number: int, asked_at: str, accepted_at: str) -> case.Doc:
        body = bundle["receipts"][-1]["body"]
        asked = {"effect": "ended", "observer": "upstream", "challenge": challenge(number), "head": body["prev"],
                 "asked_at": asked_at}
        return case.note_request(bundle, self.anchor, "shift-collector", self.collector, asked, digest(body), accepted_at)

    def test_an_old_resource_reading_under_a_fresh_stamp_is_marked(self) -> None:
        fresh = self.noted(self.reading(case.empty(self.plan), "rejected", t(16), t(16), 1, None), 1, t(15), t(17))
        report = case.assess(fresh, self.anchor, t(30))
        self.assertEqual((report["status"], report["tape"]), ("effects_confirmed", []))
        stale = self.noted(self.reading(case.empty(self.plan), "rejected", t(16), t(1), 1, None), 1, t(15), t(17))
        report = case.assess(stale, self.anchor, t(30))
        self.assertEqual((report["status"], [m["kind"] for m in report["tape"]]), ("needs_review", ["time"]))

    def test_blind_names_the_resource_readings_a_state_requirement_cannot_get(self) -> None:
        self.assertEqual(case.blind(self.plan)[0]["cannot_report"], [])
        narrow = {**self.plan, "profiles": {"state/1": {**self.plan["profiles"]["state/1"],
                                                       "resources": {"rejected": "matches"}}}}
        row = case.blind(narrow)[0]
        self.assertEqual((row["requires"], row["cannot_report"]), ("state", ["resource:different"]))

    def test_two_fresh_readings_that_disagree_are_a_conflict(self) -> None:
        bundle = self.noted(self.reading(case.empty(self.plan), "rejected", t(16), t(16), 1, None), 1, t(15), t(17))
        first = digest(bundle["receipts"][-1]["body"])
        bundle = self.noted(self.reading(bundle, "accepted", t(17), t(16), 2, first), 2, t(16), t(18))
        report = case.assess(bundle, self.anchor, t(30))
        self.assertEqual((report["effects"][0]["outcome"], report["tape"]), ("conflict", []))


class ProviderStartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = self.folder / "registry.sqlite"
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("CREATE TABLE releases(operation TEXT PRIMARY KEY, artifact TEXT)")
            db.commit()
        self.key = Ed25519PrivateKey.generate()
        self.key_path = self.folder / "reader.pem"
        self.key_path.write_bytes(self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption()))
        self.subject = {"operation": "release-204", "artifact": "b-204", "registry": "release-registry"}

    def case_file(self, rules: bool) -> tuple[Path, str]:
        profile = registry_profile(public(self.key))
        plan = {"id": "register-204", "title": "Register", "steward": "ops", "profiles": {"sqlite-registry/1": profile},
                "effects": [{"id": "register", "title": "Registered", "profile": "sqlite-registry/1", "subject": self.subject}]}
        if rules:
            plan["rules"] = case.RULES
        else:
            del profile["witness"]
        path = self.folder / ("new.case.json" if rules else "old.case.json")
        write_json(path, case.empty(plan))
        return path, digest(plan)

    def start(self, path: Path, anchor: str, state: Path | None):
        return provider.prepare(path, anchor, "register", "sqlite", self.database, self.key_path, False, state)

    def test_the_provider_checks_its_state_file_before_it_serves(self) -> None:
        path, anchor = self.case_file(rules=True)
        self.assertEqual(self.start(path, anchor, self.folder / "reader.state.json")[2], "registry-reader")
        for inside in (self.database, self.folder / "registry.sqlite-wal", self.folder / "registry.sqlite-journal"):
            with self.assertRaisesRegex(ValueError, "outside the observed source"):
                self.start(path, anchor, inside)
        # On a file system that ignores case, another spelling names the same file.
        other_spelling = self.folder / "REGISTRY.SQLITE-wal"
        if os.path.normcase("A") == "a":
            with self.assertRaisesRegex(ValueError, "outside the observed source"):
                self.start(path, anchor, other_spelling)
        else:
            self.assertEqual(self.start(path, anchor, other_spelling)[2], "registry-reader")

        other = self.folder / "other.state.json"
        other.write_text(json.dumps({"plan": anchor, "observer": "channel-reader", "run": "run-a", "seq": 1,
                                     "head": ABSENT}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "another plan or observer"):
            self.start(path, anchor, other)
        other.write_text(json.dumps({"plan": anchor, "observer": "registry-reader", "run": "run-a", "seq": 0,
                                     "head": ABSENT}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "observer state is damaged"):
            self.start(path, anchor, other)

    def test_reading_a_write_ahead_database_leaves_its_bytes_alone(self) -> None:
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("INSERT INTO releases VALUES (?, ?)", (self.subject["operation"], self.subject["artifact"]))
            db.commit()
        before = hashlib.sha256(self.database.read_bytes()).hexdigest()
        reading = observe_registry(self.database, self.subject)
        self.assertEqual(reading["outcome"], "row_matches")
        self.assertEqual(hashlib.sha256(self.database.read_bytes()).hexdigest(), before)
        # SQLite may leave its own -shm and -wal files beside the database; nothing else appears.
        extra = {p.name for p in self.folder.iterdir()} - {"registry.sqlite", "reader.pem"}
        self.assertLessEqual(extra, {"registry.sqlite-shm", "registry.sqlite-wal"})

    def test_a_source_of_your_own_names_its_observer_and_holds_that_observers_key(self) -> None:
        own = {"id": "export-417", "title": "Export", "steward": "ops", "rules": case.RULES,
               "profiles": {"job-log/1": {"observers": {"log-reader": public(self.key)}, "witness": "actor",
                                          "resources": None, "fresh_for_ms": None, "outcomes": {"done": "confirmed"}}},
               "effects": [{"id": "upload", "title": "Uploaded", "profile": "job-log/1", "subject": {"job": "export-417"}}]}
        path = self.folder / "own.case.json"
        write_json(path, case.empty(own))
        state = self.folder / "log-reader.state.json"

        def start(observer, source=None, kind="command", key=None):
            return provider.prepare(path, digest(own), "upload", kind, source, key or self.key_path, False, state, observer)

        self.assertEqual(start("log-reader")[2], "log-reader")
        with self.assertRaisesRegex(ValueError, "name the observer"):
            start(None)
        with self.assertRaisesRegex(ValueError, "not that observer's key"):
            start("someone-else")
        stranger = self.folder / "stranger.pem"
        stranger.write_bytes(Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        with self.assertRaisesRegex(ValueError, "not that observer's key"):
            start("log-reader", key=stranger)
        with self.assertRaisesRegex(ValueError, "outside the observed source"):
            start("log-reader", source=self.folder)
        with self.assertRaisesRegex(ValueError, "--source is required"):
            start(None, kind="sqlite")

    def test_a_plan_without_the_rules_marker_gets_no_state_file(self) -> None:
        path, anchor = self.case_file(rules=False)
        self.assertEqual(self.start(path, anchor, None)[2], "registry-reader")
        with self.assertRaisesRegex(ValueError, "numbered tape needs a plan"):
            self.start(path, anchor, self.folder / "reader.state.json")


class ReaderCommandTests(unittest.TestCase):
    """A source of the operator's own: a command that prints one observation."""

    SUBJECT = {"job": "export-417", "step": "upload"}

    def reader(self, body: str) -> list[str]:
        return [sys.executable, "-c", body]

    def test_the_reader_gets_the_subject_and_its_observation_is_completed(self) -> None:
        echo = ("import json, sys; subject = json.load(sys.stdin); "
                "print(json.dumps({'outcome': 'done', 'facts': {'step': subject['step']}}))")
        native = provider.read_command(self.reader(echo), self.SUBJECT)
        self.assertEqual((native["subject"], native["outcome"], native["facts"], native["resource"], native["resource_at"]),
                         (self.SUBJECT, "done", {"step": "upload"}, None, None))
        case.instant(native["outcome_at"])
        with_resource = "import json; print(json.dumps({'outcome': 'done', 'resource': 'current'}))"
        self.assertIsNotNone(provider.read_command(self.reader(with_resource), self.SUBJECT)["resource_at"])

    def test_a_reader_that_fails_is_an_error_and_never_a_reading(self) -> None:
        for body, message in (("import sys; sys.exit(3)", "exited with 3"),
                              ("print('not json')", "did not print one JSON object"),
                              ("import json; print(json.dumps({'facts': {}}))", "prints outcome"),
                              ("import json; print(json.dumps({'outcome': 'done', 'subject': {}}))", "prints outcome")):
            with self.assertRaisesRegex(ValueError, message):
                provider.read_command(self.reader(body), self.SUBJECT)
        with self.assertRaisesRegex(ValueError, "could not be run"):
            provider.read_command(["no-such-program-on-this-machine"], self.SUBJECT)

    def test_a_fact_that_is_not_text_is_refused_by_name(self) -> None:
        rig = Rig()
        with self.assertRaisesRegex(ValueError, "printable text for 'lines'"):
            case.attest(case.empty(rig.plan), rig.anchor, "activate", "channel-reader", t(2),
                        {"subject": {"channel": "release", "build": "b-204"}, "outcome": "once", "resource": None,
                         "facts": {"lines": 3}, "outcome_at": t(2), "resource_at": None}, rig.observer_key)


class QueueReimportTests(unittest.TestCase):
    def test_importing_the_same_file_again_changes_nothing(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        old = Rig(collectors=(), rules=False)
        receipts = [old.receipt("once", at, None) for at in (t(2), t(3), t(4))]
        # Stored in the reverse of digest order, so the queue's own merged copy is ordered differently.
        receipts.sort(key=lambda r: digest(r["body"]), reverse=True)
        bundle = {**case.empty(old.plan), "receipts": receipts}
        with queue.connection(folder / "queue.sqlite", writing=True) as db:
            cid = queue.ingest(db, bundle, old.anchor, None)
            queue.transfer(db, cid, 1, "release-on-call", "night")
            queue.ingest(db, bundle, old.anchor, None)
            queue.ingest(db, {**bundle, "receipts": list(reversed(bundle["receipts"]))}, old.anchor, None)
            row = queue.find(db, cid)
            self.assertEqual((row["revision"], row["offered"]), (2, "night"))


class SchemaTests(unittest.TestCase):
    def test_the_schema_refuses_what_the_reader_refuses(self) -> None:
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("jsonschema is not installed")
        validator = Draft202012Validator(read(ROOT / "flightrecord/case.schema.json"))
        rig, old = Rig(), Rig(collectors=(), rules=False)
        r1 = rig.receipt("once", t(2), 1, None, 1)
        n1 = rig.note(1, t(1), None, r1, t(3))
        good = {"format": case.FORMAT, "plan": rig.plan, "receipts": [r1], "requests": [n1]}
        self.assertEqual(list(validator.iter_errors(good)), [])
        self.assertEqual(list(validator.iter_errors({**case.empty(old.plan), "receipts": [old.receipt("once", t(2), None)]})), [])
        half = {"body": {**n1["body"], "receipt": None}, "signature": n1["signature"]}
        for bad in ({**case.empty(old.plan), "receipts": [r1]},          # a numbered receipt under a legacy plan
                    {**case.empty(old.plan), "requests": []},            # request notes under a legacy plan
                    {**good, "requests": [half]},                        # an acceptance time without a receipt
                    {**good, "plan": {k: v for k, v in rig.plan.items() if k != "rules"}}):  # collectors without rules
            self.assertNotEqual(list(validator.iter_errors(bad)), [])


if __name__ == "__main__":
    unittest.main()
