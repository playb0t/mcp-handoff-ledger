"""MCP stdio adapter for one operator-bound, read-only native evidence source."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import case
from .codec import digest, read
from .release import channel_profile, observe_channel, observe_registry, registry_profile


def load_state(path: Path, anchor: str, observer: str) -> case.Doc | None:
    """The observer's own memory of its tape: run, last number, last receipt digest."""
    if not path.exists():
        return None
    state = json.loads(path.read_text(encoding="utf-8"))
    case.fields(state, "plan observer run seq head")
    case.require(state["plan"] == anchor and state["observer"] == observer,
                 "observer state belongs to another plan or observer")
    case.require(type(state["seq"]) is int and state["seq"] >= 1 and case.is_digest(state["head"]),
                 "observer state is damaged")
    case.name(state["run"])
    return state


def save_state(path: Path, state: case.Doc) -> None:
    """Replace the state file in one step, so a crash leaves the old state or the new one."""
    scratch = path.with_name(path.name + ".next")
    scratch.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    os.replace(scratch, path)


def outside(source: Path, state_path: Path) -> None:
    """The observer never writes into what it observes: its state file sits outside the source."""
    def folded(path: Path) -> str:
        return os.path.normcase(str(path))  # two spellings of one file on a case-insensitive file system

    observed = source.resolve()
    resolved = state_path.resolve()
    for written in (resolved, resolved.with_name(resolved.name + ".next")):
        # Not the source, not inside it, and not a neighbour whose name extends the source's name
        # (a database keeps its journal and write-ahead files under such names).
        case.require(folded(observed) not in {folded(path) for path in (written, *written.parents)}
                     and not (folded(written.parent) == folded(observed.parent)
                              and folded(Path(written.name)).startswith(folded(Path(observed.name)))),
                     "observer state must live outside the observed source")


def link(state: case.Doc | None, challenge: str | None, head: str | None) -> case.Doc:
    """The tape fields of the next receipt. Without state this is a new run that names the head it was told."""
    if state is None:
        return {"seq": 1, "prev": head, "challenge": challenge, "run": "run-" + secrets.token_hex(8)}
    return {"seq": state["seq"] + 1, "prev": state["head"], "challenge": challenge, "run": state["run"]}


def observe(seed: case.Doc, anchor: str, effect_id: str, observer: str, native: case.Doc, private: Ed25519PrivateKey,
            state_path: Path | None, challenge: str | None = None, head: str | None = None) -> case.Doc:
    """Sign one reading. With a state file the receipt is the next link of this observer's tape."""
    if state_path is None:
        return case.attest(seed, anchor, effect_id, observer, case.now(), native, private)["receipts"][0]
    case.require(head is None or case.is_digest(head), "invalid head digest")
    chain = link(load_state(state_path, anchor, observer), challenge, head)
    receipt = case.attest(seed, anchor, effect_id, observer, case.now(), native, private, chain)["receipts"][0]
    save_state(state_path, {"plan": anchor, "observer": observer, "run": chain["run"], "seq": chain["seq"],
                            "head": digest(receipt["body"])})
    return receipt


READER_SECONDS = 30


def read_command(reader: list[str], subject: case.Doc) -> case.Doc:
    """Run the operator's own reader and take its one observation.

    The reader gets the effect's subject as JSON on standard input and prints one JSON object: `outcome` (a
    native code of the profile) and optionally `facts`, `resource`, `outcome_at`, `resource_at` and `history_coverage`. The subject is
    filled in from the plan, a missing time is the moment the reader returned. A reader that fails, takes longer
    than READER_SECONDS or prints anything else is an error, never a negative reading.
    """
    try:
        run = subprocess.run(reader, input=json.dumps(subject), capture_output=True, text=True,
                             timeout=READER_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"the reader command could not be run to its end: {exc}") from exc
    if run.stderr:  # for the person at this terminal; it does not go to the party that asked
        print(run.stderr.rstrip(), file=sys.stderr, flush=True)
    case.require(run.returncode == 0, f"the reader command exited with {run.returncode}")
    try:
        printed = json.loads(run.stdout)
    except json.JSONDecodeError as exc:
        raise ValueError("the reader command did not print one JSON object") from exc
    case.require(isinstance(printed, dict) and "outcome" in printed
                 and set(printed) <= {"outcome", "facts", "resource", "outcome_at", "resource_at", "history_coverage"},
                 "the reader command prints outcome and, optionally, facts, resource, outcome_at, resource_at, history_coverage")
    returned = case.now()
    resource = printed.get("resource")
    observation = {"subject": subject, "outcome": printed["outcome"], "facts": printed.get("facts", {}),
                   "outcome_at": printed.get("outcome_at", returned), "resource": resource,
                   "resource_at": printed.get("resource_at", None if resource is None else returned)}
    if "history_coverage" in printed:
        observation["history_coverage"] = printed["history_coverage"]
    return observation


def prepare(bundle_path: Path, anchor: str, effect_id: str, kind: str, source: Path | None, key_path: Path,
            include_history: bool, state_path: Path | None = None, observer_name: str | None = None):
    """Everything the provider checks before it serves: the plan, the key, the profile and the state file."""
    original = read(bundle_path)
    case.validate(original, anchor)
    seed = case.empty(original["plan"])
    effects = case.check_plan(seed["plan"])
    case.require(effect_id in effects, "effect is outside plan")
    effect = effects[effect_id]
    private = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    case.require(isinstance(private, Ed25519PrivateKey), "expected an Ed25519 observer")
    public = case.encode(private.public_key().public_bytes_raw())
    if kind == "command":
        # A source of the operator's own: the plan's profile is the operator's, and the key must be in it.
        case.require(not include_history, "Git history flag applies to Git only")
        observers = seed["plan"]["profiles"][effect["profile"]]["observers"]
        case.require(observer_name is not None, "name the observer of your profile with --observer")
        case.require(observers.get(observer_name) == public, "the key is not that observer's key in the plan")
        observer = observer_name
    else:
        case.require(observer_name is None, "--observer applies to --kind command only")
        case.require(source is not None, "--source is required for this kind")
        if kind == "sqlite":
            case.require(not include_history, "Git history flag applies to Git only")
            expected, observer = registry_profile(public), "registry-reader"
        else:
            expected, observer = channel_profile(public), "channel-reader"
        # A plan written before witness classes were declared carries the same profile without the field.
        older = {key: value for key, value in expected.items() if key != "witness"}
        case.require(seed["plan"]["profiles"][effect["profile"]] in (expected, older),
                     "native observer profile or key differs")
    if state_path is not None:
        case.require("rules" in seed["plan"], "a numbered tape needs a plan that carries the current rules")
        if source is not None:
            outside(source, state_path)
        load_state(state_path, anchor, observer)
    return seed, effect, observer, private


def serve(bundle_path: Path, anchor: str, effect_id: str, kind: str, source: Path | None,
          key_path: Path, include_history: bool, state_path: Path | None = None,
          observer_name: str | None = None, reader: list[str] | None = None) -> None:
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError as exc:
        raise ImportError("install the MCP extra: python -m pip install '.[mcp]'") from exc
    seed, effect, observer, private = prepare(bundle_path, anchor, effect_id, kind, source, key_path,
                                              include_history, state_path, observer_name)
    case.require(kind != "command" or bool(reader), "give the reader command after --")
    case.require(kind == "command" or not reader, "a reader command applies to --kind command only")
    api = FastMCP("MCP Handoff Ledger evidence source")

    # The tool never writes into the source. With a state file it does write that file on every call.
    @api.tool(annotations=ToolAnnotations(readOnlyHint=state_path is None, destructiveHint=False, openWorldHint=False))
    def observe_effect(challenge: str | None = None, head: str | None = None) -> case.Doc:
        """Read the configured native subject now and return a signed, plan-bound observation.

        `challenge` and `head` come from a collector: the receipt carries the challenge, and a restarted
        observer names the head as the receipt before its new run.
        """
        if kind == "command":
            native = read_command(reader, effect["subject"])
        elif kind == "sqlite":
            native = observe_registry(source, effect["subject"])
        else:
            native = observe_channel(source, effect["subject"], history=include_history)
        return observe(seed, anchor, effect_id, observer, native, private, state_path, challenge, head)

    api.run(transport="stdio")
