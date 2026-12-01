"""Cross-process regression cases from the original recorder specification."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / "recorder-v0.1"
sys.path.insert(0, str(LEGACY))

from archive import replay
from client_a import read
from recorder import CHANNEL, EIGHT, Registrar, utc
from run import process, recover_reads, write
from verify import verify


class RecorderRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.node = shutil.which("node")
        if self.node is None:
            self.skipTest("recorder integration requires Node.js 22.18+")
        self.device = Registrar("L2")
        self.profile = read(ROOT / "spec/examples/profile.json")
        self.profile["public_key_raw_base64url"] = self.device.public_key()
        write(self.folder / "profile.json", self.profile)
        self.record = self.folder / "record.json"

    def start_a(self, *, mismatch: bool = False) -> int:
        with process([sys.executable, "-B", str(LEGACY / "client_a.py")], self.folder,
                     {"FR_START": self.device.tokens["start"]}) as (proc, outgoing):
            frame = outgoing()
            self.assertEqual(len(read(self.record)["chain"]), 1)
            self.device.advance(20)
            request = frame["request"].copy()
            if mismatch:
                request["challenge"] = "AAAAAAAAAAAAAAAAAAAAAA"
            ack = self.device.dispatch("A", frame["credential"], request)
            proc.stdin.write(json.dumps({"response": ack, "received_at": utc(25)}) + "\n")
            proc.stdin.flush()
            return proc.wait(timeout=10)

    def test_ack_persisted_replayed_and_handed_to_b(self) -> None:
        self.assertEqual(self.start_a(), 0)
        prefix = read(self.folder / "intent.json")
        record = read(self.record)
        self.assertEqual(record["chain"][1]["body"]["response"]["payload"]["kind"], "start_ack")
        self.assertEqual(replay(record, prefix, self.profile), [])
        b = self.folder / "successor"
        b.mkdir()
        shutil.copyfile(self.record, b / "record.json")
        write(b / "profile.json", self.profile)
        self.device.advance(100)
        with process([self.node, str(LEGACY / "client_b.mts")], b,
                     {"FR_READ": self.device.tokens["read"], "FR_CLOCK": utc(100)}) as (proc, outgoing):
            methods = []
            while (frame := outgoing()) is not None:
                req = frame["request"]
                methods.append(req["method"])
                self.device.advance(self.device.now + 1)
                reply = self.device.dispatch("B", frame["credential"], req)
                proc.stdin.write(json.dumps({"response": reply, "received_at": utc(self.device.now)}) + "\n")
                proc.stdin.flush()
            self.assertEqual(proc.wait(timeout=10), 0)
        self.assertEqual(methods, ["read_channel", "read_operation", "read_operation"])
        reports = replay(read(b / "record.json"), prefix, self.profile)
        self.assertEqual(reports[-1]["current_resource"], "CONFIRMED_OWN")

    def test_ack_for_a_different_request_is_not_published(self) -> None:
        self.assertNotEqual(self.start_a(mismatch=True), 0)
        self.assertEqual(read(self.record), read(self.folder / "intent.json"))

    def test_silent_channel_expires_and_new_channel_reads_idle(self) -> None:
        original = read(ROOT / "spec/examples/intent.json")
        write(self.record, original)
        attempts = []
        methods = []

        def attempt(head: str | None) -> tuple[int, int]:
            attempts.append(head)
            config = {"FR_READ": self.device.tokens["read"], "FR_CLOCK": utc(300),
                      "FR_OBJECTIVE": "cancel", "FR_REPLY_TIMEOUT_MS": "150"}
            if head:
                config["FR_RESUME_HEAD"] = head
            with process([self.node, str(LEGACY / "client_b.mts")], self.folder, config) as (proc, outgoing):
                frame = outgoing()
                methods.append(frame["request"]["method"])
                if head:
                    proc.stdin.write(json.dumps({"response": {"status": "idle"}, "received_at": utc(302)}) + "\n")
                    proc.stdin.flush()
                self.assertIsNone(outgoing())
                return proc.pid, proc.wait(timeout=10)

        recover_reads(attempt, self.record, original, self.profile)
        record = read(self.record)
        self.assertEqual(methods, ["read_channel", "read_channel"])
        self.assertEqual(attempts, [None, record["chain"][2]["entry_hash"]])
        self.assertEqual(record["chain"][1]["body"]["error"]["code"], "reply_timeout")
        self.assertEqual(record["chain"][2]["body"]["next_action"], {"kind":"read_again"})
        self.assertEqual(record["chain"][-1]["body"]["next_action"], {"kind":"await_human_review"})
        report = verify(self.record, ROOT / "spec/examples/intent.json", self.folder / "profile.json", None)
        self.assertEqual([d["current_resource"] for d in report["decisions"]], ["UNKNOWN", "UNKNOWN"])
        self.assertTrue(all(d["missing_evidence"] for d in report["decisions"]))

    def test_lost_cancel_reply_is_reconciled_without_another_mutation(self) -> None:
        self.check_lost_control_response(replaced=False)

    def test_lost_refusal_reads_history_then_foreign_resource(self) -> None:
        self.check_lost_control_response(replaced=True)

    def check_lost_control_response(self, *, replaced: bool) -> None:
        original = read(ROOT / "spec/examples/intent.json")
        write(self.record, original)
        intent = original["chain"][0]["body"]
        self.device.start("ch-2", intent["operation_id"], intent["owner_binding"],
                          intent["intent_hash"], intent["canonical_params"])
        if replaced:
            self.device.schedule(EIGHT + 10, lambda: self.device.technician(CHANNEL))
            self.device.advance(EIGHT - 93)
        else:
            self.profile.update(extended_reader=True, profile_id="local-registry-extensions/v1")
        (self.folder / "profile.json").write_text(json.dumps(self.profile), encoding="utf-8")
        methods = []

        def attempt(head: str | None) -> tuple[int, int]:
            config = {"FR_CLOCK": utc(self.device.now), "FR_OBJECTIVE": "cancel",
                      "FR_READ": self.device.tokens["read"], "FR_CANCEL": self.device.tokens["cancel"]}
            if head:
                config["FR_RESUME_HEAD"] = head
            with process([self.node, str(LEGACY / "client_b.mts")], self.folder, config) as (proc, outgoing):
                while (frame := outgoing()) is not None:
                    req = frame["request"]
                    methods.append(req["method"])
                    tick = EIGHT + 20 if replaced and req["method"] == "cancel_if_current" else self.device.now + 1
                    self.device.advance(tick)
                    reply = self.device.dispatch("B", frame["credential"], req)
                    if req["method"] == "cancel_if_current":
                        proc.stdin.close()
                    else:
                        proc.stdin.write(json.dumps({"response": reply, "received_at": utc(self.device.now)}) + "\n")
                        proc.stdin.flush()
                return proc.pid, proc.wait(timeout=10)

        recover_reads(attempt, self.record, original, self.profile)
        decisions = replay(read(self.record), original, self.profile)
        state = "completed" if replaced else "cancelled"
        self.assertEqual([r["original_operation"] for r in decisions], ["active", "unknown", state])
        self.assertEqual(decisions[-1]["current_resource"], "FOREIGN" if replaced else "UNKNOWN")
        self.assertEqual(methods.count("cancel_if_current"), 1)
        self.assertEqual(read(self.record)["chain"][-1]["body"]["outcome"], "confirmed_" + state)
        self.assertEqual(sum(e["applied"] for e in self.device.events if e["kind"] == "conditional_decision"),
                         0 if replaced else 1)
