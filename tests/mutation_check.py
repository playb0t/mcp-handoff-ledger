"""Mutation proof: break one rule of the evaluator at a time and require the test suite to notice.

    python tests/mutation_check.py

Each mutant is one textual change to one file of the package, applied to a temporary copy of the checkout.
A mutant is killed when the unit suite fails on that copy. A survivor means a rule that no test guards;
the script then exits 1. A mutant whose target text is no longer in the file is reported as stale and also
fails the run, so the list cannot rot silently.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CASE = "flightrecord/case.py"
MUTANTS: list[tuple[str, ...]] = [
    ("gap in the numbers is ignored", 'if body["seq"] > expected:', "if False:"),
    ("a link to the previous receipt is not checked", 'if body["prev"] not in previous:', "if False:"),
    ("an unanswered request is not marked",
     'mark(observer, "unanswered", f"asked at {note[\'asked_at\']}, no receipt was accepted")', "pass"),
    ("an accepted receipt missing from the file is not marked",
     'mark(observer, "missing", "a receipt the collector accepted is not in the file")', "pass"),
    ("the challenge is not compared", 'body["challenge"] != note["challenge"]', "False"),
    ("the time bracket is not checked",
     'if not earliest <= instant(body["at"]) <= instant(note["accepted_at"]) + SKEW:', "if False:"),
    ("the clock allowance is unbounded", "SKEW = timedelta(seconds=5)", "SKEW = timedelta(days=5)"),
    ("every case is labelled legacy", 'return "mixed" if CHAINED in kinds else "unnumbered"', 'return "legacy"'),
    ("a reply confirms under the current rules too", 'and witness == "caller" and "rules" in plan:',
     'and witness == "caller" and "rules" not in plan:'),
    ("request notes are not checked for gaps", 'if note["seq"] > expected:', "if False:"),
    ("request notes are not checked for links", 'if note["prev"] not in previous:', "if False:"),
    ("two notes with one number are not a fork", 'mark(collector, "note_fork", "two request notes carry the same number")', "pass"),
    ("a note dated after the review time is accepted", "if latest is not None and max(dated) > latest:", "if False:"),
    ("an old reading under a fresh stamp is accepted", 'elif instant(body["outcome_at"]) < earliest or (body["resource_at"] is not None',
     'elif False and (body["resource_at"] is not None'),
    ("the held head need not be on the tape", 'if note["head"] is not None and not follows(body, note["head"]):', "if False:"),
    ("a plain receipt under a collector is accepted",
     'mark(body["observer"], "unchained", "a receipt without a number in a plan that names a collector")', "pass"),
    ("a new run is not a mark", 'mark(observer, "restart", "the observer started a new run after a receipt in the file")', "pass"),
    ("a numbered receipt may ride on a legacy plan", 'require("rules" in plan, "a numbered receipt needs a plan that carries the current rules")', "pass"),
    ("a plan under the rules need not declare a witness", 'require(not ruled, f"profile {key} declares no witness class")', "pass"),
    ("tapes are grouped by observer name", 'key = observer_key(plan, body["effect"], body["observer"])',
     'key = body["observer"]'),
    ("a receipt without a request note is not marked", "if digest(body) not in answered:", "if False:"),
    ("two receipts after one receipt are not a fork", "if any(count > 1 for count in followers.values()):",
     "if False:"),
    ("two receipts with one number are not a fork", 'mark(observer, "fork", "two receipts carry the same number")', "pass"),
    ("any restart counts as linked", 'if body["prev"] in own:', "if True:"),
    ("a signed history gap does not block completion",
     '    elif history_gaps:\n        status = "open"\n', ""),
    ("tape marks do not change the status",
     'for r in rows) or marks:', "for r in rows):"),
    ("a forged request note is accepted", 'raise ValueError("invalid collector signature") from exc', "pass"),
    ("one receipt may answer two requests", 'if note["receipt"] in answered:', "if False:"),
    ("a reply confirms", 'if outcome == "confirmed" and witness == "caller" and "rules" in plan:', "if False:"),
    ("a state requirement ignores a different reading", '"different": "ruled_out", "conflict": "conflict"',
     '"different": "unknown", "conflict": "conflict"'),
    ("state outcome cites occurrence time", "outcome_time = resource_time", "outcome_time = latest_time"),
    ("blind states are not computed", 'SIGHT = ("confirmed", "repeated", "ruled_out")', 'SIGHT = ("confirmed",)'),
    ("a new plan need not carry the rules", "require(\"rules\" in plan, 'a new plan carries", "require(True, 'a new plan carries"),
    ("a request note of another plan is accepted",
     'require(note["type"] == REQUEST and note["plan"] == anchor, "request note belongs to another plan or format")', "pass"),
    ("an acceptance may be dated before its request", 'instant(note["accepted_at"]) >= asked),', "True),"),
    ("an acceptance time without a receipt is accepted",
     'require((note["receipt"] is None) == (note["accepted_at"] is None), "acceptance needs a receipt and a time")', "pass"),
    ("a note from a collector outside the plan is accepted",
     'require(name(note["collector"]) in collectors, "request note from a collector outside the plan")', "pass"),
    ("a duplicate request note is accepted", 'require(identity not in held, "duplicate request note")', "pass"),
    ("a request-note number is unchecked",
     'require(type(note["seq"]) is int and 1 <= note["seq"] <= 10_000_000, "invalid request-note number")', "pass"),
    ("a note challenge is unchecked", 'require(is_challenge(note["challenge"]), "invalid challenge")', "pass"),
    ("a receipt challenge is unchecked",
     'require(body["challenge"] is None or is_challenge(body["challenge"]), "invalid challenge")', "pass"),
    ("a receipt number is unchecked",
     'require(type(body["seq"]) is int and 1 <= body["seq"] <= 10_000_000, "invalid sequence number")', "pass"),
    ("request notes may ride on a legacy plan",
     'require("rules" in bundle["plan"] or "requests" not in bundle, "request notes need a plan that carries the current rules")', "pass"),
    ("a state requirement may ride on a legacy plan",
     'require(ruled, "a state requirement needs a plan that carries the current rules")', "pass"),
    ("note 1 may point at an earlier note", 'mark(collector, "note_link", "request note 1 points at an earlier note")', "pass"),
    ("the held receipt is the oldest accepted one",
     'return max(accepted, key=lambda n: (instant(n["accepted_at"]), n["seq"], n["receipt"]))["receipt"]',
     'return min(accepted, key=lambda n: (instant(n["accepted_at"]), n["seq"], n["receipt"]))["receipt"]'),
    ("an old resource reading under a fresh stamp is accepted", 'and instant(body["resource_at"]) < earliest):', "and False):"),
    ("the accepted receipt may be for another effect", 'or body["effect"] != note["effect"]', "or False"),
    ("the accepted receipt may be from another observer key",
     'or observer_key(plan, body["effect"], body["observer"]) != observer_key(plan, note["effect"], observer):', "or False:"),
    ("two disagreeing fresh readings are not a conflict", '"conflict": "conflict"}.get(', '"conflict": "unknown"}.get('),
    ("two runs that start from nothing are not a mark",
     'if sum(1 for first in starts if first["prev"] is None or first["seq"] > 1) > 1:', "if False:"),
    ("the notes of one collector are numbered per observer",
     'line = [e["body"] for e in bundle.get("requests", []) if e["body"]["collector"] == collector]',
     'line = [e["body"] for e in bundle.get("requests", []) if e["body"]["collector"] == collector and e["body"]["observer"] == request["observer"]]'),
    ("the provider does not check where its state file is", "        outside(source, state_path)", "        pass",
     "flightrecord/provider.py"),
    ("the provider keeps a state file for a legacy plan",
     'case.require("rules" in seed["plan"], "a numbered tape needs a plan that carries the current rules")', "pass",
     "flightrecord/provider.py"),
    ("the provider takes another observer's state", 'state["plan"] == anchor and state["observer"] == observer',
     'state["plan"] == anchor', "flightrecord/provider.py"),
    ("the provider takes a damaged state",
     'case.require(type(state["seq"]) is int and state["seq"] >= 1 and case.is_digest(state["head"]),', "case.require(True,",
     "flightrecord/provider.py"),
    ("a state path that extends the source's name is allowed",
     "and folded(Path(written.name)).startswith(folded(Path(observed.name)))),", "and False),",
     "flightrecord/provider.py"),
    ("blind states of a state requirement are not computed",
     'unseen = [f"resource:{state}" for state in ("matches", "different") if state not in image]', "unseen = []"),
    ("the collector accepts a receipt without its challenge",
     'case.require(body["type"] == case.CHAINED and body["challenge"] == asked["challenge"]',
     'case.require(body["type"] == case.CHAINED', "flightrecord/collect.py"),
    ("the collector key need not match the plan",
     'case.require(case.encode(key.public_key().public_bytes_raw()) == bundle["plan"]["collectors"][collector],',
     "case.require(True,", "flightrecord/collect.py"),
    ("the queue treats a reordered file as news", "if held(joined) != held(old):", "if canonical(joined) != canonical(old):",
     "flightrecord/queue.py"),
    ("the queue cannot rank an acknowledged case", '"acknowledged_only": 2, ', "", "flightrecord/queue.py"),
    ("a failed reader is read as an observation",
     'case.require(run.returncode == 0, f"the reader command exited with {run.returncode}")', "pass",
     "flightrecord/provider.py"),
    ("a reader may print fields of its own",
     'and set(printed) <= {"outcome", "facts", "resource", "outcome_at", "resource_at", "history_coverage"},', "and True,",
     "flightrecord/provider.py"),
    ("a reader may leave the outcome out", 'case.require(isinstance(printed, dict) and "outcome" in printed',
     "case.require(isinstance(printed, dict)", "flightrecord/provider.py"),
    ("any key may serve a source of your own",
     'case.require(observers.get(observer_name) == public, "the key is not that observer\'s key in the plan")', "pass",
     "flightrecord/provider.py"),
    ("a source of your own needs no observer name",
     'case.require(observer_name is not None, "name the observer of your profile with --observer")', "pass",
     "flightrecord/provider.py"),
    ("the error for a value that is not text names no field",
     "f\"expected nonempty printable text for '{key}': values in a subject, in facts and in a mapping \"",
     '"expected nonempty printable text; "'),
    ("truncated coverage counts as proof", 'coverage["status"] != "complete" or coverage["truncated"]', 'coverage["status"] != "complete"'),
    ("incomplete status counts as proof", 'coverage["status"] != "complete" or coverage["truncated"]', 'coverage["truncated"]'),
    ("a shifted window counts as proof", 'if instant(coverage["from_at"]) != start or instant(coverage["through_at"]) != end:', "if False:"),
    ("a hole between intervals is ignored", "        if left > cursor:\n            break\n", ""),
    ("absence without proof is accepted", 'require(proves_history_absence(body.get("history_coverage"), effect["subject"]),', "require(True,"),
    ("a non-positive result may omit coverage", 'require(optional, "history coverage required for a non-positive observation")', "pass"),
    ("a later gap is ignored", 'outcome == "ruled_out" and not can_rule_out', "False"),
    ("any coverage sets the flag", 'rows[-1]["coverage_admits_absence"] = can_rule_out', 'rows[-1]["coverage_admits_absence"] = bool(latest_history)'),
    ("the flag follows the outcome", 'rows[-1]["coverage_admits_absence"] = can_rule_out', 'rows[-1]["coverage_admits_absence"] = outcome == "ruled_out"'),
    ("a caller may witness absence", 'require(profiles[effect["profile"]].get("witness") in {"actor", "independent"},\n                    "history absence needs', 'require(True,\n                    "history absence needs'),
    ("the subject window may be reversed", 'instant(subject["start"]) < instant(subject["end"]),', "True,"),
    ("one good reader hides another's gap", "can_rule_out = bool(latest_history) and all(", "can_rule_out = bool(latest_history) and any("),
    ("a conflict names only one side", 'in {"confirmed", "repeated", "ruled_out"}]', 'in {"ruled_out"}]'),
    ("a receipt left out of the review is not reported", '        report["later_receipts"] = sorted(', '        _ = sorted('),
    ("an absence gate ignores the outcome", 'if row["outcome"] != "ruled_out":', "if False:"),
    ("an absence gate ignores a gap", 'if any(gap["effect"] == effect_id for gap in report.get("history_gaps", [])):', "if False:"),
    ("an absence gate ignores unsettled observers", 'elif row["unsettled_observers"]:', "elif False:"),
    ("a full check that could not tell counts as settled", 'if not all(profile["outcomes"][body["outcome"]] == "ruled_out"\n', 'if not all(True\n'),
    ("an observer's first check decides", 'last = max(instant(body["history_coverage"]["checked_at"]) for body in own)', 'last = min(instant(body["history_coverage"]["checked_at"]) for body in own)'),
    ("an absence gate ignores the marks", 'if report["tape"]:', "if False:"),
    ("an absence gate ignores a later receipt",
     'if any(receipt["effect"] == effect_id for receipt in report.get("later_receipts", [])):', "if False:"),
    ("an absence gate needs no snapshot", "args.require_ruled_out is None or args.snapshot is not None", "True",
     "flightrecord/cli.py"),
    ("an absence gate always passes", "return 3 if reasons else 0", "return 0", "flightrecord/cli.py"),
    ("the output name is checked after the observer signed", "            writable(args.out)\n", "", "flightrecord/cli.py"),
    ("an interval may leave the window", 'require(start <= instant(interval["start"]) < instant(interval["end"]) <= end,', "require(True,"),
]


def suite_fails(checkout: Path) -> bool:
    # The transport tests start provider processes and guard no rule the other tests do not guard.
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=checkout,
                         capture_output=True, text=True, env={**os.environ, "FLIGHTRECORD_SKIP_TRANSPORT": "1"})
    return run.returncode != 0


def main() -> int:
    sources: dict[str, str] = {}
    killed, survivors, stale = 0, [], []
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "checkout"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "runs", "__pycache__", "*.egg-info", "build"))
        if suite_fails(copy):
            print("the suite fails on the unmodified copy; nothing was measured")
            return 1
        for label, before, after, *where in MUTANTS:
            name = where[0] if where else CASE
            source = sources.setdefault(name, (ROOT / name).read_text(encoding="utf-8"))
            if source.count(before) != 1:
                stale.append(label)
                continue
            target = copy / name
            target.write_text(source.replace(before, after), encoding="utf-8", newline="\n")
            if suite_fails(copy):
                killed += 1
            else:
                survivors.append(label)
            target.write_text(source, encoding="utf-8", newline="\n")
    print(f"mutants: {len(MUTANTS)}  killed: {killed}  survived: {len(survivors)}  stale: {len(stale)}")
    for label in survivors:
        print(f"  survived: {label}")
    for label in stale:
        print(f"  stale: {label}")
    return 1 if survivors or stale else 0


if __name__ == "__main__":
    sys.exit(main())
