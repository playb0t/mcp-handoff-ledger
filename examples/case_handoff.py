"""Build, transfer and independently read two portable cases from real Git/SQLite crash windows."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flightrecord import case
from flightrecord.codec import digest, publish, write_json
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
    op = {"operation": fixture.OPERATION, "artifact": versions["ours"]}
    registry = {**op, "registry": "release-registry"}
    channel = {**op, "channel": fixture.CHANNEL, "repository": "application"}
    plan = {"id": folder.name, "title": "Register the build and activate it on the release channel",
            "steward": "release-engineering",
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
        from flightrecord.collect import collect
        with tempfile.TemporaryDirectory() as secrets_dir:
            def provider(kind: str, effect: str, src: Path, key: Ed25519PrivateKey) -> list[str]:
                private_path = Path(secrets_dir, kind + ".pem")
                publish(private_path, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                        serialization.NoEncryption()))
                return [sys.executable, "-B", "-m", "flightrecord", "provider", str(folder / "initial.case.json"),
                        "--anchor", anchor, "--effect", effect, "--kind", kind, "--source", str(src), "--key", str(private_path)]

            sql = provider("sqlite", "register", folder / "registry.sqlite", registry_key)
            git = provider("git", "activate", folder / "repo", channel_key)
            side_a = asyncio.run(collect(initial, anchor, "register", sql))
            side_b = asyncio.run(collect(initial, anchor, "activate", git))
            limited = case.merge([side_a, side_b], anchor)
            handoff = asyncio.run(collect(limited, anchor, "activate", [*git, "--history"]))
    else:
        first = observe_registry(folder / "registry.sqlite", registry)
        side_a = case.attest(initial, anchor, "register", "registry-reader", case.now(), first, registry_key)
        current = observe_channel(folder / "repo", channel, history=False)
        side_b = case.attest(initial, anchor, "activate", "channel-reader", case.now(), current, channel_key)
        limited = case.merge([side_a, side_b], anchor)
        history = observe_channel(folder / "repo", channel, history=True)
        handoff = case.attest(limited, anchor, "activate", "channel-reader", case.now(), history, channel_key)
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
            or report["effects"][0]["resource"] != "not_applicable" or report["effects"][1]["resource"] != "different"):
        raise RuntimeError("portable assessment differs from the controlled execution")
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
