"""Read-only observers for a local release registry and a Git channel.

The registry uses releases(operation TEXT PRIMARY KEY, artifact TEXT). The Git
observer trusts local reflog writers to use the operation ID as the entry message.
"""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import subprocess
from contextlib import closing

from . import case


def registry_profile(public_key: str) -> case.Doc:
    return {"observers": {"registry-reader": public_key}, "witness": "actor",
            "outcomes": {"row_matches": "confirmed", "unresolved": "unknown"},
            "resources": None, "fresh_for_ms": None}


def channel_profile(public_key: str) -> case.Doc:
    return {"observers": {"channel-reader": public_key}, "witness": "actor",
            "outcomes": {"activation_recorded": "confirmed", "unresolved": "unknown"},
            "resources": {"desired": "matches", "another": "different", "unavailable": "unknown"},
            "fresh_for_ms": 60000}


def observe_registry(database: Path, subject: dict[str, str]) -> case.Doc:
    case.fields(subject, "operation artifact registry")
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        row = db.execute("SELECT artifact FROM releases WHERE operation=?", (subject["operation"],)).fetchone()
    return {"subject": subject, "outcome": "row_matches" if row == (subject["artifact"],) else "unresolved",
            "outcome_at": case.now(), "resource": None, "resource_at": None,
            "facts": {"lookup": "absent" if row is None else "present"}}


def observe_channel(repository: Path, subject: dict[str, str], *, history: bool) -> case.Doc:
    case.fields(subject, "operation artifact channel repository")
    ref = subject["channel"]
    case.require(ref.startswith("refs/heads/"), "expected full branch ref")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def invoke(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "--no-pager", "-c", "core.fsmonitor=false", "-c", "log.showSignature=false", *args],
                              cwd=repository, env=env, text=True,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=15)

    if invoke("check-ref-format", ref).returncode:
        raise ValueError("invalid channel ref")
    current = invoke("rev-parse", "--verify", "--end-of-options", ref)
    resource_at = case.now()
    revision = current.stdout.strip() if current.returncode == 0 else None
    facts = {"history": "not_requested"}
    if revision:
        facts["current_revision"] = revision
    observed = False
    if history:
        log = invoke("reflog", "show", "--format=%H%x09%gs", ref)
        observed = log.returncode == 0 and f"{subject['artifact']}\t{subject['operation']}" in log.stdout.splitlines()
        facts["history"] = "positive_match" if observed else "no_positive_match" if log.returncode == 0 else "unavailable"
    resource = "unavailable" if revision is None else "desired" if revision == subject["artifact"] else "another"
    return {"subject": subject, "outcome": "activation_recorded" if observed else "unresolved",
            "outcome_at": case.now(), "resource": resource, "resource_at": resource_at, "facts": facts}
