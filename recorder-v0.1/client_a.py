"""Client A. Create a durable intent; independently replay a returned record in audit mode."""
from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "spec" / "examples"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check_examples as rules
from archive import replay
from flightrecord.codec import write_json


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=rules.object_fields,
                      parse_int=rules.safe_integer, parse_float=rules.unsupported_number,
                      parse_constant=rules.unsupported_number)


def persist_record(record: dict[str, Any], expected: dict[str, Any] | None = None) -> None:
    target, lock = Path("record.json"), Path("record.lock")
    tmp = Path("intent-" + secrets.token_hex(8) + ".tmp")
    fd = lock.open("xb")
    try:
        with fd:
            current = read(target) if target.exists() else None
            if current != expected:
                branch = Path("branch-" + secrets.token_hex(8) + ".json")
                branch.write_text(json.dumps(record,indent=2),encoding="utf-8")
                raise FileExistsError(f"intent conflict; alternative saved at {branch}")
            with tmp.open("x", encoding="utf-8", newline="\n") as out:
                json.dump(record, out, indent=2)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, target)
            if os.name != "nt":
                directory = os.open(".",os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
    finally:
        tmp.unlink(missing_ok=True)
        lock.unlink()


def start() -> None:
    profile = read(Path("profile.json"))
    op = os.environ.get("FR_TEST_OPERATION_ID") or secrets.token_hex(16)
    params = {"channel_id":profile["channel_id"], "duration_s":28800, "sample_rate_hz":100}
    intent = {"target_id":profile["target_id"], "owner_binding":"owner-A",
              "action":"start_recording", "canonical_params":params}
    h = rules.digest(intent)
    body = {**intent,"operation_id":op,"spec_version":"0.1","intent_hash":h,"expires_at":"2026-12-01T12:00:00.000Z"}
    first = {"seq":0,"type":"INTENT","author":"client-A","ts":"2026-12-01T00:00:00.000Z",
             "prev_hash":None,"body":body}
    first["entry_hash"] = rules.digest(first)
    record = {"spec_version":"0.1","operation_id":op,"chain":[first]}
    rules.wire_schema().validate(record)
    persist_record(record)
    write_json(Path("intent.json"), record)
    req = {"request_id":"start-A","method":"start_recording","target_id":profile["target_id"],
           "channel_id":params["channel_id"],"operation_id":op,"owner_binding":"owner-A",
           "intent_hash":h,"canonical_params":params,"challenge":secrets.token_urlsafe(18)}
    print(json.dumps({"request":req,"credential":os.environ["FR_START"]}),flush=True)
    # The driver cuts this IPC exchange before a reply reaches this process.
    line = sys.stdin.readline()
    if not line:
        raise EOFError("start response lost")
    wire = json.loads(line, object_pairs_hook=rules.object_fields, parse_int=rules.safe_integer,
                      parse_float=rules.unsupported_number, parse_constant=rules.unsupported_number)
    received = wire["received_at"]
    evidence = {"type":"EVIDENCE", "seq":1, "author":"client-A", "ts":received, "prev_hash":first["entry_hash"],
                "body":{"source":profile["target_id"], "collector":"client-A", "sent_at":first["ts"],
                        "received_at":received, "request":req, "response":wire["response"]}}
    evidence["entry_hash"] = rules.digest(evidence)
    acknowledged = {**record, "chain":[first, evidence]}
    replay(acknowledged, record, profile)
    persist_record(acknowledged, expected=record)


def audit(expected_head: str | None = None) -> None:
    record = read(Path("returned.json"))
    if expected_head is not None and record["chain"][-1]["entry_hash"] != expected_head:
        raise ValueError("archive does not match retained head")
    initial = Path("intent.json")
    result = replay(record, read(initial if initial.exists() else Path("record.json")), read(Path("profile.json")))
    print(json.dumps(result))


if __name__ == "__main__":
    if sys.argv[1:] == ["audit"]:
        audit()
    elif len(sys.argv)==4 and sys.argv[1:3]==["audit","--head"]:
        audit(sys.argv[3])
    elif not sys.argv[1:]:
        start()
    else:
        sys.exit("use client_a.py [audit]")
