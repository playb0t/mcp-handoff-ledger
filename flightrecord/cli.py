"""Command-line tools for creating, handing off and reviewing case snapshots."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import __version__, case
from . import queue
from .codec import digest, publish, read, write_json


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="handoff-ledger", description="MCP Handoff Ledger. Case files for agent operations: a plan, signed observations, an offline check.")
    root.add_argument("--version", action="version", version=__version__)
    commands = root.add_subparsers(dest="command", required=True)
    sample = commands.add_parser("example", help="review a bundled, measured release case offline")
    sample.add_argument("window", choices=("before", "after", "before-0.3", "after-0.3"),
                        help="before/after: written by this version; the -0.3 pair: the same windows as version 0.3.0 wrote them")
    sample.add_argument("--out", type=Path, help="optionally export the public case file")
    sample.add_argument("--json", action="store_true")
    keygen = commands.add_parser("keygen", help="create a private observer key and print its public key")
    keygen.add_argument("--out", type=Path, required=True)
    init = commands.add_parser("init", help="create an empty case from an independently trusted plan")
    init.add_argument("plan", type=Path)
    init.add_argument("--out", type=Path, required=True)
    attach = commands.add_parser("attest", help="sign one native observation and create a new case snapshot")
    attach.add_argument("bundle", type=Path)
    attach.add_argument("observation", type=Path)
    attach.add_argument("--effect", required=True)
    attach.add_argument("--observer", required=True)
    attach.add_argument("--key", type=Path, required=True)
    attach.add_argument("--at", help="receipt availability time (UTC, defaults to now)")
    attach.add_argument("--out", type=Path, required=True)
    join = commands.add_parser("merge", help="reconcile snapshots of the same original plan")
    join.add_argument("bundles", type=Path, nargs="+")
    join.add_argument("--out", type=Path, required=True)
    review = commands.add_parser("review", help="replay all required effects at a point in time")
    review.add_argument("bundle", type=Path)
    review.add_argument("--at", help="UTC cutoff (defaults to now)")
    review.add_argument("--json", action="store_true")
    gate = review.add_mutually_exclusive_group()
    gate.add_argument("--require-complete", action="store_true", help="return 3 for every status other than effects_confirmed")
    gate.add_argument("--require-ruled-out", metavar="EFFECT", help="return 3 unless this history-absence-v1 effect is "
                                                                    "ruled out and nothing is left open; needs --snapshot")
    for cmd in (attach, join, review):
        cmd.add_argument("--anchor", required=True, help="plan digest received from the plan owner")
    review.add_argument("--snapshot", help="independently retained digest of the complete snapshot")
    serve = commands.add_parser("serve", help="offer this local case via read-only MCP stdio")
    serve.add_argument("bundle", type=Path)
    serve.add_argument("--anchor", required=True)
    serve.add_argument("--snapshot")
    provider = commands.add_parser("provider", help="serve one pinned effect over MCP stdio: Git, SQLite, or a "
                                                    "reader command of your own")
    provider.add_argument("bundle", type=Path)
    provider.add_argument("--anchor", required=True)
    provider.add_argument("--effect", required=True)
    provider.add_argument("--kind", choices=("sqlite", "git", "command"), required=True)
    provider.add_argument("--source", type=Path, help="the observed database or repository; optional with "
                                                       "--kind command, where it only guards the state file")
    provider.add_argument("--observer", help="with --kind command: the observer name in your plan's profile")
    provider.add_argument("--key", type=Path, required=True)
    provider.add_argument("--history", action="store_true", help="consult the trusted local Git reflog")
    provider.add_argument("--state", type=Path, help="file where this observer keeps its tape number and head; "
                                                      "must live outside the observed source")
    provider.epilog = ("With --kind command, end the line with: -- PROGRAM ARG ... The program gets the effect's "
                       "subject as JSON on standard input and prints one observation as JSON.")
    collect = commands.add_parser("collect", help="obtain a fresh signed receipt through MCP stdio")
    collect.add_argument("--bundle", type=Path, required=True)
    collect.add_argument("--anchor", required=True)
    collect.add_argument("--effect", required=True)
    collect.add_argument("--out", type=Path, required=True)
    collect.add_argument("--collector", help="collector name from the plan; with --collector-key the request is "
                                             "challenged and a signed request note is written")
    collect.add_argument("--collector-key", type=Path)
    collect.add_argument("--observer", help="observer to ask, when the effect's profile lists several")
    collect.add_argument("server", nargs=argparse.REMAINDER, help="-- PROGRAM ARG ...")
    queue.configure(commands.add_parser("queue", help="manage a local case queue and transfer custody"))
    reconcile = commands.add_parser("reconcile", help="evaluate a Decision Reconciliation v0.1 document (experimental)")
    reconcile.add_argument("document", type=Path)
    mode = reconcile.add_mutually_exclusive_group(required=True)
    mode.add_argument("--core", action="store_true", help="explicitly trust unsigned, normalized input")
    mode.add_argument("--trust", type=Path, help="verify a signed packet against independent trust data")
    reconcile.add_argument("--require-conforms", action="store_true", help="exit 3 unless the verdict is conforms")
    return root


def summary(report: case.Doc) -> str:
    lines = [f"{report['case']}  {report['status']}  |  {report['title']}",
             f"Steward: {report['steward']}    As of: {report['as_of']}"]
    for row in report["effects"]:
        witness = "" if row.get("witness", "undeclared") == "undeclared" else f"  |  witness: {row['witness']}"
        lines.append(f"  {row['id']}  {row['outcome']}  |  resource: {row['resource']}  |  {row['title']}{witness}")
    if report.get("receipt_form", "legacy") != "legacy":  # a legacy case prints exactly what 0.3.0 printed
        for row in report["blind"]:
            if row["cannot_report"]:
                lines.append(f"  {row['id']}  its witness cannot report: {', '.join(row['cannot_report'])}")
        for row in report["tape"]:
            lines.append(f"  tape  {row['observer']}  {row['kind']}: {row['detail']}")
        lines.append(f"Receipts: {report['receipt_form']}")
    for row in report.get("later_receipts", []):
        lines.append(f"  later receipt  {row['effect']}  |  {row['observer']}  |  {row['at']}  |  "
                     "dated after this review and left out of it")
    for gap in report.get("history_gaps", []):
        lines.append(f"  history gap  {gap['effect']}  |  {gap['observer']}  |  "
                     f"{gap['from_at']} to {gap['through_at']}  |  {gap['reason']}")
    lines.append(f"Snapshot: {report['snapshot']} (independent pin: {report['snapshot_pinned']})")
    return "\n".join(lines)


def writable(path: Path) -> None:
    """Refuse an output that cannot be written, before an observer signs a receipt that would then be lost."""
    if os.path.lexists(path):
        raise FileExistsError(f"refusing to overwrite existing file: {path}")
    if not path.parent.is_dir():
        raise FileNotFoundError(f"no such folder for the output: {path.parent}")


def main(argv: list[str] | None = None) -> int:
    line = sys.argv[1:] if argv is None else list(argv)
    reader: list[str] = []
    if line[:1] == ["provider"] and "--" in line:  # the reader command of --kind command follows the separator
        cut = line.index("--")
        line, reader = line[:cut], line[cut + 1:]
    args = parser().parse_args(line)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    try:
        if args.command == "reconcile":
            from .codec import MAX_BYTES
            from .decision import reconcile_core, reconcile_signed

            with args.document.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
            if args.core:
                result = reconcile_core(data)
            else:
                with args.trust.open("rb") as stream:
                    result = reconcile_signed(data, stream.read(MAX_BYTES + 1))
            print(json.dumps(result, sort_keys=True, ensure_ascii=True))
            if "error" in result:
                return 1
            return 3 if args.require_conforms and result["verdict"] != "conforms" else 0
        if args.command == "example":
            folder = Path(__file__).parent / "samples"
            pins = read(folder / "pins.json")[args.window]
            bundle = read(folder / (args.window + ".json"))
            report = case.assess(bundle, pins["anchor"], pins["at"], pins["snapshot"])
            if args.out:
                write_json(args.out, bundle)
            print(json.dumps({**report, "anchor": pins["anchor"]}) if args.json else
                  summary(report) + "\nPlan anchor: " + pins["anchor"]
                  + "\nPins: shipped with the package; for a real handoff obtain them separately")
            return 0
        if args.command == "queue":
            return queue.run(args)
        if args.command == "keygen":
            private = Ed25519PrivateKey.generate()
            publish(args.out, private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()))
            print(case.encode(private.public_key().public_bytes_raw()))
            return 0
        if args.command == "serve":
            from .mcp_server import serve
            serve(args.bundle, args.anchor, args.snapshot)
            return 0
        if args.command == "provider":
            from .provider import serve as serve_provider
            serve_provider(args.bundle, args.anchor, args.effect, args.kind, args.source, args.key, args.history,
                           args.state, args.observer, reader)
            return 0
        if args.command == "review":
            case.require(args.require_ruled_out is None or args.snapshot is not None,
                         "--require-ruled-out needs --snapshot: without it a receipt could be cut out of the file unseen")
            report = case.assess(read(args.bundle), args.anchor, args.at or case.now(), args.snapshot)
            print(json.dumps(report, ensure_ascii=True) if args.json else summary(report))
            if args.require_ruled_out is not None:
                reasons = case.not_ruled_out(report, args.require_ruled_out)
                if reasons:
                    print(f"handoff-ledger: {args.require_ruled_out} is not ruled out: {'; '.join(reasons)}", file=sys.stderr)
                return 3 if reasons else 0
            return 3 if args.require_complete and report["status"] != "effects_confirmed" else 0
        if args.command == "init":
            bundle = case.empty(case.declared(read(args.plan)))
        elif args.command == "collect":
            from .collect import collect, request
            command = args.server[1:] if args.server[:1] == ["--"] else args.server
            writable(args.out)
            case.require((args.collector is None) == (args.collector_key is None),
                         "give --collector and --collector-key together")
            signer = None
            if args.collector_key is not None:
                signer = serialization.load_pem_private_key(args.collector_key.read_bytes(), password=None)
                case.require(isinstance(signer, Ed25519PrivateKey), "expected an Ed25519 collector key")
            problem = None
            if signer is None:
                bundle = asyncio.run(collect(read(args.bundle), args.anchor, args.effect, command))
            else:
                bundle, problem = asyncio.run(request(read(args.bundle), args.anchor, args.effect, command,
                                                      args.collector, signer, args.observer))
            if problem is not None:
                write_json(args.out, bundle)
                print(f"handoff-ledger: request unanswered ({problem}); the request note is in {args.out}",
                      file=sys.stderr)
                return 1
        elif args.command == "merge":
            bundle = case.merge([read(path) for path in args.bundles], args.anchor)
        else:
            private = serialization.load_pem_private_key(args.key.read_bytes(), password=None)
            case.require(isinstance(private, Ed25519PrivateKey), "expected an Ed25519 signing key")
            bundle = case.attest(read(args.bundle), args.anchor, args.effect, args.observer, args.at or case.now(),
                                 read(args.observation), private)
        write_json(args.out, bundle)
        print(json.dumps({"anchor": digest(bundle["plan"]), "snapshot": digest(bundle)}))
        return 0
    except (OSError, ValueError, TypeError, RecursionError, ImportError, sqlite3.Error, ExceptionGroup) as exc:
        detail = str(exc)
        if isinstance(exc, ExceptionGroup):
            from .collect import reasons
            detail = "provider failed: " + reasons(exc)
        print(f"handoff-ledger: {detail}", file=sys.stderr)
        return 2 if isinstance(exc, (OSError, ImportError, sqlite3.Error)) else 1


if __name__ == "__main__":
    sys.exit(main())
