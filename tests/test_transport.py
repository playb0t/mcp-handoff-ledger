"""The tape over the real MCP stdio transport: the shipped collector asks a shipped provider process.

Skipped when the MCP SDK is not installed. `tests/test_wiring.py` covers the same code paths without it.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case, collect
from flightrecord.codec import digest, read, write_json
from flightrecord.release import registry_profile

ROOT = Path(__file__).resolve().parents[1]
SUBJECT = {"operation": "release-204", "artifact": "b-204", "registry": "release-registry"}


def pem(path: Path, key: Ed25519PrivateKey) -> Path:
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    return path


@unittest.skipUnless(importlib.util.find_spec("mcp") and not os.environ.get("FLIGHTRECORD_SKIP_TRANSPORT"),
                     "the MCP SDK is not installed, or the transport tests are switched off")
class TransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = self.folder / "registry.sqlite"
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("CREATE TABLE releases(operation TEXT PRIMARY KEY, artifact TEXT)")
            db.execute("INSERT INTO releases VALUES (?, ?)", (SUBJECT["operation"], SUBJECT["artifact"]))
            db.commit()
        self.observer, self.collector = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        public = lambda key: case.encode(key.public_key().public_bytes_raw())  # noqa: E731
        self.plan = {"id": "register-204", "title": "Register the build", "steward": "release-on-call",
                     "rules": case.RULES, "collectors": {"shift-collector": public(self.collector)},
                     "profiles": {"sqlite-registry/1": registry_profile(public(self.observer))},
                     "effects": [{"id": "register", "title": "Build registered", "profile": "sqlite-registry/1",
                                  "subject": SUBJECT}]}
        self.anchor = digest(self.plan)
        self.initial = self.folder / "initial.case.json"
        write_json(self.initial, case.empty(self.plan))
        self.state = self.folder / "registry-reader.state.json"
        self.observer_pem = pem(self.folder / "observer.pem", self.observer)
        self.collector_pem = pem(self.folder / "collector.pem", self.collector)

    def provider(self, with_state: bool = True) -> list[str]:
        command = [sys.executable, "-B", "-m", "flightrecord", "provider", str(self.initial), "--anchor", self.anchor,
                   "--effect", "register", "--kind", "sqlite", "--source", str(self.database),
                   "--key", str(self.observer_pem)]
        return [*command, "--state", str(self.state)] if with_state else command

    def ask(self, bundle: case.Doc) -> case.Doc:
        answered, problem = asyncio.run(collect.request(bundle, self.anchor, "register", self.provider(),
                                                        "shift-collector", self.collector))
        self.assertIsNone(problem)
        return answered

    def review(self, bundle: case.Doc) -> tuple[str, list[str]]:
        report = case.assess(bundle, self.anchor, case.now())
        return report["status"], sorted({m["kind"] for m in report["tape"]})

    def test_two_provider_processes_continue_one_tape_and_a_lost_state_shows(self) -> None:
        first = self.ask(read(self.initial))
        second = self.ask(first)
        numbered = sorted((r["body"] for r in second["receipts"]), key=lambda b: b["seq"])
        self.assertEqual([(b["seq"], b["prev"]) for b in numbered], [(1, None), (2, digest(numbered[0]))])
        self.assertEqual({n["body"]["challenge"] for n in second["requests"]}, {b["challenge"] for b in numbered})
        self.assertEqual(self.review(second), ("effects_confirmed", []))
        self.state.unlink()
        third = self.ask(second)
        self.assertEqual(self.review(third), ("needs_review", ["restart"]))

    def test_a_source_of_your_own_reaches_the_tape_from_the_command_line(self) -> None:
        log = self.folder / "jobs.jsonl"
        log.write_text('{"job": "export-417", "step": "upload", "status": "done"}\n', encoding="utf-8")
        reader = self.folder / "read_log.py"
        reader.write_text(
            "import json, sys\n"
            "subject = json.load(sys.stdin)\n"
            "rows = [json.loads(line) for line in open(sys.argv[1], encoding='utf-8')]\n"
            "hits = [r for r in rows if r['job'] == subject['job'] and r['step'] == 'upload' and r['status'] == 'done']\n"
            "print(json.dumps({'outcome': 'done' if hits else 'absent', 'facts': {'matching_lines': str(len(hits))}}))\n",
            encoding="utf-8")
        public = lambda key: case.encode(key.public_key().public_bytes_raw())  # noqa: E731
        plan = {"id": "export-417", "title": "Render the export and upload it", "steward": "export-team",
                "rules": case.RULES, "collectors": {"shift-collector": public(self.collector)},
                "profiles": {"job-log/1": {"observers": {"log-reader": public(self.observer)}, "witness": "actor",
                                           "resources": None, "fresh_for_ms": None,
                                           "outcomes": {"done": "confirmed", "absent": "unknown"}}},
                "effects": [{"id": "upload", "title": "Export uploaded", "profile": "job-log/1",
                             "subject": {"job": "export-417"}}]}
        anchor, initial, out = digest(plan), self.folder / "own.case.json", self.folder / "own.observed.json"
        write_json(initial, case.empty(plan))
        state = self.folder / "log-reader.state.json"
        tool = [sys.executable, "-B", "-m", "flightrecord"]
        run = subprocess.run([*tool, "collect", "--bundle", str(initial), "--effect", "upload", "--anchor", anchor,
                              "--collector", "shift-collector", "--collector-key", str(self.collector_pem),
                              "--out", str(out), "--", *tool, "provider", str(initial), "--anchor", anchor,
                              "--effect", "upload", "--kind", "command", "--observer", "log-reader",
                              "--key", str(self.observer_pem), "--state", str(state), "--source", str(log),
                              "--", sys.executable, str(reader), str(log)],
                             cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = case.assess(read(out), anchor, case.now())
        self.assertEqual((report["status"], report["tape"], report["receipt_form"]), ("effects_confirmed", [], "numbered"))
        self.assertEqual(read(out)["receipts"][0]["body"]["facts"], {"matching_lines": "1"})

    def test_the_command_line_notes_a_request_that_got_no_numbered_answer(self) -> None:
        out = self.folder / "observed.json"
        run = subprocess.run([sys.executable, "-B", "-m", "flightrecord", "collect", "--bundle", str(self.initial),
                              "--effect", "register", "--anchor", self.anchor, "--collector", "shift-collector",
                              "--collector-key", str(self.collector_pem), "--out", str(out), "--",
                              *self.provider(with_state=False)], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("request unanswered", run.stderr)
        noted = read(out)
        self.assertEqual((len(noted["receipts"]), [n["body"]["receipt"] for n in noted["requests"]]), (0, [None]))
        self.assertEqual(self.review(noted), ("needs_review", ["unanswered"]))


if __name__ == "__main__":
    unittest.main()
