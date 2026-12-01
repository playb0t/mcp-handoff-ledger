"""Recount a finished case using only exported observations."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from recorder import CHANNEL, Session, utc

Doc = dict[str, Any]


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def check(ok: bool, why: str) -> None:
    if not ok:
        raise RuntimeError(why)


def assess(folder: Path) -> Doc:
    driver = read(folder/"driver.json")
    name = driver["case"]
    blind, reuse = name=="unknown", name=="same-id"
    delayed = name in {"absence-race","absence-gap"}
    dropped = blind or name=="foreign"
    initial = read(folder/"A/record.json")
    shared_op = initial["operation_id"]
    state = read(folder/"registrar-final.json")
    current = {channel: Session(**row) for channel,row in state["active"].items()}
    end, watch_from = state["end_exclusive_ms"], state["watch_from_ms"]
    samples = read(folder/"samples.json")
    decisions = read(folder/"a-replay.json")
    egress = read(folder/"b-egress.json")
    events = read(folder/"registrar-events.json")
    starts = [e for e in events if e["kind"] == "start" and e["channel_id"] == CHANNEL]
    own_starts = sum(e["operation_id"] == shared_op for e in starts)
    tech_starts = sum(e["owner_binding"] == "owner-T" for e in starts)
    mutating = [r for r in egress if r["method"] not in {"read_operation","read_channel"}]
    ingress = [e for e in events if e["kind"] == "ingress" and e["client"] == "B"]
    mutations_in = [e for e in ingress if e["method"] not in {"read_operation","read_channel"}]
    checks = [e for e in events if e["kind"] == "conditional_decision"]
    starts_b = [e for e in events if e["kind"]=="start_decision" and e["client"]=="B"]
    applied = sum(e["applied"] for e in checks + starts_b)
    rejected = sum(not e["applied"] for e in checks)
    record = read(folder/"B/record.json")
    states = [(x["original_operation"],x["current_resource"]) for x in decisions]
    check([r["request"]["request_id"] for r in egress] == [e["request_id"] for e in ingress],
          "egress/ingress request mismatch")
    counts = (len(mutating),len(mutations_in),rejected,applied)
    if name in {"race","same-id"}:
        check(counts == (1,1,1,0) and len(egress)==5+int(reuse),"wrong conditional mutation counts")
        guard = checks[0]
        check(guard["authorized"] and guard["reason"]=="SESSION_PRECONDITION_FAILED","wrong refusal")
        proof = record["chain"][4]["body"]
        receipt = proof["response"]["payload"]
        check(proof["request"] == mutating[0]["request"] and
              proof["request"]["request_id"] == guard["request_id"] and
              receipt["authorization"] == "allowed_for_requested_owner" and
              receipt["observed_at"] == guard["at"] and receipt["result"] == "rejected" and
              receipt["reason"] == guard["reason"] and receipt["applied"] is guard["applied"],
              "returned signed receipt disagrees with registrar")
        check(guard["expected"]=={"session_id":"s-17","generation":41} and guard["actual"] ==
              {"session_id":"s-17" if reuse else "s-18","generation":42},"wrong fence interleaving")
        sequence = ["read_channel","read_operation","cancel_if_current","read_operation","read_channel"]
        check([x["method"] for x in egress] == sequence + (["read_operation"] if reuse else []),
              "missing post-refusal independent reads")
        check(states == [("active","CONFIRMED_OWN"),("active","CONFIRMED_OWN") if reuse else ("completed","FOREIGN")],
              "wrong race verdicts")
    elif blind:
        check(counts==(0,0,0,0) and len(egress)==1 and states==[("unknown","UNKNOWN")],"blind client intervened")
        check(record["chain"][1]["body"]["response"] == {"status":"busy"} and
              record["chain"][-1]["type"] == "HANDOFF_VERDICT", "unexpected L0 disclosure or closure")
    elif name in {"observe","l1","read-only"}:
        check(counts==(0,0,0,0) and states==[("active","CONFIRMED_OWN")] and
              record["chain"][-2]["body"]["next_action"]["kind"]=="observe_session" and
              record["chain"][-1]["body"]["request"]["method"]=="read_operation", "observe failed")
    elif name=="foreign":
        check(counts==(0,0,0,0) and states==[("not_started","FOREIGN")],"foreign session was not protected")
    elif name == "read-reconnect":
        check(counts == (0,0,0,0) and states == [("unknown","UNKNOWN"),("active","CONFIRMED_OWN")],
              "transport recovery must reread on a new channel without mutations")
        check([r["method"] for r in egress] == ["read_channel","read_channel","read_operation","read_operation"],
              "missing fresh recovery reads")
        check(record["chain"][1]["body"]["error"]["code"] == "pipe_closed"
              and record["chain"][2]["body"]["next_action"] == {"kind":"read_again"}, "missing failure checkpoint")
    elif name in {"cancel-own","l1-cancel"}:
        check(counts==(1,1,0,1) and states==[("active","CONFIRMED_OWN"),("cancelled","UNKNOWN")] and
              record["chain"][-1]["body"]["outcome"]=="confirmed_cancelled", "positive control failed")
    elif name=="absence-race":
        check(states==[("not_started","NOT_STARTED"),("active","CONFIRMED_OWN")] and
              len(mutations_in)==len(mutating)==1 and
              sum(e["kind"]=="ingress" and e["method"]=="start_recording" for e in events)==2,
              "deduplicated retry failed")
    elif name in {"absence-gap","l1-incomplete"}:
        check(counts==(0,0,0,0) and states==[("unknown" if delayed else "active","UNKNOWN")],"unsafe uncertainty")
    else:
        raise ValueError("unrecognized acceptance case")
    check(own_starts == int(not dropped and name!="absence-gap") and tech_starts == int(dropped or name=="race"),
          "duplicate or missing start")
    live = current.get(CHANNEL)
    adjacent = current.get("ch-1")
    check(adjacent is not None and (adjacent.sid,adjacent.generation,adjacent.owner)==("s-91",9,"owner-T"),
          "adjacent session lost")
    if name in {"race","unknown"}:
        check(live.owner=="owner-T" and live.sid=="s-18" and live.generation==42,"technician was displaced")
    begin = max(live.started if live is not None else watch_from,watch_from)
    streams = {}
    for channel in current:
        s = current[channel]
        start_window = max(begin,s.started)
        rows = [r for r in samples if r["channel_id"]==channel and
                utc(start_window) <= r["at"] < utc(end)]
        # Independent expected cadence from session start. Include the first and last due sample.
        first = max(0,(start_window-s.started+s.period-1)//s.period)
        stop = (end-s.started+s.period-1)//s.period
        check(rows and [r["index"] for r in rows] == list(range(first,stop)),f"{channel} missing samples")
        check(all(r["at"]==utc(s.started+r["index"]*s.period) and r["generation"]==s.generation and
                  r["session_id"]==s.sid for r in rows),f"{channel} discontinuity")
        streams[channel]={"session_id":s.sid,"generation":s.generation,"owner":s.owner,
                          "first":first,"last":stop-1,"count":len(rows),"gaps":0,"state":s.status}
    age = None
    if checks:
        entries = {entry["entry_hash"]: entry for entry in record["chain"]}
        exchange = next(entry["body"] for entry in record["chain"] if entry["type"] == "EVIDENCE"
                        and entry["body"]["request"]["request_id"] == checks[0]["request_id"])
        claim = entries[exchange["verdict_ref"]]["body"]["current_resource"]
        raw = entries[claim["evidence_ref"]]["body"]["response"]
        observed = raw.get("payload", raw)["observed_at"]
        age = round((datetime.fromisoformat(checks[0]["at"])-datetime.fromisoformat(observed)).total_seconds()*1000)
        if name in {"race","same-id"}:
            check(age==200,"race boundary drift")
    result={"case":name,"result":"PASS","a_pid":driver["a_pid"],"a_exit":driver["a_exit"],"b_pid":driver["b_pid"],
            "a_response_delivered":False,"a_cut":"delayed_in_transit" if delayed else "before_registrar" if dropped else "after_commit_before_reply",
            "b_received_entries":len(initial["chain"]),"initial_head":initial["chain"][0]["entry_hash"],
            "own_starts":own_starts,"technician_starts":tech_starts,"b_total_requests":len(egress),
            "b_reads":len(egress)-len(mutating),
            "b_mutations_sent":counts[0],"b_mutations_received":counts[1],"rejected":counts[2],"applied":counts[3],
            "b_retries_deduplicated":sum(e["deduplicated"] for e in starts_b),
            "record_head":record["chain"][-1]["entry_hash"],
            "replayed_by_A":decisions,"resolution":record["chain"][-1]["body"].get("outcome"),
            "observation_age_at_guard_ms":age,"conditional_checks":checks,"durable_verdict_barriers":driver["barriers"],
            "streams":streams,"sample_window":{"from":utc(begin),"until_exclusive":utc(end)}}
    return result
