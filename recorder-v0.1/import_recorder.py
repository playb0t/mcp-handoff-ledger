"""Project a verified v0.1 journal into a signed case using an explicitly chosen local observer."""
from __future__ import annotations

import argparse
from pathlib import Path
import json
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from client_a import read
from flightrecord import case
from flightrecord.codec import digest, write_json
from verify import verify_documents


def project(record: case.Doc, intent: case.Doc, trust: case.Doc, key: Ed25519PrivateKey,
            head: str | None, steward: str, *, at: str | None = None) -> case.Doc:
    replay = verify_documents(record, intent, trust, head)
    subject = {"operation": replay["operation_id"], "intent": intent["chain"][0]["entry_hash"],
               "native_profile": digest(trust)}
    profile = {"observers": {"recorder-reader": case.encode(key.public_key().public_bytes_raw())},
               "outcomes": {"active": "confirmed", "completed": "confirmed", "cancelled": "unknown",
                            "unknown": "unknown", "not_started": "unknown"},
               "resources": {"CONFIRMED_OWN": "matches", "FOREIGN": "different", "UNKNOWN": "unknown",
                             "NOT_STARTED": "unknown"},
               "fresh_for_ms": trust["max_observation_age_ms_inclusive"]}
    # The archive has a sub-second freshness window. Preserve it exactly in the case profile.
    plan = {"id": replay["operation_id"], "title": "Original recording was active or completed", "steward": steward,
            "effects": [{"id": "recording", "title": "Evidence of an original recording",
                         "profile": "recorder-replay/1", "subject": subject}],
            "profiles": {"recorder-replay/1": profile}}
    bundle = case.empty(plan)
    anchor = digest(plan)
    available = at or case.now()
    case.instant(available)
    for decision in replay["decisions"]:
        entry = record["chain"][decision["seq"]]
        body = entry["body"]
        native = {"subject": subject, "outcome": decision["original_operation"], "resource": decision["current_resource"],
                  "outcome_at": decision["operation_as_of"], "resource_at": decision["resource_as_of"],
                  "facts": {"native_verdict_entry": entry["entry_hash"],
                            "native_operation_evidence": body["original_operation"]["evidence_ref"],
                            "native_resource_evidence": body["current_resource"]["evidence_ref"],
                            "native_level": decision["evidence_level"], "native_action": decision["recorded_action"],
                            "native_head": replay["record_head"]}}
        # Project historical observation times. Availability in this new snapshot begins at import.
        bundle = case.attest(bundle, anchor, "recording", "recorder-reader", available, native, key)
    return bundle


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("record", type=Path)
    p.add_argument("--intent", required=True, type=Path)
    p.add_argument("--profile", required=True, type=Path)
    p.add_argument("--key", required=True, type=Path)
    p.add_argument("--steward", required=True)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--head")
    p.add_argument("--at", help="explicit availability time for simulated clocks (UTC)")
    args = p.parse_args()
    from cryptography.exceptions import InvalidSignature
    from jsonschema.exceptions import ValidationError

    try:
        private = serialization.load_pem_private_key(args.key.read_bytes(), password=None)
        case.require(isinstance(private, Ed25519PrivateKey), "expected an Ed25519 observer")
        bundle = project(read(args.record), read(args.intent), read(args.profile), private, args.head, args.steward, at=args.at)
        write_json(args.out, bundle)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError,
            InvalidSignature, ValidationError) as exc:
        print(f"Import rejected: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"anchor": digest(bundle["plan"]), "snapshot": digest(bundle)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
