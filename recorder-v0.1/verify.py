"""Replay a portable Flight Record against a separately supplied intent and trust profile."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from jsonschema.exceptions import ValidationError

from archive import replay
from client_a import read


def verify(record_path: Path, intent_path: Path, profile_path: Path, head: str | None) -> dict[str, Any]:
    return verify_documents(read(record_path), read(intent_path), read(profile_path), head)


def verify_documents(record: dict[str, Any], initial: dict[str, Any], profile: dict[str, Any],
                     head: str | None) -> dict[str, Any]:
    if not all(isinstance(obj, dict) for obj in (record, initial, profile)):
        raise ValueError("record, intent and profile must be JSON objects")
    profiles = {"local-recorder-L2/v1": False, "local-registry-extensions/v1": True}
    profile_id = profile["profile_id"]
    if (profile_id not in profiles or profile.get("extended_reader", False) is not profiles[profile_id]
            or profile["rules_version"] != "FlightRecord-v0.1/examples-1"):
        raise ValueError("unsupported replay profile or rules version")
    decisions = replay(record, initial, profile)
    tip = record["chain"][-1]["entry_hash"]
    if head is not None and head != tip:
        raise ValueError("record does not match the retained head")

    history = []
    for decision in decisions:
        body = record["chain"][decision["seq"]]["body"]
        history.append({
            **decision,
            "operation_as_of": body["original_operation"]["as_of"],
            "resource_as_of": body["current_resource"]["as_of"],
            "evidence_level": body["current_resource"]["level"],
            "recorded_action": body["next_action"]["kind"],
            "missing_evidence": body["missing_evidence"],
        })
    return {
        "status": "replayed", "operation_id": record["operation_id"], "profile": profile_id,
        "record_head": tip, "retained_head_checked": head is not None, "decisions": history,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path, help="returned operation journal")
    parser.add_argument("--intent", required=True, type=Path, help="trusted original single-entry journal")
    parser.add_argument("--profile", required=True, type=Path, help="independently trusted registrar profile")
    parser.add_argument("--head", help="independently retained sha256: digest of the final entry")
    parser.add_argument("--json", action="store_true", help="emit a machine-readable result")
    args = parser.parse_args()
    if args.head is not None and not re.fullmatch(r"sha256:[0-9a-f]{64}", args.head):
        parser.error("--head requires sha256: followed by 64 lowercase hex characters")
    try:
        report = verify(args.record, args.intent, args.profile, args.head)
    except OSError as exc:
        status, message, code = "input_error", str(exc), 2
    except InvalidSignature:
        status, message, code = "rejected", "invalid registrar signature", 1
    except ValidationError as exc:
        status, message, code = "rejected", f"schema check failed at {exc.json_path}", 1
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError) as exc:
        status, message, code = "rejected", str(exc) or type(exc).__name__, 1
    else:
        if args.json:
            print(json.dumps(report, ensure_ascii=True))
        else:
            print(f"Replayed operation {report['operation_id']} ({report['profile']})")
            for step in report["decisions"]:
                print(f"  #{step['seq']}  operation={step['original_operation']} at {step['operation_as_of']}"
                      f"  resource={step['current_resource']} at {step['resource_as_of']}"
                      f"  {step['evidence_level']}  action={step['recorded_action']}")
                if step["missing_evidence"]:
                    print("    Missing: " + ", ".join(step["missing_evidence"]))
            if not report["decisions"]:
                print("  No handoff decision recorded.")
            print("Record head:", report["record_head"])
            print("Retained head:", "matched" if report["retained_head_checked"] else "not supplied")
        return 0
    if args.json:
        print(json.dumps({"status": status, "error": message}, ensure_ascii=True))
    else:
        print(f"{status}: {message}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
