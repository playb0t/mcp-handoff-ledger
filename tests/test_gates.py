"""What a pipeline can act on: the gate for an event that must not have happened, and receipts a review leaves out."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case, cli, queue
from flightrecord.codec import digest, read, write_json

ROOT = Path(__file__).resolve().parents[1]
START, END = "2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z"
READ, REVIEW, LATE = "2026-01-01T11:05:00Z", "2026-01-01T11:10:00Z", "2026-01-01T11:40:00Z"
WINDOW = {"request_binding": digest("level = ERROR"), "start": START, "end": END}


def public(key: Ed25519PrivateKey) -> str:
    return case.encode(key.public_key().public_bytes_raw())


def run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(args))
    return code, out.getvalue(), err.getvalue()


class AbsenceGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.keys = {name: Ed25519PrivateKey.generate() for name in ("first", "second", "collector")}
        self.plan = self.build()

    def build(self, **extra: object) -> case.Doc:
        return {"id": "window", "title": "Errors between ten and eleven", "steward": "on-call", "rules": case.RULES,
                "effects": [{"id": "error", "title": "An error was logged", "profile": "log", "subject": WINDOW,
                             "requires": case.HISTORY_ABSENCE},
                            {"id": "upload", "title": "The report was uploaded", "profile": "jobs", "subject": {"job": "j"}}],
                "profiles": {
                    "log": {"observers": {name: public(self.keys[name]) for name in ("first", "second")},
                            "witness": "actor", "resources": None, "fresh_for_ms": None,
                            "outcomes": {"none": "ruled_out", "cut": "unknown", "error": "confirmed"}},
                    "jobs": {"observers": {"first": public(self.keys["first"])}, "witness": "actor", "resources": None,
                             "fresh_for_ms": None, "outcomes": {"done": "confirmed", "absent": "unknown"}}}, **extra}

    def add(self, bundle: case.Doc, observer: str, outcome: str, at: str, full: bool | None = None) -> case.Doc:
        observation: case.Doc = {"subject": WINDOW, "outcome": outcome, "outcome_at": at, "resource": None,
                                 "resource_at": None, "facts": {}}
        if full is not None:
            observation["history_coverage"] = {
                "from_at": START, "through_at": END, "checked_at": at, "status": "complete" if full else "incomplete",
                "reason": "whole window" if full else "page ended", "truncated": not full,
                "intervals": [{"start": START, "end": END}] if full else []}
        return case.attest(bundle, digest(bundle["plan"]), "error", observer, at, observation, self.keys[observer])

    def gate(self, bundle: case.Doc, effect: str = "error", pin: bool = True, at: str = REVIEW) -> tuple[int, str]:
        path = self.folder / f"{digest(bundle)[7:23]}.json"
        if not path.exists():
            write_json(path, bundle)
        pinned = ("--snapshot", digest(bundle)) if pin else ()
        code, _, err = run("review", str(path), "--anchor", digest(bundle["plan"]), *pinned, "--at", at,
                           "--require-ruled-out", effect)
        return code, err.strip()

    def test_the_gate_opens_only_for_a_proven_absence(self) -> None:
        empty = case.empty(self.plan)
        clean = self.add(empty, "first", "none", READ, True)
        self.assertEqual(self.gate(clean), (0, ""))
        for bundle, reason in ((empty, "the outcome is unknown"),
                               (self.add(empty, "first", "cut", READ, False), "the outcome is unknown"),
                               (self.add(empty, "first", "error", READ), "the outcome is confirmed"),
                               (self.add(clean, "second", "error", READ), "the outcome is conflict")):
            code, message = self.gate(bundle)
            self.assertEqual(code, 3)
            self.assertIn(reason, message)

    def test_an_error_that_happened_passes_the_other_gate_and_not_this_one(self) -> None:
        self.plan["effects"].pop()
        self.plan["profiles"].pop("jobs")
        happened = self.add(case.empty(self.plan), "first", "error", READ, True)
        path = self.folder / "happened.json"
        write_json(path, happened)
        self.assertEqual(run("review", str(path), "--anchor", digest(self.plan), "--at", REVIEW, "--require-complete")[0], 0)
        code, message = self.gate(happened)
        self.assertEqual((code, "the outcome is confirmed" in message, "coverage" in message), (3, True, False))

    def test_another_observers_gap_keeps_the_gate_shut(self) -> None:
        cut = self.add(case.empty(self.plan), "second", "cut", "2026-01-01T11:01:00Z", False)
        both = self.add(cut, "first", "none", READ, True)
        self.assertEqual(case.assess(both, digest(self.plan), REVIEW)["effects"][0]["outcome"], "ruled_out")
        self.assertEqual(self.gate(both), (3, "handoff-ledger: error is not ruled out: the latest check does not rule it "
                                              "out for second; an observer left a history gap"))

    def coverage(self, at: str, **changes: object) -> case.Doc:
        return {"from_at": START, "through_at": END, "checked_at": at, "status": "complete", "reason": "r",
                "intervals": [{"start": START, "end": END}], "truncated": False, **changes}

    def look(self, bundle: case.Doc, observer: str, outcome: str, at: str, **changes: object) -> case.Doc:
        return case.attest(bundle, digest(bundle["plan"]), "error", observer, at,
                           {"subject": WINDOW, "outcome": outcome, "outcome_at": at, "resource": None, "resource_at": None,
                            "facts": {}, "history_coverage": self.coverage(at, **changes)}, self.keys[observer])

    def test_the_word_complete_does_not_settle_a_check_that_was_not(self) -> None:
        clean = self.add(case.empty(self.plan), "first", "none", READ, True)
        early, half = "2026-01-01T11:01:00Z", "2026-01-01T10:30:00Z"
        for changes in ({"truncated": True}, {"intervals": []}, {"intervals": [{"start": START, "end": half}]},
                        {"intervals": [{"start": START, "end": half}], "through_at": half}):
            bundle = self.look(clean, "second", "cut", early, **changes)
            self.assertEqual(case.assess(bundle, digest(self.plan), REVIEW)["effects"][0]["outcome"], "ruled_out")
            code, message = self.gate(bundle)
            self.assertEqual((code, "does not rule it out for second" in message), (3, True), changes)

    def test_a_full_check_that_could_not_tell_keeps_the_gate_shut(self) -> None:
        clean = self.add(case.empty(self.plan), "first", "none", READ, True)
        for observer, at in (("first", "2026-01-01T11:06:00Z"), ("second", "2026-01-01T11:06:00Z"), ("second", READ)):
            code, message = self.gate(self.look(clean, observer, "cut", at))
            self.assertEqual((code, f"does not rule it out for {observer}" in message), (3, True))

    def test_an_observer_settles_its_own_earlier_check(self) -> None:
        bundle = self.add(case.empty(self.plan), "second", "cut", "2026-01-01T11:01:00Z", False)
        bundle = self.look(bundle, "second", "none", "2026-01-01T11:03:00Z")
        self.assertEqual(self.gate(self.add(bundle, "first", "none", READ, True)), (0, ""))

    def test_a_receipt_dated_after_the_review_is_reported_and_keeps_the_gate_shut(self) -> None:
        clean = self.add(case.empty(self.plan), "first", "none", READ, True)
        ahead = self.add(clean, "second", "error", LATE)
        report = case.assess(ahead, digest(self.plan), REVIEW)
        self.assertEqual(report["later_receipts"], [{"effect": "error", "observer": "second", "at": LATE,
                                                     "evidence": digest(ahead["receipts"][1]["body"])}])
        self.assertNotIn("later_receipts", case.assess(ahead, digest(self.plan), LATE))
        self.assertIn("later receipt  error  |  second", cli.summary(report))
        self.assertIn("left out of it", queue.render([{**report, "owner": "o", "offer": None, "revision": 1}], REVIEW).decode())
        self.assertEqual(self.gate(ahead), (3, "handoff-ledger: error is not ruled out: a receipt is dated after this review"))

    def test_a_later_receipt_about_another_effect_does_not_shut_the_gate(self) -> None:
        clean = self.add(case.empty(self.plan), "first", "none", READ, True)
        other = case.attest(clean, digest(self.plan), "upload", "first", LATE,
                            {"subject": {"job": "j"}, "outcome": "done", "outcome_at": LATE, "resource": None,
                             "resource_at": None, "facts": {}}, self.keys["first"])
        self.assertEqual(self.gate(other), (0, ""))

    def test_a_mark_keeps_the_gate_shut(self) -> None:
        self.plan = self.build(collectors={"asker": public(self.keys["collector"])})
        clean = self.add(case.empty(self.plan), "first", "none", READ, True)
        self.assertEqual(self.gate(clean), (3, "handoff-ledger: error is not ruled out: the receipts carry a mark"))

    def test_the_gate_refuses_what_it_cannot_answer(self) -> None:
        clean = self.add(case.empty(self.plan), "first", "none", READ, True)
        for effect, pin, reason in (("error", False, "needs --snapshot"), ("nope", True, "effect outside plan"),
                                    ("upload", True, "only an effect with history-absence-v1")):
            code, message = self.gate(clean, effect, pin)
            self.assertEqual(code, 1)
            self.assertIn(reason, message)

    def test_json_goes_to_one_stream_and_the_reason_to_the_other(self) -> None:
        cut = self.add(case.empty(self.plan), "first", "cut", READ, False)
        path = self.folder / "cut.json"
        write_json(path, cut)
        code, out, err = run("review", str(path), "--anchor", digest(self.plan), "--snapshot", digest(cut), "--at", REVIEW,
                             "--json", "--require-ruled-out", "error")
        self.assertEqual((code, json.loads(out)["effects"][0]["outcome"]), (3, "unknown"))
        self.assertIn("not ruled out", err)


class OutputNameTests(unittest.TestCase):
    def test_an_output_that_cannot_be_written_is_refused_before_anybody_is_asked(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        taken = folder / "taken.json"
        taken.write_text("{}", encoding="utf-8")
        for out, reason in ((taken, "refusing to overwrite"), (folder / "absent" / "new.json", "no such folder")):
            code, _, err = run("collect", "--bundle", str(folder / "not-even-read.json"), "--anchor", "a", "--effect", "e",
                               "--out", str(out), "--", "no-such-program")
            self.assertEqual(code, 2)
            self.assertIn(reason, err)


@unittest.skipUnless(importlib.util.find_spec("mcp") and not os.environ.get("FLIGHTRECORD_SKIP_TRANSPORT"),
                     "the MCP SDK is not installed, or the transport tests are switched off")
class FailureMessageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.keys = {"observer": Ed25519PrivateKey.generate(), "collector": Ed25519PrivateKey.generate()}
        for name, key in self.keys.items():
            (self.folder / f"{name}.pem").write_bytes(key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        self.plan = {"id": "export", "title": "Upload the export", "steward": "ops", "rules": case.RULES,
                     "collectors": {"asker": public(self.keys["collector"])},
                     "effects": [{"id": "upload", "title": "Uploaded", "profile": "jobs", "subject": {"job": "j"}}],
                     "profiles": {"jobs": {"observers": {"log-reader": public(self.keys["observer"])}, "witness": "actor",
                                           "resources": None, "fresh_for_ms": None, "outcomes": {"done": "confirmed"}}}}
        write_json(self.folder / "initial.json", case.empty(self.plan))

    def collect(self, reader: str, out: str, *more: str) -> subprocess.CompletedProcess[str]:
        tool, anchor = [sys.executable, "-B", "-m", "flightrecord"], digest(self.plan)
        initial, key = str(self.folder / "initial.json"), str(self.folder / "observer.pem")
        return subprocess.run([*tool, "collect", "--bundle", initial, "--anchor", anchor, "--effect", "upload", "--out",
                               str(self.folder / out), *more, "--", *tool, "provider", initial, "--anchor", anchor,
                               "--effect", "upload", "--kind", "command", "--observer", "log-reader", "--key", key,
                               "--state", str(self.folder / "state.json"), "--", sys.executable, "-c", reader],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)

    def test_a_failed_reading_says_why(self) -> None:
        asked = ("--collector", "asker", "--collector-key", str(self.folder / "collector.pem"))
        broken = "import sys; print('log file is locked', file=sys.stderr); sys.exit(7)"
        for number, more in enumerate(((), asked)):
            failed = self.collect(broken, f"broken-{number}.json", *more)
            self.assertEqual(failed.returncode, 1, failed.stderr)
            self.assertIn("the reader command exited with 7", failed.stderr)
            self.assertIn("log file is locked", failed.stderr)
            self.assertNotIn("TaskGroup", failed.stderr)
        # The reader's own words stay at the terminal. The note in the case holds no reason.
        self.assertNotIn("locked", json.dumps(read(self.folder / "broken-1.json")))
        unmapped = self.collect("import json; print(json.dumps({'outcome': 'finished'}))", "unmapped.json")
        self.assertIn("unknown native outcome", unmapped.stderr)

    def test_a_taken_output_name_does_not_use_up_a_number(self) -> None:
        good = "import json; print(json.dumps({'outcome': 'done'}))"
        (self.folder / "taken.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.collect(good, "taken.json").returncode, 2)
        self.assertFalse((self.folder / "state.json").exists())


if __name__ == "__main__":
    unittest.main()
