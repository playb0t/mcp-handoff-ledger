"""Measure two release histories that leave the same SQLite entry and the same Git ref."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

CHANNEL = "refs/heads/release"
OPERATION = "release-204"
CUT = 73
IDENTITY = {"GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z"}


def git(repo: Path, *args: str, data: str | None = None, readonly: bool = False) -> str:
    if readonly and args[0] not in {"rev-parse", "reflog"}:
        raise ValueError("unexpected reconciliation command")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(IDENTITY, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    proc = subprocess.run(["git", "-c", "core.logAllRefUpdates=true", *args], cwd=repo,
                          input=data, text=True, capture_output=True, env=env, timeout=15, check=True)
    return proc.stdout.strip()


def save(path: Path, obj: Any) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(obj, file, indent=2)
        file.write("\n")


def prepare(folder: Path) -> dict[str, str]:
    repo = folder / "repo"
    repo.mkdir()
    git(repo, "init", "--quiet", "--object-format=sha1")
    tree = git(repo, "mktree", data="")
    versions = {tag: git(repo, "commit-tree", tree, data=tag+"\n") for tag in ("base", "ours", "later")}
    git(repo, "update-ref", "--create-reflog", "-m", "fixture initial", CHANNEL, versions["base"])
    with sqlite3.connect(folder / "registry.sqlite") as db:
        db.execute("CREATE TABLE releases (operation TEXT PRIMARY KEY, artifact TEXT NOT NULL)")
    save(folder / "intent.json", {"operation": OPERATION, "artifact": versions["ours"], "channel": CHANNEL,
                                  "expected_ref": versions["base"]})
    return versions


def predecessor(activate: bool) -> None:
    folder = Path.cwd()
    intent = json.loads((folder / "intent.json").read_text(encoding="utf-8"))
    with sqlite3.connect(folder / "registry.sqlite") as db:
        db.execute("INSERT INTO releases VALUES (?, ?)", (intent["operation"], intent["artifact"]))
    if activate:
        git(folder / "repo", "update-ref", "-m", intent["operation"], CHANNEL,
            intent["artifact"], intent["expected_ref"])
    # The parent observes real process loss after commit, before any result is returned to B.
    os._exit(CUT)


def reconcile(folder: Path, consult_history: bool) -> dict[str, Any]:
    intent = json.loads((folder / "intent.json").read_text(encoding="utf-8"))
    uri = (folder / "registry.sqlite").resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        row = db.execute("SELECT artifact FROM releases WHERE operation = ?", (intent["operation"],)).fetchone()
    repo = folder / "repo"
    current = git(repo, "rev-parse", "--verify", CHANNEL, readonly=True)
    activation = "unknown"
    if consult_history:
        events = git(repo, "reflog", "show", "--format=%H%x09%gs", CHANNEL, readonly=True).splitlines()
        if f"{intent['artifact']}\t{intent['operation']}" in events:
            activation = "observed_in_local_reflog"
    return {"operation": intent["operation"], "registry_entry_matches": row == (intent["artifact"],),
            "past_channel_activation": activation, "current_revision": current,
            "current_is_requested_revision": current == intent["artifact"], "next_action": "review"}


def review_in_fresh_process(folder: Path, history: str) -> dict[str, Any]:
    proc = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--fixture-review", history],
                          cwd=folder, capture_output=True, text=True, timeout=30, check=True)
    return json.loads(proc.stdout)


def run_case(parent: Path, activate: bool) -> dict[str, Any]:
    name = "after_activation" if activate else "before_activation"
    folder = parent / name
    folder.mkdir()
    versions = prepare(folder)
    proc = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--fixture-child",
                           "after" if activate else "before"], cwd=folder, capture_output=True, timeout=30)
    if proc.returncode != CUT or proc.stdout:
        raise RuntimeError(f"unexpected predecessor exit in {name}: {proc.returncode} {proc.stderr!r}")
    repo = folder / "repo"
    git(repo, "update-ref", "-m", "later release", CHANNEL, versions["later"],
        versions["ours"] if activate else versions["base"])
    before = git(repo, "reflog", "show", "--format=%H%x09%gs", CHANNEL)
    limited = review_in_fresh_process(folder, "current")
    enriched = review_in_fresh_process(folder, "history")
    after = git(repo, "reflog", "show", "--format=%H%x09%gs", CHANNEL)
    with sqlite3.connect(folder / "registry.sqlite") as db:
        count = db.execute("SELECT COUNT(*) FROM releases").fetchone()[0]
    expected = "observed_in_local_reflog" if activate else "unknown"
    if (before != after or count != 1 or limited["current_revision"] != versions["later"]
            or not limited["registry_entry_matches"] or limited["current_is_requested_revision"]
            or enriched["past_channel_activation"] != expected):
        raise RuntimeError(f"{name}: independent observations disagree")
    return {"case": name, "cut_exit": proc.returncode, "registry_rows": count,
            "same_reflog_after_review": before == after, "without_history": limited, "with_history": enriched}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    internal = parser.add_mutually_exclusive_group()
    internal.add_argument("--fixture-child", choices=("before", "after"), help=argparse.SUPPRESS)
    internal.add_argument("--fixture-review", choices=("current", "history"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / "runs"
    if args.fixture_child or args.fixture_review:
        cwd = Path.cwd().resolve()
        if (cwd.parent.parent != root or not cwd.parent.name.startswith("release-")
                or cwd.name not in {"before_activation", "after_activation"}):
            parser.error("this internal mode requires a generated example directory")
    if args.fixture_child:
        predecessor(args.fixture_child == "after")
        return
    if args.fixture_review:
        print(json.dumps(reconcile(Path.cwd(), args.fixture_review == "history")))
        return
    root.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="release-", dir=root))
    cases = [run_case(folder, activate) for activate in (False, True)]
    if cases[0]["without_history"] != cases[1]["without_history"]:
        raise RuntimeError("the two visible inputs must produce identical limited decisions")
    save(folder / "result.json", {"profile": "local-release/git-sqlite/1", "cases": cases})
    for case in cases:
        print(f"{case['case']}: registry=committed, current=later, without history=unknown, "
              f"with history={case['with_history']['past_channel_activation']}")
    print("Evidence:", folder / "result.json")


if __name__ == "__main__":
    main()
