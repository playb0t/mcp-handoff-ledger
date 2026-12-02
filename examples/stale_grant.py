"""A client reuses a stored grant after its registration changed, and a case file shows who can see it.

A client signs in under one registration and stores the grant. The registration is replaced. The next call
goes out with whatever the store returns. Two stores are run against two plans.

    python examples/stale_grant.py            print the four results
    python examples/stale_grant.py --json     the same as JSON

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

SUBJECT = {"service": "records", "user": "u-1", "call": "c-1"}
AT, CUTOFF = "2026-01-01T00:00:01Z", "2026-01-01T00:00:02Z"


class GrantStore:
    """Keeps one grant per key. The key is the user alone, or the user and the registration."""

    def __init__(self, by_registration: bool) -> None:
        self.by_registration = by_registration
        self.grants: dict[str, str] = {}

    def key(self, user: str, registration: str) -> str:
        return f"{user}/{registration}" if self.by_registration else user

    def sign_in(self, user: str, registration: str) -> None:
        self.grants[self.key(user, registration)] = registration

    def grant_for(self, user: str, registration: str) -> str:
        """The registration the returned grant was issued to. Nothing stored for this key: sign in again."""
        if self.key(user, registration) not in self.grants:
            self.sign_in(user, registration)
        return self.grants[self.key(user, registration)]


def run(by_registration: bool) -> list[case.Doc]:
    store_key, caller_key = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    public = lambda key: case.encode(key.public_key().public_bytes_raw())  # noqa: E731
    store = GrantStore(by_registration)
    store.sign_in("u-1", "registration-1")
    used = store.grant_for("u-1", "registration-2")  # the registration changed before this call
    profiles = {
        "grant-store": {"observers": {"store": public(store_key)}, "witness": "actor", "resources": None,
                        "fresh_for_ms": None,
                        "outcomes": {"grant_of_current_registration": "confirmed",
                                     "grant_of_other_registration": "ruled_out", "no_grant": "unknown"}},
        "caller-view": {"observers": {"client": public(caller_key)}, "witness": "caller", "resources": None,
                        "fresh_for_ms": None, "outcomes": {"call_answered": "confirmed", "no_answer": "pending"}},
    }
    readings = {
        "grant-store": ("store", store_key,
                        "grant_of_current_registration" if used == "registration-2" else "grant_of_other_registration"),
        "caller-view": ("client", caller_key, "call_answered"),  # the service answered either way
    }
    rows = []
    for label, profile in (("the store is the witness", "grant-store"), ("the caller is the only witness", "caller-view")):
        plan = {"id": "call-as-registered", "title": "Call the service as the currently registered client",
                "steward": "integration-on-call", "rules": case.RULES,
                "effects": [{"id": "identity", "title": "The call used a grant issued to the current registration",
                             "profile": profile, "subject": SUBJECT}],
                "profiles": {profile: profiles[profile]}}
        observer, key, native = readings[profile]
        bundle = case.attest(case.empty(plan), digest(plan), "identity", observer, AT,
                             {"subject": SUBJECT, "outcome": native, "outcome_at": AT, "resource": None,
                              "resource_at": None, "facts": {"grant_registration": used}}, key)
        report = case.assess(bundle, digest(plan), CUTOFF)
        rows.append({"store": "keyed by user and registration" if by_registration else "keyed by user only",
                     "plan": label, "grant_used": used, "witness": report["effects"][0]["witness"],
                     "effect": report["effects"][0]["outcome"], "status": report["status"],
                     "cannot_report": report["blind"][0]["cannot_report"]})
    return rows


EXPECTED = {("keyed by user only", "the store is the witness"): "needs_review",
            ("keyed by user only", "the caller is the only witness"): "acknowledged_only",
            ("keyed by user and registration", "the store is the witness"): "effects_confirmed",
            ("keyed by user and registration", "the caller is the only witness"): "acknowledged_only"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    table = [row for by_registration in (False, True) for row in run(by_registration)]
    if args.json:
        print(json.dumps(table, indent=1))
    else:
        for row in table:
            print(f"{row['store']:<30} | {row['plan']:<29} | grant of: {row['grant_used']:<14} | "
                  f"witness: {row['witness']:<6} | effect: {row['effect']:<12} | {row['status']}")
    return 0 if all(EXPECTED[(row["store"], row["plan"])] == row["status"] for row in table) else 1


if __name__ == "__main__":
    sys.exit(main())
