"""Decision Reconciliation v0.1. Core is opt-in and separate from review."""
from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import combinations
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from flightrecord import cli
from flightrecord.codec import canonical, digest

T0, T1, T2, T3 = (f"2026-01-01T00:00:0{i}Z" for i in range(4))


def policy_row(name, n):
    return dict(id=name, low=n, high=n, valid_from=T0, valid_until=T2, terms_digest=digest(name))


def version(units, decision="A", reasons=(), at=T0):
    return dict(decision=decision, units=units, at=at,
                mismatches=None if reasons is None else list(reasons))


def group(key, *versions, basis="exhaustive", bound=None):
    return dict(key=[key], basis=basis, bound_to=bound, versions=list(versions))


def document(*rows, targets=(10,), closed=True, registry=True, cap=None):
    policy = dict(type="dr/policy-0.1", scope="run", unit="piece", key_types=["text"],
                  start=T0, end=T2, registry_complete=registry, external_cap=cap,
                  decisions=[policy_row(chr(65 + i) if i < 26 else "D" + str(i), n)
                             for i, n in enumerate(targets)])
    return dict(format="dr/input-0.1", policy=policy,
                observation=dict(type="dr/observation-0.1", source="reader", checked_at=T2,
                                 policy_digest=digest(policy), closed=closed, records=list(rows)))


def sign(doc):
    issuer, observer = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    packet = dict(format="dr/signed-0.1", input=doc,
                  policy_signature=issuer.sign(canonical(doc["policy"])).hex(),
                  observation_signature=observer.sign(canonical(doc["observation"])).hex())
    trust = dict(format="dr/trust-0.1", issuer_key=issuer.public_key().public_bytes_raw().hex(),
                 observer_key=observer.public_key().public_bytes_raw().hex(),
                 packet_digest=digest(packet), policy_digest=digest(doc["policy"]), review_at=T3)
    return packet, trust


def invoke(path, *args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(["reconcile", str(path), *args])
        except SystemExit as exc:
            raise AssertionError(err.getvalue()) from exc
    return code, json.loads(out.getvalue())


class CommandTests(unittest.TestCase):
    def test_joint_decision(self):
        doc = document(group("one", version(1), version(1, "B")), targets=(1, 1))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            path.write_bytes(canonical(doc))
            code, result = invoke(path, "--core", "--require-conforms")
        self.assertEqual(code, 3)
        self.assertEqual(result["verdict"], "discrepancy")
        self.assertEqual([d["verdict"] for d in result["decisions"]], ["unknown", "unknown"])
        self.assertEqual(result["scope"], dict(count=1, minimum=1, maximum=1))
        self.assertEqual(result["evidence"], [dict(key=["one"], flags=["conflict"])])

    def test_signed_requires_explicit_mode(self):
        raw = document(group("one", version(10)))
        packet, trust = sign(raw)
        with tempfile.TemporaryDirectory() as folder:
            p, t = Path(folder) / "packet", Path(folder) / "trust"
            p.write_bytes(canonical(packet))
            t.write_bytes(canonical(trust))
            self.assertEqual(invoke(p, "--trust", str(t), "--require-conforms")[0], 0)
            self.assertEqual(invoke(p, "--core")[1]["error"], "invalid")
            p.write_bytes(canonical(raw))
            self.assertEqual(invoke(p, "--trust", str(t))[0], 1)

    def test_open_gate(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "input"
            p.write_bytes(canonical(document(targets=(0,), closed=False)))
            self.assertEqual(invoke(p, "--core")[0], 0)
            self.assertEqual(invoke(p, "--core", "--require-conforms")[0], 3)


class ProfileTests(unittest.TestCase):
    def evaluate(self, doc):
        from flightrecord.decision import reconcile_core
        return reconcile_core(canonical(doc))

    def test_all_closed_pairs(self):
        for x, y in combinations(range(1, 21), 2):
            r = self.evaluate(document(group("k", version(x), version(y))))
            self.assertEqual(r["verdict"], "unknown" if 10 in (x, y) else "discrepancy")
            self.assertEqual(r["scope"], dict(count=None, minimum=x, maximum=y))
            self.assertEqual(r["minimum_excess"], x - 10 if x > 10 else None)

    def test_range_all_possibilities_allowed(self):
        doc = document(group("a", version(9), version(11)))
        doc["policy"]["decisions"][0].update(low=9, high=11)
        doc["observation"]["policy_digest"] = digest(doc["policy"])
        r = self.evaluate(doc)
        self.assertEqual(r["verdict"], "conforms")
        self.assertEqual(r["evidence"][0]["flags"], ["conflict"])

    def test_three_bases_with_one_more_key(self):
        base = [group("north", version(10)), group("south", version(6, "B"))]
        for basis, bound, minimum, excess, expected in (
            ("unverified", None, 16, None, "unknown"),
            ("occurred", None, 17, 1, "discrepancy"),
            ("occurred", "A", 17, 1, "discrepancy"),
            ("exhaustive", None, 19, 3, "discrepancy"),
        ):
            row = group("ambiguous", version(3), version(5), basis=basis, bound=bound)
            r = self.evaluate(document(*base, row, targets=(10, 6)))
            self.assertEqual((r["verdict"], r["scope"]["minimum"], r["minimum_excess"]),
                             (expected, minimum, excess))
            self.assertEqual(r["decisions"][0]["quantity"]["minimum"],
                             13 if basis == "exhaustive" else 11 if bound else 10)
            self.assertEqual(r["scope"]["maximum"], 21 if basis == "exhaustive" else None)

    def test_owner_alternatives_preserve_scope_total(self):
        r = self.evaluate(document(group("n", version(10)), group("s", version(6, "B")),
                                   group("e", version(3), version(3, "B")), targets=(10, 6)))
        self.assertEqual(r["scope"]["count"], 19)
        self.assertEqual(r["minimum_excess"], 3)
        self.assertEqual([s["verdict"] for s in r["decisions"]], ["unknown", "unknown"])
        self.assertEqual(r["verdict"], "discrepancy")

    def test_open_tail_can_fill_but_cannot_undo(self):
        for x, expected in ((9, "unknown"), (11, "discrepancy")):
            r = self.evaluate(document(group("k", version(x), version(12)), closed=False))
            self.assertEqual(r["verdict"], expected)
            self.assertEqual(r["scope"], dict(count=None, minimum=x, maximum=None))

    def test_unbound_version_keeps_its_event_time(self):
        doc = document(group("x", version(1, None, None, at=T1)), targets=(1, 1))
        doc["policy"]["decisions"][0]["valid_until"] = T1
        doc["observation"]["policy_digest"] = digest(doc["policy"])
        result = self.evaluate(doc)
        self.assertEqual([d["verdict"] for d in result["decisions"]], ["discrepancy", "unknown"])

    def test_missing_and_exact_zero(self):
        for closed in (False, True):
            r = self.evaluate(document(targets=(0,), closed=closed))
            self.assertEqual(r["scope"], dict.fromkeys(("count", "minimum", "maximum"), 0 if closed else None))
            self.assertEqual(r["verdict"], "conforms" if closed else "unknown")

    def test_optional_quantity_and_unknown_terms(self):
        r = self.evaluate(document(group("x", basis="unverified")))
        self.assertEqual(r["scope"], dict(count=None, minimum=None, maximum=None))
        self.assertEqual(r["verdict"], "unknown")
        r = self.evaluate(document(group("x", version(10, reasons=None))))
        self.assertEqual(r["scope"]["count"], 10)
        self.assertEqual(r["verdict"], "unknown")

    def test_other_is_not_a_string_id(self):
        doc = document(group("x", version(10, None, None)))
        doc["policy"]["decisions"][0]["id"] = "OTHER"
        doc["observation"]["policy_digest"] = digest(doc["policy"])
        r = self.evaluate(doc)
        self.assertEqual(r["decisions"][0]["quantity"], dict(count=None, minimum=None, maximum=10))
        self.assertEqual(r["verdict"], "unknown")

    def test_incomplete_register_and_external_cap(self):
        rows = [group("x", version(10)), group("y", version(3, None, None))]
        for cap, expected in ((None, "unknown"), (11, "discrepancy")):
            r = self.evaluate(document(*rows, registry=False, cap=cap))
            self.assertEqual(r["verdict"], expected)
            self.assertEqual(r["minimum_excess"], 2 if cap else None)
        self.assertEqual(self.evaluate(document(rows[0], registry=False))["verdict"], "unknown")
        self.assertEqual(self.evaluate(document(group("x", version(15)), registry=False))["verdict"],
                         "discrepancy")

    def test_joint_cap_counts_required_completion(self):
        doc = document(group("x", version(5)), targets=(0, 5), closed=False, cap=7)
        doc["policy"]["decisions"][0]["high"] = 8
        doc["observation"]["policy_digest"] = digest(doc["policy"])
        r = self.evaluate(doc)
        self.assertEqual([d["verdict"] for d in r["decisions"]], ["unknown", "unknown"])
        self.assertEqual(r["verdict"], "discrepancy")
        self.assertIsNone(r["minimum_excess"])

    def test_portable_utc_clock(self):
        for value in ("2026-01-01T24:00:00Z", "2026-01-01T23:60:00Z", "2026-01-01T23:59:60Z"):
            with self.subTest(value=value):
                d = document(targets=(0,))
                d["policy"]["end"] = value
                d["observation"]["checked_at"] = "2026-01-02T00:00:00Z"
                d["observation"]["policy_digest"] = digest(d["policy"])
                self.assertEqual(self.evaluate(d), {"format": "dr/error-0.1", "error": "invalid"})
        d = document(targets=(0,))
        d["policy"]["end"] = d["observation"]["checked_at"] = "2026-01-01T23:59:59Z"
        d["observation"]["policy_digest"] = digest(d["policy"])
        self.assertEqual(self.evaluate(d)["verdict"], "conforms")

    def test_other_with_spare_capacity_and_complete_registry(self):
        # The sole event fits the cap. It is too late for A, and OTHER
        # is never authorized by a complete registry.
        d = document(group("x", version(1, None, None, at=T1)), targets=(0,))
        d["policy"]["decisions"][0].update(high=5, valid_until=T1)
        d["observation"]["policy_digest"] = digest(d["policy"])
        r = self.evaluate(d)
        self.assertEqual(r["scope"], dict(count=1, minimum=1, maximum=1))
        self.assertEqual(r["scope_cap"], 5)
        self.assertIsNone(r["minimum_excess"])
        self.assertEqual(r["decisions"][0]["verdict"], "unknown")
        self.assertEqual(r["verdict"], "discrepancy")

    def test_effect_time_and_case_time(self):
        doc = document(group("x", version(10, at=T1)))
        doc["policy"]["decisions"][0]["valid_until"] = T1
        doc["observation"]["policy_digest"] = digest(doc["policy"])
        r = self.evaluate(doc)
        self.assertEqual((r["verdict"], r["scope"]["count"]), ("discrepancy", 10))
        for basis in ("exhaustive", "occurred", "unverified"):
            data = document(group("x", version(10, at=T2), basis=basis))
            self.assertEqual(self.evaluate(data)["error"], "invalid")

    def test_normalization_after_digest(self):
        a = group("1", version(10, reasons=("a", "b")))
        b = group("1", version(10, reasons=("b", "a", "b")))
        r = self.evaluate(document(a, b))
        q = self.evaluate(document(b))
        self.assertNotEqual(r.pop("input_digest"), q.pop("input_digest"))
        self.assertEqual(r, q)
        self.assertEqual((r["verdict"], r["evidence"], r["scope"]["count"]), ("discrepancy", [], 10))
        self.assertEqual(self.evaluate(document(a, group("1", version(10))))["error"], "invalid")

    def test_key_type_and_unicode(self):
        for left, right in (("01", "1"), ("é", "e\u0301"), ("x", "x ")):
            self.assertEqual(self.evaluate(document(group(left, version(3)),
                                                    group(right, version(7))))["verdict"], "conforms")
        for part in ("01", False, 0):
            d = document(group(part, version(10)))
            d["policy"]["key_types"] = ["uint"]
            d["observation"]["policy_digest"] = digest(d["policy"])
            self.assertEqual("error" in self.evaluate(d), type(part) is not int)

    def test_budget_after_normalization_and_saturation(self):
        g = [group(str(n), basis="unverified") for n in range(32)]
        self.assertEqual(self.evaluate(document(*g[:8], *g[:8], targets=(1, 1)))["verdict"], "unknown")
        self.assertEqual(self.evaluate(document(*g, targets=(1, 1)))["error"], "unsupported")
        self.assertEqual(self.evaluate(document(*g, group("0", version(1)), targets=(1, 1)))["error"],
                         "invalid")
        unknown = [version(i + 1, None, None) for i in range(10)]
        # 198 * 331 = 65538; the smallest representable product over 65536.
        d = document(group("a", *unknown[:6]), group("b", *unknown, version(1)), targets=(1,) * 32)
        self.assertEqual(self.evaluate(d)["error"], "unsupported")

    def test_json_and_shape_errors(self):
        from flightrecord.decision import reconcile_core
        raw = canonical(document(group("x", version(10))))
        for value in (b"-0", b"1.0", b"1e1", b"true", b"null", b"2147483648", b"NaN", b'"1"'):
            self.assertEqual(reconcile_core(raw.replace(b'"units":10', b'"units":' + value))["error"], "invalid")
        for bad in (b"\xef\xbb\xbf" + raw, b"\xff", b"[]", b'{"format":"dr/input-1.2","a":2,"a":3}',
                    raw.replace(b'"source":', b'"source":"a","source":'),
                    raw.replace(b'"x"', b'"\\ud800"'), raw.replace(b'"x"', b'"\\u0085"')):
            self.assertEqual(reconcile_core(bad)["error"], "invalid")
        self.assertEqual(reconcile_core(b'{"format":"dr/input-0.2"}')["error"], "unsupported")

    def test_syntax_precedes_version_and_version_precedes_numeric_bounds(self):
        from flightrecord.decision import reconcile_core
        big = b'9' * 5000
        for number, error in [(b'-0', 'invalid'), (b'1.0', 'invalid'), (big, 'unsupported')]:
            data = b'{"format":"dr/input-0.2","n":' + number + b'}'
            self.assertEqual(reconcile_core(data)["error"], error)
        raw = canonical(document(group("x", version(10))))
        self.assertEqual(reconcile_core(raw.replace(b'"units":10', b'"units":' + big))["error"], "invalid")

    def test_authorization_and_bounds(self):
        self.assertEqual(self.evaluate(document(cap=9))["error"], "invalid")
        self.assertEqual(self.evaluate(document(group("x", version(1, "B"))))["error"], "invalid")
        self.assertEqual(self.evaluate(document(group("x", basis="exhaustive")))["error"], "invalid")
        self.assertEqual(self.evaluate(document(group("x", version(1), bound="A")))["error"], "invalid")
        self.assertEqual(self.evaluate(document(group("x", version(1, None))))["error"], "invalid")
        for field, value in (("registry_complete", 1), ("end", "2026-02-30T00:00:00Z")):
            d = document()
            d["policy"][field] = value
            self.assertEqual(self.evaluate(d)["error"], "invalid")

    def test_tutorial_schema_and_signed_bytes(self):
        from flightrecord.decision import reconcile_core, reconcile_signed
        import jsonschema
        folder = Path(__file__).resolve().parents[1] / "docs" / "decision"
        fixture = folder / "tutorial"
        raw = (fixture / "input.json").read_bytes()
        packet = (fixture / "packet.json").read_bytes()
        trust = (fixture / "trust.json").read_bytes()
        expected = json.loads((fixture / "result.json").read_bytes())
        self.assertEqual(reconcile_core(raw), expected)
        self.assertEqual(reconcile_signed(packet, trust), expected)
        schema = json.loads((folder / "input.schema.json").read_bytes())
        for data in [raw, packet, trust]:
            jsonschema.validate(json.loads(data), schema)
        result = json.loads((folder / "result.schema.json").read_bytes())
        jsonschema.validate(expected, result)
        negative = dict(expected, minimum_excess=0)
        self.assertFalse(jsonschema.Draft202012Validator(result).is_valid(negative))

    def test_signed_rejections_and_priority(self):
        from flightrecord.decision import reconcile_signed
        packet, trust = sign(document(group("one", version(10))))
        p = canonical(packet)
        self.assertEqual(reconcile_signed(p, None)["error"], "untrusted")
        self.assertEqual(reconcile_signed(p, b"null")["error"], "invalid")
        self.assertEqual(reconcile_signed(p, b'{"format":"dr/trust-1.0"}')["error"], "unsupported")
        self.assertEqual(reconcile_signed(b"{}", None)["error"], "invalid")
        for field, value in (("observer_key", trust["issuer_key"]), ("review_at", T0),
                             ("packet_digest", digest(0)), ("issuer_key", "00" * 32)):
            self.assertEqual(reconcile_signed(p, canonical(dict(trust, **{field: value})))["error"], "untrusted")
        for field in ("policy_signature", "observation_signature"):
            altered = dict(packet, **{field: "00" * 64})
            self.assertEqual(reconcile_signed(canonical(altered),
                                              canonical(dict(trust, packet_digest=digest(altered))))["error"],
                             "untrusted")
        tampered = copy.deepcopy(packet)
        tampered["input"]["policy"]["scope"] = "changed"
        self.assertEqual(reconcile_signed(canonical(tampered), canonical(trust))["error"], "untrusted")
        tampered["input"]["format"] = "dr/input-0.2"
        self.assertEqual(reconcile_signed(canonical(tampered), b"{}")["error"], "invalid")


if __name__ == "__main__":
    unittest.main()