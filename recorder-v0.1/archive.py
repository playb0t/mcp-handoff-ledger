"""A's read-only replay of live recorder extensions (L1, availability and registry coverage)."""
from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"spec"/"examples"))
import check_examples as core
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

Doc = dict[str, Any]
require = core.require


def verified_reply(body: Doc, prof: Doc, key: Ed25519PublicKey, intent: Doc) -> tuple[Doc, str]:
    req = body["request"]
    method = req["method"]
    require(req["target_id"] == body["source"] == prof["target_id"] and
            req["channel_id"] == prof["channel_id"] and body["collector"] == "client-B", "endpoint")
    if "error" in body:
        return {}, "L0"
    resp = body["response"]
    if any(k in resp for k in ("key_id","alg","signature","payload")):
        require(resp["key_id"] == prof["key_id"] and resp["alg"] == "Ed25519", "key pin")
        p, level = resp["payload"], "L2"
        key.verify(core.decode(resp["signature"]),core.canonical(p))
    elif core.bare_observation(method, resp):
        return {}, "L0"
    else:
        require(prof.get("trust_local_l1") is True and resp.get("kind") in ("channel_snapshot","operation_history"),
                "untrusted unsigned source")
        p, level = resp, "L1"
    require(p["request_digest"] == core.digest(req) and p["challenge"] == req["challenge"] and
            p["target_id"] == req["target_id"] and p["channel_id"] == req["channel_id"] and
            body["sent_at"] <= p["observed_at"] <= body["received_at"], "signed request or time")
    if method == "read_operation":
        require(req["operation_id"] == intent["operation_id"] and p["operation_id"] == req["operation_id"], "lookup identity")
        if p["kind"] == "operation_history":
            require(core.same_binding(p,intent), "historical identity")
        else:
            require(level == "L2" and p["kind"] == "registry_lookup" and p["status"] == "not_found" and
                    p["owner_binding"] == intent["owner_binding"] and
                    p["complete_from"] <= p["complete_through"] == p["observed_at"], "authority for registry absence")
    elif method == "read_channel":
        require((p["kind"] == "channel_snapshot" and p["status"] == "active") or
                (level == "L2" and p["kind"] == "channel_availability" and p["status"] == "idle"),"channel view")
    elif method == "start_recording":
        require(level=="L2" and p["kind"]=="start_ack" and core.same_binding(p,intent), "start acknowledgment")
    else:
        require(level=="L2" and method=="cancel_if_current" and p["kind"]=="conditional_cancel_result" and
                p["principal"]==prof["client_b_authorization"]["principal"], "cancel receipt")
    return p, level


def replay(record: Doc, initial: Doc, profile: Doc) -> list[Doc]:
    if not profile.get("extended_reader"):
        return core.verify_journal(record,initial,profile)
    core.wire_schema().validate(record)
    chain = record["chain"]
    require({**record,"chain":chain[:1]} == initial, "handoff changed")
    intent = chain[0]["body"]
    require(intent["operation_id"]==record["operation_id"] and intent["target_id"]==profile["target_id"] and
            intent["canonical_params"]["channel_id"]==profile["channel_id"] and intent["intent_hash"]==
            core.digest({k:intent[k] for k in ("target_id","owner_binding","action","canonical_params")}), "intent")
    key = Ed25519PublicKey.from_public_bytes(core.decode(profile["public_key_raw_base64url"]))
    previous = None
    facts: dict[str,tuple[Doc,str,Doc]] = {}
    latest: dict[str,str] = {}
    nonces: set[str] = set()
    outcomes: list[Doc] = []
    decision = None
    grant = profile["client_b_authorization"]
    for idx, e in enumerate(chain):
        body, typ = e["body"],e["type"]
        initial_ack = idx == 1 and typ == "EVIDENCE" and e["author"] == "client-A"
        require(e["seq"]==idx and e["prev_hash"]==previous and
                e["entry_hash"]==core.digest({k:v for k,v in e.items() if k!="entry_hash"}) and
                e["author"]==("client-A" if idx==0 or initial_ack else "client-B") and
                (idx==0 or e["ts"]>=chain[idx-1]["ts"]), "archive integrity")
        previous=e["entry_hash"]
        if typ == "INTENT":
            continue
        if initial_ack:
            core.verify_start_ack(e, intent, profile, key)
            require(body["sent_at"] >= chain[0]["ts"], "start before intent")
            nonces.add(body["request"]["challenge"])
            continue
        if typ == "EVIDENCE":
            req=body["request"]; method=req["method"]
            require(req["challenge"] not in nonces and body["sent_at"]<=body["received_at"]<=e["ts"],"request replay")
            nonces.add(req["challenge"])
            obs,level=verified_reply(body,profile,key,intent)
            if method not in ("read_channel","read_operation"):
                require(decision is not None and body["verdict_ref"]==decision["entry_hash"] and
                        decision["body"]["next_action"]["request"]==req and decision["ts"]<=body["sent_at"] and
                        body["sent_at"]<min(intent["expires_at"],grant["valid_before"]), "dispatch without valid choice")
                if method == "cancel_if_current":
                    claim = decision["body"]["current_resource"]
                    current, achieved, _ = facts[claim["evidence_ref"]]
                    require(0 <= core.ms(body["sent_at"]) - core.ms(claim["as_of"]) <= profile["max_observation_age_ms_inclusive"],
                            "observation expired before dispatch")
                    core.verify_choice(decision["body"]["next_action"], decision["body"]["original_operation"]["status"],
                                       claim["verdict"], current, intent, profile, body["sent_at"], achieved)
                latest.clear()
            else:
                latest[method]=previous
            facts[previous]=(obs,level,body)
            continue
        if typ == "RESOLUTION":
            require(decision and idx==len(chain)-1 and body["verdict_ref"]==decision["entry_hash"] and
                    body["operation_id"]==intent["operation_id"] and all(h in facts for h in body["evidence_refs"]), "closure")
            original=decision["body"]["original_operation"]
            require(original["evidence_ref"] in body["evidence_refs"] and original["status"] in ("completed","cancelled")
                    and body["outcome"]=="confirmed_"+original["status"],"terminal evidence")
            time_field="completion_observed_at" if original["status"]=="completed" else "cancellation_observed_at"
            require(body[time_field]==original["as_of"],"resolution observation time")
            continue
        if core.check_transport_verdict(e, chain[idx-1], profile):
            latest.clear()
            decision = e
            outcomes.append({"seq": idx, "original_operation": "unknown", "current_resource": "UNKNOWN"})
            continue
        require(body["profile_digest"]==core.digest(profile) and body["trust_profile"]==profile["profile_id"] and
                body["rules_version"]==profile["rules_version"] and all(h in facts for h in body["evidence_refs"]),"policy")
        views=[]
        for field, method in (("original_operation","read_operation"),("current_resource","read_channel")):
            claim=body[field]; h=claim["evidence_ref"]
            require(h in body["evidence_refs"] and h==latest.get(method,latest.get("read_channel")),"view source")
            p,level,src=facts[h]
            require(claim["as_of"]==p.get("observed_at",src["received_at"]) and
                    claim["time_basis"]==("executor_observation" if p else "collector_receive"),"view clock")
            views.append((p,level))
        (hist,_),(live,level)=views
        covered=(hist.get("kind")=="registry_lookup" and hist["complete_from"]<=chain[0]["ts"])
        status=hist["status"] if hist.get("kind")=="operation_history" else "not_started" if covered else "unknown"
        missing=set()
        if status=="unknown": missing.add("original_operation.status")
        verdict="UNKNOWN"
        if not live:
            missing.update(core.GAPS-{"original_operation.status"})
        elif core.ms(e["ts"])-core.ms(live["observed_at"])>profile["max_observation_age_ms_inclusive"]:
            missing.add("current.freshness")
        elif live["kind"]=="channel_availability":
            if covered: verdict="NOT_STARTED"
            else: missing.add("current.active_session")
        elif "owner_binding" not in live:
            missing.add("current.owner_binding")
        elif not core.same_binding(live,intent):
            verdict="FOREIGN"
        elif hist and (status!="active" or not core.session_matches(hist,live)):
            missing.add("consistent_session_binding")
        else:
            verdict="CONFIRMED_OWN"
        require(body["original_operation"]["status"]==status and body["current_resource"]["verdict"]==verdict and
                body["current_resource"]["level"]==level and set(body["missing_evidence"])==missing, "replay disagrees")
        action=body["next_action"]; kind=action["kind"]
        if kind=="retry_same_operation":
            req=action["request"]
            require(verdict=="NOT_STARTED" and live["atomic_deduplication"] is True and
                    "retry_same_operation" in grant["permissions"] and grant["valid_from"]<=e["ts"]<
                    min(grant["valid_before"],intent["expires_at"]) and req["target_id"]==intent["target_id"] and
                    req["canonical_params"]==intent["canonical_params"] and req["channel_id"]==live["channel_id"] and
                    core.same_binding(req,intent),"unsafe retry")
        else:
            core.verify_choice(action,status,verdict,live,intent,profile,e["ts"],level)
        decision=e
        outcomes.append({"seq":idx,"original_operation":status,"current_resource":verdict})
    return outcomes
