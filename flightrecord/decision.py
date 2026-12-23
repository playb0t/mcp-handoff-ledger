"""Opt-in Decision Reconciliation v0.1. Both entry points take original JSON bytes."""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ._worlds import Unsupported, solve
from .codec import MAX_BYTES, bad_number, canonical, digest, unique_object

Doc = dict[str, Any]
MAX_UNITS = 2**31 - 1
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")


class _Untrusted(Exception):
    pass


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("Invalid decision document")


def _fields(obj: Any, names: str) -> None:
    _require(isinstance(obj, dict) and obj.keys() == set(names.split()))


def _array(value: Any, low: int, high: int) -> None:
    _require(isinstance(value, list) and low <= len(value) <= high)


def _matches(value: Any, pattern: str) -> None:
    _require(isinstance(value, str) and re.fullmatch(pattern, value) is not None)


def _identifier(value: Any) -> None:
    _matches(value, r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")


def _hash(value: Any) -> None:
    _matches(value, r"sha256:[0-9a-f]{64}")


def _instant(value: Any) -> None:
    _matches(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z")
    # Once validated, fixed-width UTC seconds compare lexicographically.
    datetime.fromisoformat(value)


def _unsigned(value: Any, low: int = 0, high: int = MAX_UNITS) -> None:
    _require(type(value) is int and low <= value <= high)


def _integer(token: str) -> int:
    _require(not token.startswith("-"))
    # Check root version before field ranges. A longer integer cannot fit any
    # v0.1 field. Cap it above all valid ranges without converting huge tokens.
    return int(token) if len(token) <= 16 else 10**16


def _check_strings(value: Any) -> None:
    if isinstance(value, str):
        _require(not CONTROL.search(value))
    elif isinstance(value, list):
        for item in value:
            _check_strings(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_strings(key)
            _check_strings(item)


def _parse(data: bytes, kind: str) -> Doc:
    _require(isinstance(data, bytes) and len(data) <= MAX_BYTES)
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique_object,
                     parse_int=_integer, parse_float=bad_number, parse_constant=bad_number)
    _check_strings(obj)
    _require(isinstance(obj, dict))
    tag = obj.get("format")
    _matches(tag, rf"dr/{kind}-[0-9]+[.][0-9]+")
    if tag != f"dr/{kind}-0.1":
        raise Unsupported
    return obj


def _policy(p: Doc) -> int | None:
    _fields(p, "type scope unit key_types start end registry_complete external_cap decisions")
    _require(p["type"] == "dr/policy-0.1" and type(p["registry_complete"]) is bool)
    _identifier(p["scope"])
    _identifier(p["unit"])
    _array(p["key_types"], 1, 6)
    _require(all(k in ("text", "uint") for k in p["key_types"]))
    _instant(p["start"])
    _instant(p["end"])
    _require(p["start"] < p["end"])
    _array(p["decisions"], 1, 32)
    ids: set[str] = set()
    for d in p["decisions"]:
        _fields(d, "id low high valid_from valid_until terms_digest")
        _identifier(d["id"])
        _require(d["id"] not in ids)
        ids.add(d["id"])
        _unsigned(d["low"])
        _unsigned(d["high"], d["low"])
        _hash(d["terms_digest"])
        _instant(d["valid_from"])
        _instant(d["valid_until"])
        _require(max(p["start"], d["valid_from"]) < min(p["end"], d["valid_until"]))
    cap = p["external_cap"]
    if cap is not None:
        _unsigned(cap, high=2**53 - 1)
        _require(cap >= sum(d["low"] for d in p["decisions"]))
    if p["registry_complete"]:
        total = sum(d["high"] for d in p["decisions"])
        return total if cap is None else min(total, cap)
    return cap


def _observation(o: Doc, p: Doc) -> None:
    _fields(o, "type policy_digest source checked_at closed records")
    _require(o["type"] == "dr/observation-0.1" and type(o["closed"]) is bool)
    _hash(o["policy_digest"])
    _identifier(o["source"])
    _instant(o["checked_at"])
    _require(o["checked_at"] >= p["end"])
    _array(o["records"], 0, 256)
    ids = {d["id"] for d in p["decisions"]}
    size = len(p["key_types"])
    for group in o["records"]:
        _fields(group, "key basis bound_to versions")
        _array(group["key"], size, size)
        for part, kind in zip(group["key"], p["key_types"]):
            if kind == "text":
                _require(isinstance(part, str) and 1 <= len(part) <= 128)
            else:
                _unsigned(part)
        basis = group["basis"]
        _require(basis in ("unverified", "occurred", "exhaustive"))
        if group["bound_to"] is not None:
            _identifier(group["bound_to"])
            _require(basis == "occurred" and group["bound_to"] in ids)
        _array(group["versions"], int(basis == "exhaustive"), 16)
        for v in group["versions"]:
            _fields(v, "decision units at mismatches")
            _unsigned(v["units"], low=1)
            _instant(v["at"])
            _require(p["start"] <= v["at"] < p["end"])
            if v["decision"] is None:
                _require(v["mismatches"] is None)
            else:
                _identifier(v["decision"])
                _require(v["decision"] in ids)
            if v["mismatches"] is not None:
                _array(v["mismatches"], 0, 32)
                for code in v["mismatches"]:
                    _identifier(code)


def _verify(packet: Doc, trust_data: bytes | None) -> None:
    if trust_data is None:
        raise _Untrusted
    t = _parse(trust_data, "trust")
    _fields(t, "format issuer_key observer_key policy_digest packet_digest review_at")
    _instant(t["review_at"])
    _hash(t["policy_digest"])
    _hash(t["packet_digest"])
    for name in ("issuer_key", "observer_key"):
        _matches(t[name], r"[0-9a-f]{64}")
    doc = packet["input"]
    if (t["issuer_key"] == t["observer_key"] or t["packet_digest"] != digest(packet)
            or t["policy_digest"] != digest(doc["policy"])
            or t["review_at"] < doc["observation"]["checked_at"]):
        raise _Untrusted
    for role, name in (("issuer_key", "policy"), ("observer_key", "observation")):
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(t[role]))
        key.verify(bytes.fromhex(packet[name + "_signature"]), canonical(doc[name]))


def _evaluate(data: bytes, *, signed: bool, trust: bytes | None) -> Doc:
    try:
        packet = _parse(data, "signed" if signed else "input")
        if signed:
            _fields(packet, "format input policy_signature observation_signature")
            for field in ("policy_signature", "observation_signature"):
                _matches(packet[field], r"[0-9a-f]{128}")
        doc = packet["input"] if signed else packet
        _fields(doc, "format policy observation")
        _require(doc["format"] == "dr/input-0.1")
        cap = _policy(doc["policy"])
        _observation(doc["observation"], doc["policy"])
        if signed:
            _verify(packet, trust)
        if doc["observation"]["policy_digest"] != digest(doc["policy"]):
            raise _Untrusted
        return solve(doc, cap)
    except Unsupported:
        error = "unsupported"
    except (_Untrusted, InvalidSignature):
        error = "untrusted"
    except ValueError:
        error = "invalid"
    except (MemoryError, RecursionError):
        error = "resource_error"
    return {"format": "dr/error-0.1", "error": error}


def reconcile_core(data: bytes) -> Doc:
    """Evaluate a trusted dr/input-0.1. No signer is authenticated in this mode."""
    return _evaluate(data, signed=False, trust=None)


def reconcile_signed(packet: bytes, trust: bytes | None) -> Doc:
    """Require independent pins and both role signatures. Never fall back to core."""
    return _evaluate(packet, signed=True, trust=trust)
