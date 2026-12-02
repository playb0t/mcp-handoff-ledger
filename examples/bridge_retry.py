"""A chat bridge loses a reply, the platform retries, and a case file shows what happened.

The bridge below is the whole system under observation: an incoming event runs one turn and sends
one reply. The first send fails on purpose. Two variants of the bridge are run against two plans.

    python examples/bridge_retry.py            print the four results
    python examples/bridge_retry.py --out DIR  also write the case files and print each plan digest
                                               (DIR must not already hold them)

Standard library, this package and its dependency `cryptography`. No network, no clock: every time below is fixed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case
from flightrecord.codec import digest, write_json

EVENT = "evt-1"
SUBJECT = {"channel": "chat", "event": EVENT}
TIMES = ("2026-01-01T00:00:01Z", "2026-01-01T00:00:02Z")
CUTOFF = "2026-01-01T00:00:03Z"


class Bridge:
    """Deduplicates incoming events and keeps its own log of the turns it ran."""

    def __init__(self, keep_prepared_reply: bool) -> None:
        self.keep_prepared_reply = keep_prepared_reply
        self.claimed: set[str] = set()
        self.prepared: dict[str, str] = {}
        self.turn_log: list[str] = []

    def turn(self, event: str) -> str:
        self.turn_log.append(event)
        return "Your request is filed."

    def deliver(self, event: str, send) -> int:
        if event in self.claimed:
            return 200
        self.claimed.add(event)
        reply = self.prepared.get(event) or self.turn(event)
        try:
            send(reply)
        except ConnectionError:
            if self.keep_prepared_reply:
                self.prepared[event] = reply
            self.claimed.discard(event)  # let the platform retry the delivery
            return 500
        self.prepared.pop(event, None)
        return 200


class Caller:
    """The chat platform: its first delivery of the reply fails, and it retries the event."""

    def __init__(self) -> None:
        self.replies: list[str] = []
        self.failures_left = 1

    def send(self, reply: str) -> None:
        if self.failures_left:
            self.failures_left -= 1
            raise ConnectionError("reply not delivered")
        self.replies.append(reply)


def plans(bridge_key: str, caller_key: str) -> dict[str, case.Doc]:
    """Two plans for the same commitment. They differ in who is able to witness the turn."""
    own_log = {"observers": {"bridge-turn-log": bridge_key}, "witness": "actor", "resources": None, "fresh_for_ms": None,
               "outcomes": {"ran_once": "confirmed", "ran_repeatedly": "repeated", "not_run": "unknown"}}
    caller_view = {"observers": {"platform": caller_key}, "witness": "caller", "resources": None, "fresh_for_ms": None,
                   "outcomes": {"reply_seen": "confirmed", "no_reply_yet": "pending"}}
    # For the delivery of the reply the platform is the system of record: it is where the reply arrives.
    delivery = {"observers": {"platform": caller_key}, "witness": "independent", "resources": None, "fresh_for_ms": None,
                "outcomes": {"reply_seen": "confirmed", "no_reply_yet": "pending"}}

    def plan(name: str, turn_profile: str) -> case.Doc:
        return {"id": name, "title": "Answer one chat event: run the turn once and deliver the reply", "rules": case.RULES,
                "steward": "bridge-on-call",
                "effects": [{"id": "turn", "title": "The turn ran exactly once", "profile": turn_profile, "subject": SUBJECT},
                            {"id": "reply", "title": "The reply reached the user", "profile": "delivery",
                             "subject": SUBJECT}],
                "profiles": {"turn-log": own_log, "delivery": delivery} if turn_profile == "turn-log"
                else {"caller-view": caller_view, "delivery": delivery}}

    return {"bridge keeps a turn log": plan("with-turn-log", "turn-log"),
            "caller is the only witness": plan("caller-only", "caller-view")}


def observe(bridge: Bridge, caller: Caller, at: str) -> dict[str, case.Doc]:
    """Native observations, as each party can state them from its own records."""
    runs = bridge.turn_log.count(EVENT)
    base = {"subject": SUBJECT, "outcome_at": at, "resource": None, "resource_at": None}
    return {"bridge-turn-log": {**base, "outcome": "not_run" if runs == 0 else "ran_once" if runs == 1 else "ran_repeatedly",
                                "facts": {"turns_logged": str(runs)}},
            "platform": {**base, "outcome": "reply_seen" if caller.replies else "no_reply_yet",
                         "facts": {"replies_seen": str(len(caller.replies))}}}


def run(keep_prepared_reply: bool, out: Path | None = None) -> dict[str, list[case.Doc]]:
    """Deliver one event twice and review both plans after each delivery."""
    keys = {"bridge-turn-log": Ed25519PrivateKey.generate(), "platform": Ed25519PrivateKey.generate()}
    public = {name: case.encode(key.public_key().public_bytes_raw()) for name, key in keys.items()}
    bridge, caller = Bridge(keep_prepared_reply), Caller()
    results: dict[str, list[case.Doc]] = {}
    bundles = {label: case.empty(plan) for label, plan in plans(public["bridge-turn-log"], public["platform"]).items()}
    for at in TIMES:
        bridge.deliver(EVENT, caller.send)
        seen = observe(bridge, caller, at)
        for label, bundle in bundles.items():
            anchor = digest(bundle["plan"])
            for effect in bundle["plan"]["effects"]:
                observer = next(iter(bundle["plan"]["profiles"][effect["profile"]]["observers"]))
                bundle = case.attest(bundle, anchor, effect["id"], observer, at, seen[observer], keys[observer])
            bundles[label] = bundle
            report = case.assess(bundle, anchor, CUTOFF)
            results.setdefault(label, []).append(report)
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        name = "keeps-reply" if keep_prepared_reply else "reruns-turn"
        for bundle in bundles.values():
            path = out / f"{name}-{bundle['plan']['id']}.json"
            write_json(path, bundle)
            print(f"{path.name}  plan digest {digest(bundle['plan'])}")
    results["turns the bridge really ran"] = [{"count": bridge.turn_log.count(EVENT)}]
    return results


EXPECTED = {(False, "bridge keeps a turn log"): ["open", "needs_review"],
            (False, "caller is the only witness"): ["open", "acknowledged_only"],
            (True, "bridge keeps a turn log"): ["open", "effects_confirmed"],
            (True, "caller is the only witness"): ["open", "acknowledged_only"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, help="directory for the case files")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    table = []
    for keep in (False, True):
        results = run(keep, args.out)
        turns = results.pop("turns the bridge really ran")[0]["count"]
        for label, reports in results.items():
            turn = next(row for row in reports[-1]["effects"] if row["id"] == "turn")
            table.append({"bridge": "keeps the prepared reply" if keep else "reruns the turn on a retry",
                          "plan": label, "turns_run": turns, "witness_of_turn": turn["witness"],
                          "turn_outcome": turn["outcome"], "status": [r["status"] for r in reports],
                          "as_expected": [r["status"] for r in reports] == EXPECTED[(keep, label)]})
    if args.json:
        print(json.dumps(table, indent=1))
    else:
        for row in table:
            print(f"{row['bridge']:<26} | {row['plan']:<26} | turns run: {row['turns_run']} | "
                  f"witness: {row['witness_of_turn']:<6} | turn: {row['turn_outcome']:<9} | "
                  f"{' -> '.join(row['status'])}")
    return 0 if all(row["as_expected"] for row in table) else 1


if __name__ == "__main__":
    sys.exit(main())
