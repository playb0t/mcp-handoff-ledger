"""Exit codes of the command line, the strict reader and the native observers."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from flightrecord import case, cli, queue, release
from flightrecord.codec import digest, publish, read, write_json

SAMPLES = Path(cli.__file__).parent / "samples"


def run(*args: str, stdout: io.TextIOBase | None = None) -> tuple[int, str, str]:
    out = stdout or io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(args))
    return code, "" if stdout else out.getvalue(), err.getvalue()


class StrictReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def reject(self, raw: bytes) -> None:
        path = self.folder / "input.json"
        path.write_bytes(raw)
        with self.assertRaises(ValueError):
            read(path)
        path.unlink()

    def test_reader_rejects_ambiguous_json(self) -> None:
        self.reject(b'{"a":1,"a":2}')
        self.reject(b'{"a":1.5}')
        self.reject(b'{"a":NaN}')
        self.reject('{"ключ":1}'.encode("utf-8"))
        self.reject(b'\xff\xfe{"a":1}')
        self.reject(b'{"a":1')

    def test_publish_names_the_file_it_refuses_to_replace(self) -> None:
        target = self.folder / "out.json"
        write_json(target, {"a": 1})
        with self.assertRaisesRegex(FileExistsError, "refusing to overwrite"):
            publish(target, b"{}")
        self.assertEqual(read(target), {"a": 1})
        self.assertEqual([p.name for p in self.folder.iterdir()], ["out.json"])


class CommandLineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pins = read(SAMPLES / "pins.json")

    def test_bundled_examples_review_cleanly(self) -> None:
        code, out, _ = run("example", "before")
        self.assertEqual(code, 0)
        self.assertIn("open", out)
        self.assertIn("shipped with the package", out)
        self.assertIn("effects_confirmed", run("example", "after")[1])

    def test_exit_codes(self) -> None:
        before = self.pins["before"]
        sample = str(SAMPLES / "before.json")
        self.assertEqual(run("review", sample, "--anchor", before["anchor"], "--at", before["at"])[0], 0)
        self.assertEqual(run("review", sample, "--anchor", before["anchor"], "--at", before["at"],
                             "--require-complete")[0], 3)
        self.assertEqual(run("review", sample, "--anchor", self.pins["after"]["anchor"])[0], 1)
        self.assertEqual(run("review", str(self.folder / "absent.json"), "--anchor", before["anchor"])[0], 2)
        altered = read(SAMPLES / "before.json")
        altered["receipts"][0]["body"]["facts"]["extra"] = "added"
        path = self.folder / "altered.json"
        path.write_text(json.dumps(altered), encoding="utf-8")
        code, _, err = run("review", str(path), "--anchor", before["anchor"])
        self.assertEqual((code, err.strip()), (1, "handoff-ledger: invalid observer signature"))

    def test_title_the_terminal_cannot_encode_still_reviews(self) -> None:
        plan = read(SAMPLES / "before.json")["plan"]
        plan = {**plan, "title": "日本 release"}
        path = self.folder / "case.json"
        write_json(path, case.empty(plan))
        raw = io.BytesIO()
        narrow = io.TextIOWrapper(raw, encoding="ascii")
        code, _, _ = run("review", str(path), "--anchor", digest(plan), stdout=narrow)
        narrow.flush()
        self.assertEqual(code, 0)
        self.assertIn(b"release", raw.getvalue())

    def test_assignment_never_creates_a_queue(self) -> None:
        db = self.folder / "typo.sqlite"
        code, _, _ = run("queue", "--db", str(db), "accept", "nope", "--actor", "a", "--revision", "1")
        self.assertEqual(code, 2)
        self.assertFalse(db.exists())

    def test_listing_escapes_the_revision(self) -> None:
        page = queue.render([{"case": "c", "revision": "<b>1</b>", "title": "t", "status": "open", "owner": "o",
                              "offer": None, "effects": []}], "2026-01-01T00:00:00Z")
        self.assertNotIn(b"<b>1</b>", page)


class RegistryObserverTests(unittest.TestCase):
    def test_registry_row_decides_the_outcome(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        database = folder / "registry.sqlite"
        with contextlib.closing(sqlite3.connect(database)) as db:
            db.execute("CREATE TABLE releases (operation TEXT PRIMARY KEY, artifact TEXT NOT NULL)")
            db.execute("INSERT INTO releases VALUES ('op-1', 'build-a')")
            db.commit()
        subject = {"operation": "op-1", "artifact": "build-a", "registry": "local"}
        self.assertEqual(release.observe_registry(database, subject)["outcome"], "row_matches")
        other = {**subject, "artifact": "build-b"}
        self.assertEqual(release.observe_registry(database, other)["outcome"], "unresolved")
        absent = {**subject, "operation": "op-2"}
        self.assertEqual(release.observe_registry(database, absent)["facts"], {"lookup": "absent"})


if __name__ == "__main__":
    unittest.main()
