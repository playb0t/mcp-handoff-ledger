"""Build, transfer and independently read two portable cases from real Git/SQLite crash windows."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flightrecord import case
from flightrecord.codec import digest, publish, write_json
from flightrecord.provider import observe
from flightrecord.release import channel_profile, observe_channel, observe_registry, registry_profile
import release_continuity as fixture


def cli(*args: str, expected: int = 0) -> str:
    proc = subprocess.run([sys.executable, "-B", "-m", "flightrecord", *args], cwd=ROOT, text=True,
                          capture_output=True, timeout=30)
    if proc.returncode != expected:
        raise RuntimeError(f"case command returned {proc.returncode}: {proc.stderr}")
    return proc.stdout


def demonstrate(folder: Path, activate: bool, database: Path, use_mcp: bool) -> dict[str, str]:
    folder.mkdir()
    versions = fixture.prepare(folder)
    registry_key, channel_key = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    collector_key = Ed25519PrivateKey.generate()
    states = {"sqlite": folder / "registry-reader.state.json", "git": folder / "channel-reader.state.json"}
    op = {"operation": fixture.OPERATION, "artifact": versions["ours"]}
    registry = {**op, "registry": "release-registry"}
    channel = {**op, "channel": fixture.CHANNEL, "repository": "application"}
    plan = {"id": folder.name, "title": "Register the build and activate it on the release channel",
            "steward": "release-engineering", "rules": case.RULES,
            "collectors": {"release-collector": case.encode(collector_key.public_key().public_bytes_raw())},
            "profiles": {"git-channel/1": channel_profile(case.encode(channel_key.public_key().public_bytes_raw())),
                         "sqlite-registry/1": registry_profile(case.encode(registry_key.public_key().public_bytes_raw()))},
            "effects": [{"id": "register", "title": "Build registered", "profile": "sqlite-registry/1", "subject": registry},
                        {"id": "activate", "title": "Build activated at least once", "profile": "git-channel/1", "subject": channel}]}
    initial = case.empty(plan)
    anchor = digest(plan)
    write_json(folder / "plan.json", plan)
    write_json(folder / "initial.case.json", initial)
    proc = subprocess.run([sys.executable, "-B", str(ROOT / "examples/release_continuity.py"),
                           "--fixture-child", "after" if activate else "before"], cwd=folder,
                          capture_output=True, timeout=30)
    if proc.returncode != fixture.CUT or proc.stdout:
        raise RuntimeError("expected a lost predecessor without an acknowledgement")
    fixture.git(folder / "repo", "update-ref", "-m", "later release", fixture.CHANNEL, versions["later"],
                versions["ours"] if activate else versions["base"])

    if use_mcp:
        from flightrecord.collect import request as ask_as_collector
        with tempfile.TemporaryDirectory() as secrets_dir:
            def provider(kind: str, effect: str, src: Path, key: Ed25519PrivateKey) -> list[str]:
                private_path = Path(secrets_dir, kind + ".pem")
                publish(private_path, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                        serialization.NoEncryption()))
                return [sys.executable, "-B", "-m", "flightrecord", "provider", str(folder / "initial.case.json"),
                        "--anchor", anchor, "--effect", effect, "--kind", kind, "--source", str(src), "--key", str(private_path),
                        "--state", str(states[kind])]

            def request(bundle: case.Doc, effect: str, command: list[str]) -> case.Doc:
                answered, problem = asyncio.run(ask_as_collector(bundle, anchor, effect, command, "release-collector",
                                                                 collector_key))
                if problem is not None:
                    raise RuntimeError("request went unanswered: " + problem)
                return answered

            sql = provider("sqlite", "register", folder / "registry.sqlite", registry_key)
            git = provider("git", "activate", folder / "repo", channel_key)
            # One collector keeps one copy of the case and asks in sequence: its notes form a single line.
            limited = request(request(initial, "register", sql), "activate", git)
            handoff = request(limited, "activate", [*git, "--history"])
    else:
        def request(bundle: case.Doc, effect: str, observer: str, read_source, key: Ed25519PrivateKey,
                    state: Path) -> case.Doc:
            """The collector's part and the observer's part of one request, without the MCP transport."""
            asked = {"effect": effect, "observer": observer, "challenge": secrets.token_urlsafe(24),
                     "head": case.head_of(bundle, effect, observer), "asked_at": case.now()}
            receipt = observe(initial, anchor, effect, observer, read_source(), key, state, asked["challenge"], asked["head"])
            merged = case.merge([bundle, {**initial, "receipts": [receipt]}], anchor)
            return case.note_request(merged, anchor, "release-collector", collector_key, asked,
                                     digest(receipt["body"]), max(case.now(), asked["asked_at"], key=case.instant))

        registered = request(initial, "register", "registry-reader",
                             lambda: observe_registry(folder / "registry.sqlite", registry), registry_key, states["sqlite"])
        limited = request(registered, "activate", "channel-reader",
                          lambda: observe_channel(folder / "repo", channel, history=False), channel_key, states["git"])
        handoff = request(limited, "activate", "channel-reader",
                          lambda: observe_channel(folder / "repo", channel, history=True), channel_key, states["git"])
    write_json(folder / "limited.case.json", limited)

    # Move only portable data into the recipient directory. The receiver below uses no repository or DB paths.
    recipient = folder / "recipient"
    recipient.mkdir()
    target = recipient / "case.json"
    snapshot = digest(handoff)
    if use_mcp:
        from mcp_receive import receive
        source = folder / "producer.case.json"
        write_json(source, handoff)
        server = ["-B", "-m", "flightrecord", "serve", str(source), "--anchor", anchor, "--snapshot", snapshot]
        write_json(target, asyncio.run(receive(sys.executable, server, anchor, snapshot, case.now())))
    else:
        write_json(target, handoff)
    report = json.loads(cli("review", str(target), "--anchor", anchor, "--snapshot", snapshot, "--json"))
    baseline = case.assess(limited, anchor, case.now())
    expected = "effects_confirmed" if activate else "open"
    if (baseline["status"] != "open" or report["status"] != expected
            or report["effects"][0]["resource"] != "not_applicable" or report["effects"][1]["resource"] != "different"
            or report["tape"] or report["receipt_form"] != "numbered"):
        raise RuntimeError("portable assessment differs from the controlled execution: " + json.dumps(
            {"baseline": baseline["status"], "status": report["status"], "tape": report["tape"],
             "receipt_form": report["receipt_form"], "as_of": report["as_of"],
             "stamped": sorted(receipt["body"]["at"] for receipt in handoff["receipts"]),
             "effects": [[row["outcome"], row["resource"], row["resource_reason"]] for row in report["effects"]]}))
    queue = ("queue", "--db", str(database))
    cli(*queue, "import", str(target), "--anchor", anchor, "--snapshot", snapshot)
    cli(*queue, "offer", plan["id"], "--actor", plan["steward"], "--to", "on-call", "--revision", "1")
    cli(*queue, "accept", plan["id"], "--actor", "on-call", "--revision", "2")
    write_json(recipient / "report.json", report)
    return {"id": plan["id"], "status": expected, "anchor": anchor, "snapshot": snapshot, "bundle": str(target)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp", action="store_true", help="collect both native sources and transfer the snapshot over MCP stdio")
    args = parser.parse_args()
    root = ROOT / "runs"
    root.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="release-", dir=root))
    database = folder / "queue.sqlite"
    results = [demonstrate(folder / name, activation, database, args.mcp)
               for name, activation in (("before_activation", False), ("after_activation", True))]
    cli("queue", "--db", str(database), "list", "--html", str(folder / "queue.html"))
    write_json(folder / "cases.json", results)
    print(json.dumps(results, indent=2))
    print("Queue:", folder / "queue.html")


if __name__ == "__main__":
    main()
