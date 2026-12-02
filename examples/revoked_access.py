"""A service answers "revoked" while the system that honours the grant still accepts it.

The commitment is a state: after the revocation the grant opens nothing. A service receives the revocation and
answers 200. One variant deletes only its own record of the grant; the other also ends the grant at the system
that honours it. Three plans look at the same two runs.

    python examples/revoked_access.py            print the six results
    python examples/revoked_access.py --json     the same as JSON

Standard library, this package and its dependency `cryptography`. No network, no clock: every time is fixed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import case
from flightrecord.codec import digest

SUBJECT = {"service": "records", "user": "u-1", "grant": "g-1"}
AT, CUTOFF = "2026-01-01T00:00:01Z", "2026-01-01T00:00:02Z"


class Upstream:
    """The system that honours grants."""

    def __init__(self) -> None:
        self.active = {"g-1"}

    def accepts(self, grant: str) -> bool:
        return grant in self.active


class Service:
    """Holds its own record of the grant and answers the revocation."""

    def __init__(self, upstream: Upstream, ends_upstream: bool) -> None:
        self.upstream, self.ends_upstream = upstream, ends_upstream
        self.rows = {"g-1"}

    def revoke(self, grant: str) -> int:
        self.rows.discard(grant)
        if self.ends_upstream:
            self.upstream.active.discard(grant)
        return 200


def run(ends_upstream: bool) -> list[case.Doc]:
    client_key, upstream_key = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    public = lambda key: case.encode(key.public_key().public_bytes_raw())  # noqa: E731
    upstream = Upstream()
    answer = Service(upstream, ends_upstream).revoke("g-1")
    still_accepted = upstream.accepts("g-1")
    profiles = {
        # The client holds the reply and nothing else.
        "caller-view": {"observers": {"client": public(client_key)}, "witness": "caller", "resources": None,
                        "fresh_for_ms": None, "outcomes": {"revoke_acknowledged": "confirmed", "no_answer": "pending"}},
        # The honouring system reads its own state. "Still accepted" is no terminal contradiction of an
        # occurrence, so the occurrence stays unknown and the current state is a resource reading.
        "upstream-state": {"observers": {"upstream": public(upstream_key)}, "witness": "independent",
                           "fresh_for_ms": 60000, "outcomes": {"end_recorded": "confirmed", "unresolved": "unknown"},
                           "resources": {"rejected": "matches", "accepted": "different", "unavailable": "unknown"}},
    }
    plans = (("the caller is the only witness", "caller-view", None),
             ("upstream reads an occurrence", "upstream-state", None),
             ("upstream reads a state requirement", "upstream-state", "state"))
    rows = []
    for label, profile, requires in plans:
        effect = {"id": "ended", "title": "The grant no longer opens the user's data", "profile": profile,
                  "subject": SUBJECT}
        if requires:
            effect["requires"] = requires
        plan = {"id": "end-revoked-access", "title": "End the access the user revoked", "steward": "service-on-call",
                "rules": case.RULES, "effects": [effect], "profiles": {profile: profiles[profile]}}
        if profile == "caller-view":
            observer, key = "client", client_key
            observation = {"subject": SUBJECT, "outcome": "revoke_acknowledged", "outcome_at": AT, "resource": None,
                           "resource_at": None, "facts": {"status": str(answer)}}
        else:
            observer, key = "upstream", upstream_key
            observation = {"subject": SUBJECT, "outcome": "unresolved" if still_accepted else "end_recorded",
                           "outcome_at": AT, "resource": "accepted" if still_accepted else "rejected",
                           "resource_at": AT, "facts": {"probe": "read with the revoked grant"}}
        bundle = case.attest(case.empty(plan), digest(plan), "ended", observer, AT, observation, key)
        report = case.assess(bundle, digest(plan), CUTOFF)
        row = report["effects"][0]
        rows.append({"service": "ends the grant upstream" if ends_upstream else "deletes its own record only",
                     "plan": label, "witness": row["witness"], "effect": row["outcome"], "resource": row["resource"],
                     "status": report["status"]})
    return rows


EXPECTED = {("deletes its own record only", "the caller is the only witness"): "acknowledged_only",
            ("deletes its own record only", "upstream reads an occurrence"): "open",
            ("deletes its own record only", "upstream reads a state requirement"): "needs_review",
            ("ends the grant upstream", "the caller is the only witness"): "acknowledged_only",
            ("ends the grant upstream", "upstream reads an occurrence"): "effects_confirmed",
            ("ends the grant upstream", "upstream reads a state requirement"): "effects_confirmed"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    table = [row for ends_upstream in (False, True) for row in run(ends_upstream)]
    if args.json:
        print(json.dumps(table, indent=1))
    else:
        for row in table:
            print(f"{row['service']:<27} | {row['plan']:<34} | witness: {row['witness']:<11} | "
                  f"effect: {row['effect']:<12} | resource: {row['resource']:<14} | {row['status']}")
    return 0 if all(EXPECTED[(row["service"], row["plan"])] == row["status"] for row in table) else 1


if __name__ == "__main__":
    sys.exit(main())
