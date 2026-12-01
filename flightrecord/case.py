"""Version 1 case semantics. Inputs describe effects and observations, never commands."""
from __future__ import annotations

import base64
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .codec import MAX_BYTES, canonical, digest

Doc = dict[str, Any]
FORMAT = "flight-record/case-1"
SIGNED = "flight-record/observation-1"
OPS = {"confirmed", "pending", "repeated", "ruled_out", "unknown"}
WITNESS = {"actor", "caller", "independent"}
RESOURCES = {"matches", "different", "unknown"}


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def fields(obj: Any, expected: str) -> None:
    require(isinstance(obj, dict) and set(obj) == set(expected.split()), "unexpected or missing fields: " + expected)


def name(value: Any) -> str:
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,127}", value) is not None,
            "invalid identifier")
    return value


def label(value: Any) -> str:
    require(isinstance(value, str) and bool(value.strip()) and len(value) <= 1024 and value.isprintable(),
            "expected nonempty printable text")
    return value


def text_map(obj: Any, maximum: int = 64) -> None:
    require(isinstance(obj, dict) and len(obj) <= maximum, "expected a bounded string map")
    for key, value in obj.items():
        name(key)
        label(value)


def instant(value: Any) -> datetime:
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", value) is not None,
            "expected an RFC 3339 UTC timestamp ending in Z")
    return datetime.fromisoformat(value)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode(value: Any, length: int) -> bytes:
    require(isinstance(value, str) and len(value) == (length * 8 + 5) // 6, "incorrect encoded key or signature")
    raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    require(len(raw) == length and encode(raw) == value, "invalid base64url")
    return raw


def check_plan(plan: Doc) -> dict[str, Doc]:
    fields(plan, "id title steward effects profiles")
    name(plan["id"])
    label(plan["title"])
    label(plan["steward"])
    profiles = plan["profiles"]
    require(isinstance(profiles, dict) and 0 < len(profiles) <= 128, "invalid profile count")
    for key, profile in profiles.items():
        name(key)
        if isinstance(profile, dict) and "witness" in profile:
            fields(profile, "observers outcomes resources fresh_for_ms witness")
            require(isinstance(profile["witness"], str) and profile["witness"] in WITNESS, "invalid witness class")
        else:
            fields(profile, "observers outcomes resources fresh_for_ms")
        observers = profile["observers"]
        require(isinstance(observers, dict) and 0 < len(observers) <= 64, "profile needs observer keys")
        for observer, public in observers.items():
            name(observer)
            decode(public, 32)
        mappings = profile["outcomes"]
        text_map(mappings)
        require(bool(mappings) and set(mappings.values()) <= OPS, "invalid outcome mapping")
        resource = profile["resources"]
        age = profile["fresh_for_ms"]
        if resource is None:
            require(age is None, "inapplicable resource must have null freshness")
        else:
            text_map(resource)
            require(bool(resource) and set(resource.values()) <= RESOURCES, "invalid resource mapping")
            require(type(age) is int and 0 <= age <= 31_536_000_000, "invalid resource freshness window")
    effects = plan["effects"]
    require(isinstance(effects, list) and 0 < len(effects) <= 1024, "plan needs 1..1024 required effects")
    indexed: dict[str, Doc] = {}
    for effect in effects:
        fields(effect, "id title profile subject")
        eid = name(effect["id"])
        label(effect["title"])
        require(eid not in indexed and name(effect["profile"]) in profiles, "duplicate effect or unknown profile")
        text_map(effect["subject"])
        require(bool(effect["subject"]), "effect needs a scoped subject")
        indexed[eid] = effect
    return indexed


def empty(plan: Doc) -> Doc:
    check_plan(plan)
    return {"format": FORMAT, "plan": plan, "receipts": []}


def validate_body(body: Doc, plan: Doc, anchor: str, effects: dict[str, Doc]) -> str:
    fields(body, "type plan effect subject observer at outcome_at resource_at outcome resource facts")
    require(body["type"] == SIGNED and body["plan"] == anchor, "receipt belongs to another plan or format")
    eid = name(body["effect"])
    effect = effects.get(eid)
    require(effect is not None and body["subject"] == effect["subject"], "receipt subject or effect mismatch")
    profile = plan["profiles"][effect["profile"]]
    observer = name(body["observer"])
    require(observer in profile["observers"], "observer outside profile")
    available = instant(body["at"])
    require(instant(body["outcome_at"]) <= available, "outcome observation follows receipt")
    require(name(body["outcome"]) in profile["outcomes"], "unknown native outcome")
    resources = profile["resources"]
    if resources is None:
        require(body["resource"] is None and body["resource_at"] is None, "resource is inapplicable to this profile")
    else:
        require(name(body["resource"]) in resources, "unknown native resource state")
        require(instant(body["resource_at"]) <= available, "resource observation follows receipt")
    text_map(body["facts"])
    return profile["observers"][observer]


def validate(bundle: Doc, anchor: str, snapshot: str | None = None) -> None:
    fields(bundle, "format plan receipts")
    require(len(canonical(bundle)) < MAX_BYTES, "canonical snapshot exceeds size limit")
    require(bundle["format"] == FORMAT, "unsupported case format")
    effects = check_plan(bundle["plan"])
    require(digest(bundle["plan"]) == anchor, "plan differs from trusted anchor")
    receipts = bundle["receipts"]
    require(isinstance(receipts, list) and len(receipts) <= 10000, "invalid receipt count")
    seen: set[str] = set()
    for receipt in receipts:
        fields(receipt, "body signature")
        body = receipt["body"]
        public = validate_body(body, bundle["plan"], anchor, effects)
        try:
            Ed25519PublicKey.from_public_bytes(decode(public, 32)).verify(decode(receipt["signature"], 64), canonical(body))
        except InvalidSignature as exc:
            raise ValueError("invalid observer signature") from exc
        identity = digest(body)
        require(identity not in seen, "duplicate observation")
        seen.add(identity)
    if snapshot is not None:
        require(digest(bundle) == snapshot, "snapshot differs from retained digest")


def attest(bundle: Doc, anchor: str, effect: str, observer: str, at: str, observation: Doc,
           key: Ed25519PrivateKey) -> Doc:
    validate(bundle, anchor)
    fields(observation, "subject outcome resource facts outcome_at resource_at")
    body = {**observation, "type": SIGNED, "plan": anchor, "effect": effect, "observer": observer, "at": at}
    effects = {e["id"]: e for e in bundle["plan"]["effects"]}
    expected = validate_body(body, bundle["plan"], anchor, effects)
    require(encode(key.public_key().public_bytes_raw()) == expected, "signing key differs from authorized observer")
    receipt = {"body": body, "signature": encode(key.sign(canonical(body)))}
    result = {**bundle, "receipts": [*bundle["receipts"], receipt]}
    validate(result, anchor)
    return result


def merge(bundles: list[Doc], anchor: str) -> Doc:
    require(bool(bundles), "merge requires at least one case")
    receipts: dict[str, Doc] = {}
    for bundle in bundles:
        validate(bundle, anchor)
        for receipt in bundle["receipts"]:
            receipts[digest(receipt["body"])] = receipt
    result = {**bundles[0], "receipts": [receipts[h] for h in sorted(receipts)]}
    validate(result, anchor)
    return result


def assess(bundle: Doc, anchor: str, at: str, snapshot: str | None = None) -> Doc:
    validate(bundle, anchor, snapshot)
    cutoff = instant(at)
    plan = bundle["plan"]
    observations: dict[str, list[Doc]] = defaultdict(list)
    for receipt in bundle["receipts"]:
        body = receipt["body"]
        if instant(body["at"]) <= cutoff:
            observations[body["effect"]].append(body)
    rows = []
    for effect in plan["effects"]:
        profile = plan["profiles"][effect["profile"]]
        bodies = observations[effect["id"]]
        latest_time = max((instant(b["outcome_at"]) for b in bodies), default=None)
        latest = [b for b in bodies if instant(b["outcome_at"]) == latest_time]
        mapped = {profile["outcomes"][b["outcome"]] for b in bodies}
        terminal = mapped & {"confirmed", "ruled_out"}
        repeated = "repeated" in mapped
        latest_ops = {profile["outcomes"][b["outcome"]] for b in latest}
        if len(terminal) == 2 or (repeated and "ruled_out" in mapped):
            outcome = "conflict"
        elif repeated:
            outcome = "repeated"
        elif terminal:
            outcome = next(iter(terminal))
        elif latest_ops == {"pending"}:
            outcome = "pending"
        else:
            outcome = "unknown"
        resource = "unknown"
        resource_reason = "no_observation"
        current_sources: list[Doc] = []
        resource_time = max((instant(b["resource_at"]) for b in bodies if b["resource_at"] is not None), default=None)
        if profile["resources"] is None:
            resource = "not_applicable"
            resource_reason = "profile_has_no_resource"
        elif resource_time:
            current_sources = [b for b in bodies if instant(b["resource_at"]) == resource_time]
            if cutoff - resource_time > timedelta(milliseconds=profile["fresh_for_ms"]):
                resource_reason = "expired_observation"
            else:
                current = {profile["resources"][b["resource"]] for b in current_sources}
                resource = next(iter(current)) if len(current) == 1 else "conflict"
                resource_reason = "inconsistent_observations" if resource == "conflict" else "profile_mapping"
        if outcome == "repeated":
            supporting = [b for b in bodies if profile["outcomes"][b["outcome"]] == "repeated"]
        else:
            supporting = [b for b in bodies if profile["outcomes"][b["outcome"]] in terminal] if terminal else latest
        rows.append({"id": effect["id"], "title": effect["title"], "outcome": outcome, "resource": resource,
                     "outcome_as_of": max((instant(b["outcome_at"]) for b in supporting), default=None),
                     "resource_as_of": resource_time,
                     "resource_reason": resource_reason,
                     "witness": profile.get("witness", "undeclared"),
                     "resource_evidence": sorted(digest(b) for b in current_sources),
                     "outcome_evidence": sorted(digest(b) for b in supporting),
                     "evidence": sorted(digest(b) for b in bodies)})
        for field in ("outcome_as_of", "resource_as_of"):
            timestamp = rows[-1][field]
            if timestamp is not None:
                rows[-1][field] = timestamp.isoformat().replace("+00:00", "Z")
    if any(r["outcome"] in {"conflict", "repeated", "ruled_out"} or r["resource"] == "conflict" for r in rows):
        status = "needs_review"
    elif all(r["outcome"] == "confirmed" for r in rows):
        status = "effects_confirmed"
    else:
        status = "open"
    return {"case": plan["id"], "title": plan["title"], "steward": plan["steward"], "as_of": at,
            "status": status, "effects": rows, "snapshot": digest(bundle),
            "snapshot_pinned": snapshot is not None}
