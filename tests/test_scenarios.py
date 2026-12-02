"""The failure scenarios in `examples/` give the results their documents state."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))

import revoked_access  # noqa: E402
import stale_grant  # noqa: E402


class ScenarioTests(unittest.TestCase):
    def test_a_stale_grant_is_seen_by_the_store_and_only_acknowledged_by_the_caller(self) -> None:
        rows = [row for by_registration in (False, True) for row in stale_grant.run(by_registration)]
        self.assertEqual({(row["store"], row["plan"]): row["status"] for row in rows}, stale_grant.EXPECTED)
        stale = next(row for row in rows if row["store"] == "keyed by user only" and row["witness"] == "actor")
        self.assertEqual((stale["grant_used"], stale["effect"]), ("registration-1", "ruled_out"))
        blind = next(row for row in rows if row["witness"] == "caller")
        self.assertEqual(blind["cannot_report"], ["repeated", "ruled_out"])

    def test_a_revocation_that_did_not_end_the_grant_needs_a_state_requirement_to_show(self) -> None:
        rows = [row for ends_upstream in (False, True) for row in revoked_access.run(ends_upstream)]
        self.assertEqual({(row["service"], row["plan"]): row["status"] for row in rows}, revoked_access.EXPECTED)
        kept = [row for row in rows if row["service"] == "deletes its own record only"]
        self.assertEqual([(row["effect"], row["resource"]) for row in kept],
                         [("acknowledged", "not_applicable"), ("unknown", "different"), ("ruled_out", "different")])


if __name__ == "__main__":
    unittest.main()
