"""Local custody and incident queue. SQLite transactions serialize assignments and receipt imports."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, closing
from html import escape
import json
from pathlib import Path
import sqlite3
from typing import Iterator

from . import case
from .codec import canonical, digest, publish, read, write_json

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY, anchor TEXT NOT NULL, bundle BLOB NOT NULL,
    owner TEXT NOT NULL, offered TEXT, revision INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS custody (
    case_id TEXT NOT NULL, revision INTEGER NOT NULL, event TEXT NOT NULL,
    owner TEXT NOT NULL, offered TEXT, snapshot TEXT NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY (case_id, revision)
);
"""


@contextmanager
def connection(path: Path, *, writing: bool, create: bool = True) -> Iterator[sqlite3.Connection]:
    """Open the queue. Only an import may create the database file."""
    plain = writing and create
    target = str(path) if plain else path.resolve().as_uri() + ("?mode=rw" if writing else "?mode=ro")
    with closing(sqlite3.connect(target, uri=not plain, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        if writing:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
        with db:
            yield db


def find(db: sqlite3.Connection, case_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    if row is None:
        raise ValueError("case not in queue")
    return row


def event(db: sqlite3.Connection, case_id: str, action: str) -> None:
    row = find(db, case_id)
    db.execute("INSERT INTO custody VALUES (?,?,?,?,?,?,?)",
               (case_id, row["revision"], action, row["owner"], row["offered"],
                digest(json.loads(row["bundle"])), case.now()))


def ingest(db: sqlite3.Connection, bundle: case.Doc, anchor: str, snapshot: str | None) -> str:
    case.validate(bundle, anchor, snapshot)
    plan = bundle["plan"]
    cid = plan["id"]
    row = db.execute("SELECT * FROM cases WHERE id=?", (cid,)).fetchone()
    if row is None:
        db.execute("INSERT INTO cases VALUES (?,?,?,?,NULL,1)", (cid, anchor, canonical(bundle), plan["steward"]))
        event(db, cid, "opened")
    else:
        case.require(row["anchor"] == anchor, "case ID is already bound to another plan")
        old = json.loads(row["bundle"])
        joined = case.merge([old, bundle], anchor)
        def held(bundle: case.Doc) -> set[str]:
            return {digest(item["body"]) for item in (*bundle["receipts"], *bundle.get("requests", []))}

        if held(joined) != held(old):  # a new receipt or a new request note; the order of a file is not news
            db.execute("UPDATE cases SET bundle=?, offered=NULL, revision=revision+1 WHERE id=?", (canonical(joined), cid))
            event(db, cid, "evidence_updated_offer_withdrawn" if row["offered"] else "evidence_updated")
    return cid


def transfer(db: sqlite3.Connection, cid: str, revision: int, actor: str, recipient: str | None) -> None:
    row = find(db, cid)
    case.require(row["revision"] == revision, "case changed; review its current revision")
    case.label(actor)
    if recipient is None:
        case.require(row["offered"] == actor, "no matching offer for this recipient")
        db.execute("UPDATE cases SET owner=?, offered=NULL, revision=revision+1 WHERE id=?", (actor, cid))
        action = "accepted"
    else:
        case.label(recipient)
        case.require(actor == row["owner"] and recipient != actor, "owner or destination mismatch")
        db.execute("UPDATE cases SET offered=?, revision=revision+1 WHERE id=?", (recipient, cid))
        action = "offered"
    event(db, cid, action)


def listing(db: sqlite3.Connection, at: str, owner: str | None) -> list[case.Doc]:
    case.instant(at)
    reports = []
    for row in db.execute("SELECT * FROM cases ORDER BY id"):
        if owner is not None and owner not in (row["owner"], row["offered"]):
            continue
        report = case.assess(json.loads(row["bundle"]), row["anchor"], at)
        reports.append({**report, "owner": row["owner"], "offer": row["offered"], "revision": row["revision"]})
    rank = {"needs_review": 0, "open": 1, "acknowledged_only": 2, "effects_confirmed": 3}
    return sorted(reports, key=lambda report: (rank[report["status"]], report["case"]))


def render(reports: list[case.Doc], at: str) -> bytes:
    def h(value: object) -> str:
        return escape(str(value), quote=True)

    cards = []
    for r in reports:
        rows = "".join(f"<tr><td>{h(e['title'])}</td><td>{h(e['outcome'])}</td><td>{h(e['resource'])}</td>"
                       f"<td>{h(e['outcome_as_of'] or 'Unknown')}</td><td>{h(e.get('witness', 'undeclared'))}</td></tr>"
                       for e in r["effects"])
        offer = f" · Offered to {h(r['offer'])}" if r["offer"] else ""
        gaps = "".join(f"<li>History gap for {h(g['effect'])} · {h(g['observer'])} · "
                       f"{h(g['from_at'])} to {h(g['through_at'])} · {h(g['reason'])}</li>"
                       for g in r.get("history_gaps", []))
        gaps += "".join(f"<li>Receipt for {h(row['effect'])} · {h(row['observer'])} · dated {h(row['at'])}, after this "
                        "review, and left out of it</li>" for row in r.get("later_receipts", []))
        warnings = f"<ul>{gaps}</ul>" if gaps else ""
        cards.append(f"<article><p>{h(r['case'])} · Revision {h(r['revision'])}</p><h2>{h(r['title'])}</h2>"
                     f"<strong>{h(r['status'])}</strong><p>Owner: {h(r['owner'])}{offer}</p>{warnings}"
                     f"<table><tr><th>Effect</th><th>Outcome</th><th>Resource</th><th>Outcome observed</th><th>Witness</th></tr>{rows}</table></article>")
    style = ("body{font:16px/1.5 Inter,system-ui,sans-serif;background:#f6f7f3;color:#19352e;"
             "max-width:65rem;margin:3rem auto;padding:0 1rem}article{background:white;border:1px solid #d5ded8;"
             "padding:1.3rem;margin:1.2rem 0;overflow:auto}h1,h2{line-height:1.2}th,td{text-align:left;"
             "padding:.5rem .8rem;border-bottom:1px solid #dedede}table{border-collapse:collapse}"
             "strong{color:#145346}p{overflow-wrap:anywhere}")
    page = (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>MCP Handoff Ledger: Case queue</title><style>{style}</style><main><h1>Case queue</h1>"
            f"<p>{len(reports)} cases · Evidence as of {h(at)} UTC · Current local assignments</p>"
            + ("".join(cards) or "<p>No matching cases.</p>") + "</main></html>")
    return page.encode("utf-8")


def configure(p: argparse.ArgumentParser) -> None:
    p.add_argument("--db", type=Path, required=True, help="local custody database")
    commands = p.add_subparsers(dest="action", required=True)
    add = commands.add_parser("import")
    add.add_argument("bundle", type=Path)
    add.add_argument("--anchor", required=True)
    add.add_argument("--snapshot")
    ls = commands.add_parser("list")
    ls.add_argument("--at")
    ls.add_argument("--owner")
    ls.add_argument("--html", type=Path, help="create a standalone local report")
    for action in ("offer", "accept"):
        sub = commands.add_parser(action)
        sub.add_argument("id")
        sub.add_argument("--revision", required=True, type=int)
        sub.add_argument("--actor", required=True)
        if action == "offer":
            sub.add_argument("--to", required=True)
    commands.add_parser("history").add_argument("id")
    export = commands.add_parser("export")
    export.add_argument("id")
    export.add_argument("--out", type=Path, required=True)


def run(args: argparse.Namespace) -> int:
    result: object
    with connection(args.db, writing=args.action in ("import", "offer", "accept"),
                    create=args.action == "import") as db:
        if args.action == "list":
            at = args.at or case.now()
            result = listing(db, at, args.owner)
            if args.html:
                publish(args.html, render(result, at))
                result = {"file": str(args.html), "cases": len(result)}
        elif args.action == "history":
            find(db, args.id)
            result = [dict(row) for row in db.execute("SELECT * FROM custody WHERE case_id=? ORDER BY revision", (args.id,))]
        elif args.action == "export":
            row = find(db, args.id)
            bundle = json.loads(row["bundle"])
            case.validate(bundle, row["anchor"])
            write_json(args.out, bundle)
            result = {"anchor": row["anchor"], "snapshot": digest(bundle)}
        else:
            if args.action == "import":
                cid = ingest(db, read(args.bundle), args.anchor, args.snapshot)
            else:
                cid = args.id
                transfer(db, cid, args.revision, args.actor, getattr(args, "to", None))
            row = find(db, cid)
            result = {key: row[key] for key in ("id", "revision", "owner", "offered")}
    print(json.dumps(result, ensure_ascii=True))
    return 0
