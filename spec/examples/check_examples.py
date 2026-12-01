"""Offline checks for the two published examples. Run with Python 3.11+ and cryptography."""
from __future__ import annotations

import base64
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

Doc = dict[str, Any]
HERE = Path(__file__).resolve().parent
READS = {"read_operation": "operation_history", "read_channel": "channel_snapshot"}
BINDING = ("operation_id", "owner_binding", "intent_hash")
GAPS = {"original_operation.status", "current.operation_id", "current.intent_hash",
        "current.owner_binding", "current.session_id", "current.generation", "fresh_executor_receipt"}


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def object_fields(pairs: list[tuple[str, Any]]) -> Doc:
    result: Doc = {}
    for key, value in pairs:
        require(key.isascii() and key not in result, f"non-fixture or duplicate field: {key}")
        result[key] = value
    return result


def safe_integer(token: str) -> int:
    number = int(token)
    require(abs(number) <= 2**53 - 1, "integer outside the fixture canonicalization profile")
    return number


def unsupported_number(token: str) -> None:
    raise ValueError(f"unsupported fixture number: {token}")


def load(name: str) -> Doc:
    return json.loads((HERE / name).read_text(encoding="utf-8"), object_pairs_hook=object_fields,
                      parse_int=safe_integer, parse_float=unsupported_number, parse_constant=unsupported_number)


def canonical(value: Any) -> bytes:
    # ASCII member names, safe integers, no floats. This is the JCS subset used in these files.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


def decode(value: str) -> bytes:
    raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    require(base64.urlsafe_b64encode(raw).decode().rstrip("=") == value, "non-canonical base64url")
    return raw


def ms(value: str) -> int:
    require(value.endswith("Z"), "fixture timestamps must use UTC")
    return (datetime.fromisoformat(value) - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(milliseconds=1)


def payload(evidence: Doc) -> Doc:
    return evidence["body"].get("response", {}).get("payload", {})


@lru_cache(maxsize=1)
def wire_schema() -> Draft202012Validator:
    schema = load("../flight-record.schema.json")
    Draft202012Validator.check_schema(schema)
    formats = FormatChecker()

    @formats.checks("date-time", raises=ValueError)
    def valid_datetime(value: object) -> bool:
        return not isinstance(value, str) or datetime.fromisoformat(value).utcoffset() is not None

    return Draft202012Validator(schema, format_checker=formats)


def session_matches(expected: Doc, current: Doc) -> bool:
    return expected["session_id"] == current["session_id"] and expected["generation"] == current["generation"]


def same_binding(observation: Doc, intent: Doc) -> bool:
    return all(observation[key] == intent[key] for key in BINDING)


def bare_observation(method: str, response: Doc) -> bool:
    return ((method == "read_channel" and response in ({"status": "idle"}, {"status": "busy"}))
            or (method == "read_operation" and response == {"status": "not_found"}))


def verify_start_ack(entry: Doc, intent: Doc, profile: Doc, key: Ed25519PublicKey) -> None:
    b = entry["body"]
    req, resp = b["request"], b["response"]
    require(entry["seq"] == 1 and entry["author"] == b["collector"] == "client-A"
            and "verdict_ref" not in b and req["method"] == "start_recording", "initial start receipt")
    require(same_binding(req, intent) and req["canonical_params"] == intent["canonical_params"]
            and b["source"] == req["target_id"] == intent["target_id"] == profile["target_id"]
            and req["channel_id"] == profile["channel_id"] == intent["canonical_params"]["channel_id"],
            "start request scope")
    require(resp["alg"] == profile["alg"] == "Ed25519" and resp["key_id"] == profile["key_id"], "start signer")
    p = resp["payload"]
    require(set(p) == {"kind", "status", "operation_id", "owner_binding", "intent_hash", "request_digest",
                       "challenge", "target_id", "channel_id", "session_id", "generation", "observed_at"},
            "unexpected start receipt fields")
    key.verify(decode(resp["signature"]), canonical(p))
    require(p["kind"] == "start_ack" and p["status"] == "active" and same_binding(p, intent)
            and len(decode(req["challenge"])) >= 16
            and p["request_digest"] == digest(req) and p["challenge"] == req["challenge"]
            and p["target_id"] == req["target_id"] and p["channel_id"] == req["channel_id"]
            and isinstance(p["session_id"], str) and bool(p["session_id"])
            and type(p["generation"]) is int and p["generation"] >= 0
            and ms(b["sent_at"]) <= ms(p["observed_at"]) <= ms(b["received_at"]) <= ms(entry["ts"]),
            "unbound start receipt")


def check_transport_verdict(entry: Doc, failed: Doc, profile: Doc) -> bool:
    """A failed exchange invalidates this reconciliation. A new read round needs a live channel."""
    if failed["type"] != "EVIDENCE" or "error" not in failed["body"]:
        return False
    body = entry["body"]
    ref = failed["entry_hash"]
    clock = {"as_of": failed["body"]["received_at"], "time_basis": "collector_receive", "evidence_ref": ref}
    require(body["evidence_refs"] == [ref] and body["original_operation"] == {**clock, "status": "unknown"}
            and body["current_resource"] == {**clock, "verdict": "UNKNOWN", "level": "L0"}
            and set(body["missing_evidence"]) == GAPS and body["next_action"]["kind"] in {"read_again","await_human_review"}
            and body["profile_digest"] == digest(profile) and body["trust_profile"] == profile["profile_id"]
            and body["rules_version"] == profile["rules_version"], "failed exchange needs an unknown verdict")
    return True


def verify_evidence(entry: Doc, profile: Doc, key: Ed25519PublicKey, seen: dict[str, Doc],
                    nonces: set[str], intent: Doc) -> None:
    b = entry["body"]
    req = b["request"]
    require(b["source"] == req["target_id"] == profile["target_id"] and
            req["channel_id"] == profile["channel_id"], "evidence target")
    require(b["collector"] == entry["author"] == "client-B" and
            ms(b["sent_at"]) <= ms(b["received_at"]) <= ms(entry["ts"]), "exchange chronology")
    require(req["challenge"] not in nonces and len(decode(req["challenge"])) >= 16, "nonce")
    nonces.add(req["challenge"])
    method = req["method"]
    if method == "read_operation":
        require(req["operation_id"] == intent["operation_id"], "history request target")
    elif method == "cancel_if_current":
        decision = seen[b["verdict_ref"]]
        latest = next(e for e in reversed(seen.values()) if e["type"] == "HANDOFF_VERDICT")
        require(decision is latest and decision["body"]["next_action"] ==
                {"kind": "send_conditional_cancel", "request": req} and
                ms(decision["ts"]) <= ms(b["sent_at"]), "dispatch without matching current decision")
        current = payload(seen[decision["body"]["current_resource"]["evidence_ref"]])
        for later in reversed(seen.values()):
            if later is decision:
                break
            if later["type"] == "EVIDENCE" and ms(later["body"]["received_at"]) <= ms(b["sent_at"]):
                observation = payload(later)
                require(observation.get("status") == "active" and same_binding(observation, intent) and
                        session_matches(req["if_current"], observation), "later evidence invalidates command choice")
        age = ms(b["sent_at"]) - ms(current["observed_at"])
        require(0 <= age <= profile["max_observation_age_ms_inclusive"], "observation expired before dispatch")
        verify_choice(decision["body"]["next_action"], decision["body"]["original_operation"]["status"],
                      decision["body"]["current_resource"]["verdict"], current, intent, profile, b["sent_at"])
    else:
        require(method == "read_channel", "unsupported exchange in example profile")

    if "error" in b:
        return  # Local transport evidence has no signed observation of the effect.
    resp = b["response"]
    if bare_observation(method, resp):
        return
    p = resp["payload"]
    require(resp["key_id"] == profile["key_id"] and resp["alg"] == profile["alg"] == "Ed25519", "signer")
    key.verify(decode(resp["signature"]), canonical(p))
    require(p["request_digest"] == digest(req) and p["challenge"] == req["challenge"] and
            p["target_id"] == req["target_id"] and p["channel_id"] == req["channel_id"], "response binding")
    require(ms(b["sent_at"]) <= ms(p["observed_at"]) <= ms(b["received_at"]), "observation chronology")
    if method in READS:
        require(p["kind"] == READS[method] and
                all(k in p for k in (*BINDING, "session_id", "generation")) and
                ms(p["status_since"]) <= ms(p["observed_at"]), "observation fields")
        if method == "read_operation":
            require(same_binding(p, intent), "history binding")
    else:
        require(p["kind"] == "conditional_cancel_result" and
                p["principal"] == profile["client_b_authorization"]["principal"], "command receipt")


def replay_verdict(entry: Doc, seen: dict[str, Doc], intent: Doc, profile: Doc) -> tuple[str, str]:
    b = entry["body"]
    if check_transport_verdict(entry, next(reversed(seen.values())), profile):
        return "unknown", "UNKNOWN"
    refs = b["evidence_refs"]
    require(refs and all(seen[h]["type"] == "EVIDENCE" for h in refs), "evidence references")
    require(b["profile_digest"] == digest(profile) and b["rules_version"] == profile["rules_version"] and
            b["trust_profile"] == profile["profile_id"], "decision policy")
    last_command = next((e for e in reversed(seen.values()) if e["type"] == "EVIDENCE" and
                         e["body"]["request"]["method"] == "cancel_if_current"), None)
    views = []
    sources = []
    for field, method in (("original_operation", "read_operation"), ("current_resource", "read_channel")):
        claim = b[field]
        h = claim["evidence_ref"]
        require(h in refs, "claim not supported by cited evidence")
        source = seen[h]
        sources.append(source)
        p = payload(source)
        require(source["body"]["request"]["method"] in READS, "command result is not a state observation")
        require(not any(e["type"] == "EVIDENCE" and e["seq"] > source["seq"] and
                        e["body"]["request"]["method"] == method for e in seen.values()),
                "newer read omitted from replay")
        if p and last_command:
            require(ms(source["body"]["sent_at"]) >= ms(last_command["body"]["received_at"]),
                    "positive claim needs a new read after the command")
        time = p["observed_at"] if p else source["body"]["received_at"]
        require(claim["as_of"] == time and claim["time_basis"] ==
                ("executor_observation" if p else "collector_receive"), "claim time or clock")
        require(ms(time) <= ms(entry["ts"]), "observation from the future")
        views.append(p)
    history, current = views
    require(not history or history["kind"] == "operation_history", "history source")
    require(not current or (current["kind"] == "channel_snapshot" and current["status"] == "active"), "live source")
    original = history["status"] if history else "unknown"
    missing = set() if current else GAPS - {"original_operation.status"}
    if not history:
        missing.add("original_operation.status")
    if not current:
        verdict, level = "UNKNOWN", "L0"
    elif ms(entry["ts"]) - ms(current["observed_at"]) > profile["max_observation_age_ms_inclusive"]:
        verdict, level = "UNKNOWN", "L2"
        missing.add("current.freshness")
    elif same_binding(current, intent):
        verdict, level = "CONFIRMED_OWN", "L2"
        if history and (original != "active" or not session_matches(history, current)):
            verdict = "UNKNOWN"
            missing.add("consistent_session_binding")
    else:
        verdict, level = "FOREIGN", "L2"
    if last_command and original == "completed" and verdict == "FOREIGN":
        require(ms(sources[0]["body"]["received_at"]) <= ms(sources[1]["body"]["sent_at"]),
                "recovery reads original history before checking the live channel")
    require(b["original_operation"]["status"] == original and b["current_resource"]["verdict"] == verdict and
            b["current_resource"]["level"] == level, "decision replay")
    require(set(b["missing_evidence"]) == missing, "missing evidence")
    verify_choice(b["next_action"], original, verdict, current, intent, profile, entry["ts"])
    return original, verdict


def verify_choice(action: Doc, original: str, verdict: str, current: Doc, intent: Doc,
                  profile: Doc, at: str, level: str = "L2") -> None:
    """Validate the recorded choice against the replayed facts; never select it for B."""
    kind = action["kind"]
    if kind in {"await_human_review", "read_again"}:
        return
    if kind in {"close_completed_operation", "close_cancelled_operation"}:
        terminal = {"close_completed_operation": "completed", "close_cancelled_operation": "cancelled"}
        require(original == terminal[kind], "close without matching original outcome")
        return
    require(kind in {"observe_session", "send_conditional_cancel"}, "unsupported action for example profile")
    require(verdict == "CONFIRMED_OWN" and current.get("status") == "active", "action needs a verified active own session")
    grant = profile["client_b_authorization"]
    require(grant["target_id"] == current["target_id"] and grant["channel_id"] == current["channel_id"] and
            grant["owner_binding"] == intent["owner_binding"] and
            ms(grant["valid_from"]) <= ms(at) < ms(grant["valid_before"]), "choice outside current grant")
    if kind == "observe_session":
        require("read_own_history" in grant["permissions"], "read permission for session observation")
        return
    req = action["request"]
    minimum = profile["minimum_for_control"]
    allowed_level = (level == "L2" and minimum in {"L1", "L2"}) or (
        level == minimum == "L1" and profile.get("trust_local_l1") is True)
    require(allowed_level and "cancel_own_if_current" in grant["permissions"] and
            ms(at) < ms(intent["expires_at"]), "cancel permission or intent expiry")
    require(req["method"] == "cancel_if_current" and req["target_id"] == intent["target_id"] and
            req["channel_id"] == intent["canonical_params"]["channel_id"] and same_binding(req, intent) and
            session_matches(req["if_current"], current), "cancel selector")


def verify_journal(record: Doc, initial: Doc, profile: Doc) -> list[Doc]:
    wire_schema().validate(record)
    chain = record["chain"]
    require(initial == {**record, "chain": chain[:1]} and chain[0]["type"] == "INTENT", "handoff prefix")
    intent = chain[0]["body"]
    require(intent["target_id"] == profile["target_id"] and
            intent["canonical_params"]["channel_id"] == profile["channel_id"], "intent scope")
    require(record["spec_version"] == intent["spec_version"] == "0.1" and
            record["operation_id"] == intent["operation_id"], "operation header")
    require(intent["intent_hash"] == digest({k: intent[k] for k in
            ("target_id", "action", "canonical_params", "owner_binding")}), "intent hash")
    key = Ed25519PublicKey.from_public_bytes(decode(profile["public_key_raw_base64url"]))
    seen: dict[str, Doc] = {}
    nonces: set[str] = set()
    decisions: list[Doc] = []
    previous = None
    for i, entry in enumerate(chain):
        require("author_signature" not in entry, "example profile has no trusted author signing keys")
        require(entry["seq"] == i and entry["prev_hash"] == previous and
                entry["entry_hash"] == digest({k:v for k,v in entry.items() if k != "entry_hash"}), f"chain at {i}")
        t = entry["type"]
        initial_ack = i == 1 and t == "EVIDENCE" and entry["author"] == "client-A"
        require(not i or ((initial_ack or entry["author"] == "client-B") and entry["ts"] >= chain[i-1]["ts"]), "entry order or author")
        if initial_ack:
            verify_start_ack(entry, intent, profile, key)
            require(ms(entry["body"]["sent_at"]) >= ms(chain[0]["ts"]), "start before intent")
            nonces.add(entry["body"]["request"]["challenge"])
        elif t == "EVIDENCE":
            verify_evidence(entry, profile, key, seen, nonces, intent)
        elif t == "HANDOFF_VERDICT":
            original, verdict = replay_verdict(entry, seen, intent, profile)
            decisions.append({"seq":i, "original_operation":original, "current_resource":verdict})
        elif t == "RESOLUTION":
            b = entry["body"]
            terminal = {"confirmed_completed": ("completed", "completion_observed_at"),
                        "confirmed_cancelled": ("cancelled", "cancellation_observed_at")}
            require(b["outcome"] in terminal, "unsupported resolution in recorder examples")
            status, clock = terminal[b["outcome"]]
            require(i == len(chain)-1 and b["operation_id"] == intent["operation_id"] and
                    b["verdict_ref"] == previous and seen[previous]["type"] == "HANDOFF_VERDICT" and
                    decisions[-1]["original_operation"] == status, "resolution")
            src = seen[previous]["body"]["original_operation"]["evidence_ref"]
            p = payload(seen[src])
            require(all(seen[h]["type"] == "EVIDENCE" for h in b["evidence_refs"]) and
                    src in b["evidence_refs"] and p["kind"] == "operation_history" and same_binding(p, intent) and
                    p["status"] == status and p["observed_at"] == b[clock], "resolution evidence")
        else:
            require(i == 0 and t == "INTENT" and entry["author"] == "client-A", "unexpected entry")
        previous = entry["entry_hash"]
        seen[previous] = entry
    return decisions


def compare_expectations(record: Doc, decisions: list[Doc], case: Doc, ch1_start: str) -> None:
    """Compare two static descriptions; the fixture oracle is never an input to verdict replay."""
    require(decisions == case["expected_replay"], "expected replay")
    chain = record["chain"]
    resolved = chain[-1]["body"].get("outcome") if chain[-1]["type"] == "RESOLUTION" else None
    require(resolved == case["expected_resolution"], "expected resolution")
    exchanges = [e["body"] for e in chain if e["type"] == "EVIDENCE"]
    driver, tap, device = case["driver"], case["b_egress_tap"], case["registrar"]
    require(ms(chain[0]["ts"]) <= ms(driver["intent_durable_at"]) < ms(driver["a_sent_at"]) <
            ms(driver["a_exit_at"]) < ms(driver["b_start_at"]), "handoff boundaries")
    require(ms(chain[decisions[0]["seq"]]["ts"]) <= ms(driver["first_verdict_durable_at"]), "durable decision")
    sent = []
    for ex in exchanges:
        req = ex["request"]
        row = {"at": ex["sent_at"], "method": req["method"], "request_id": req["request_id"]}
        if req["method"] == "cancel_if_current":
            require(ms(driver["first_verdict_durable_at"]) < ms(ex["sent_at"]), "mutation before durable verdict")
            row.update(req["if_current"])
        require(ms(driver["b_start_at"]) <= ms(row["at"]) <= ms(driver["b_exit_at"]), "tap window")
        sent.append(row)
    writes = sum(r["method"] not in READS for r in sent)
    require(sent == tap["requests"] and writes == tap["mutating_requests"] and
            len(sent) - writes == tap["read_requests"], "egress expectation")
    require(device["b_mutating_received"] == device["b_mutating_rejected"] == writes and
            device["b_mutating_applied"] == 0 and len(device["conditional_decisions"]) == writes,
            "registrar counters")
    actual_writes = [ex for ex in exchanges if ex["request"]["method"] not in READS]
    for ex, observed in zip(actual_writes, device["conditional_decisions"], strict=True):
        reply, req = ex["response"]["payload"], ex["request"]
        require(observed["request_id"] == req["request_id"] and observed["expected"] == req["if_current"] and
                observed["actual"] == {k:device["technician"][k] for k in ("session_id","generation")} and
                not session_matches(observed["expected"], observed["actual"]) and
                observed["linearized_at"] == reply["observed_at"] and
                observed["principal"] == reply["principal"] and observed["authorized_for_requested_owner"] is True and
                reply["authorization"] == "allowed_for_requested_owner" and reply["result"] == "rejected" and
                observed["outcome"] == reply["reason"] and observed["applied"] is False, "atomic refusal")
    streams = device["streams"]
    require(len(streams) == 2 and {s["channel_id"] for s in streams} == {"ch-1", "ch-2"}, "channel coverage")
    begin = ms(device["technician"]["started_at"])
    ticks = range(begin, ms(driver["b_exit_at"]), 10)
    for s in streams:
        if s["channel_id"] == "ch-2":
            start = device["technician"]["started_at"]
            require(all(s[k] == device["technician"][k] for k in ("session_id", "generation")),
                    "technician stream identity")
        else:
            start = ch1_start
            require((s["session_id"], s["generation"]) == ("s-91", 9), "adjacent stream identity")
        require(s["state_at_window_end"] == "active" and s["sample_rate_hz"] == 100 and
                [ms(x["at"]) for x in s["samples"]] == list(ticks), "sample window")
        for i, sample in enumerate(s["samples"]):
            require(sample["index"] == s["samples"][0]["index"] + i and
                    ms(sample["at"]) == ms(start) + 10 * sample["index"], "continuity")
        boundary = device["conditional_decisions"][0]["linearized_at"] if writes else chain[decisions[0]["seq"]]["ts"]
        require(s["samples"][0]["at"] < boundary < s["samples"][-1]["at"], "samples must straddle decision")
    own_start = {"response_dropped_after_start_commit": 1, "request_dropped_before_registrar": 0}
    require(device["starts_ch2"] == {"original_operation":own_start[driver["a_failure"]], "technician":1} and
            device["original"]["operation_id"] == record["operation_id"] and
            device["technician"]["state_at_b_exit"] == "active", "case start counts")
    if device["starts_ch2"]["original_operation"] == 1:
        history = next(payload(e) for e in chain if e["type"] == "EVIDENCE" and payload(e).get("status") == "completed")
        current = next(payload(e) for e in chain if e["type"] == "EVIDENCE" and
                       payload(e).get("kind") == "channel_snapshot" and not same_binding(payload(e), chain[0]["body"]))
        require(device["original"]["completed_at"] == history["status_since"] and
                device["original"]["state"] == "completed" and device["original"]["completion_cause"] ==
                "duration_elapsed", "history versus registrar")
        require(all(current[k] == device["technician"][k] for k in ("operation_id", "session_id", "generation")) and
                current["status_since"] == device["technician"]["started_at"] and
                current["owner_binding"] == next(s["owner_binding"] for s in streams if s["channel_id"] == "ch-2"),
                "observed current binding versus technician stream")
    else:
        require(device["original"]["state"] == "not_started" and decisions[-1]["original_operation"] == "unknown",
                "oracle truth leaked into client verdict")


def main() -> None:
    initial, profile = load("intent.json"), load("profile.json")
    records = {name: load(filename) for name, filename in
               (("race", "race-17-18.json"), ("unknown", "unknown.json"))}
    replay = {name: verify_journal(record, initial, profile) for name, record in records.items()}
    oracle = load("expected-observations.json")
    require(oracle["kind"] == "synthetic_expectations", "fixture provenance")
    for name, record in records.items():
        case = oracle["cases"][name]
        compare_expectations(record, replay[name], case, oracle["ch1_started_at"])
        states = " -> ".join(f"{r['original_operation']}/{r['current_resource']}" for r in replay[name])
        print(f"{name}: {states}; expected B writes={case['b_egress_tap']['mutating_requests']}, applied=0")
    print("OK: offline fixture checks only.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError, StopIteration, InvalidSignature, ValidationError) as error:
        sys.exit(f"Invalid examples: {type(error).__name__}: {error}")
