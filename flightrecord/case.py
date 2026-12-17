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
CHAINED = "flight-record/observation-2"
REQUEST = "flight-record/request-1"
OPS = {"confirmed", "pending", "repeated", "ruled_out", "unknown"}
WITNESS = {"actor", "caller", "independent"}
RESOURCES = {"matches", "different", "unknown"}
HISTORY_ABSENCE = "history-absence-v1"
REQUIRES = {"occurrence", "state", HISTORY_ABSENCE}
RULES = "flight-record/rules-2"  # a plan that carries this is read with witness sight and the numbered tape
SKEW = timedelta(seconds=5)  # allowance for two clocks on two machines
SIGHT = ("confirmed", "repeated", "ruled_out")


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
        require(isinstance(value, str) and bool(value.strip()) and len(value) <= 1024 and value.isprintable(),
                f"expected nonempty printable text for '{key}': values in a subject, in facts and in a mapping "
                "are text")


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


def is_digest(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value) is not None


def check_plan(plan: Doc) -> dict[str, Doc]:
    require(isinstance(plan, dict), "plan must be an object")
    fields(plan, " ".join(["id title steward effects profiles", *(k for k in ("collectors", "rules") if k in plan)]))
    ruled = "rules" in plan
    require(not ruled or plan["rules"] == RULES, "unknown rules edition")
    if "collectors" in plan:
        require(ruled, "collectors need a plan that carries the current rules")
        collectors = plan["collectors"]
        require(isinstance(collectors, dict) and 0 < len(collectors) <= 16, "invalid collector count")
        for collector, public in collectors.items():
            name(collector)
            decode(public, 32)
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
            require(not ruled, f"profile {key} declares no witness class")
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
        if isinstance(effect, dict) and "requires" in effect:
            fields(effect, "id title profile subject requires")
            require(isinstance(effect["requires"], str) and effect["requires"] in REQUIRES, "invalid effect requirement")
            require(ruled, "a state requirement needs a plan that carries the current rules")
        else:
            fields(effect, "id title profile subject")
        eid = name(effect["id"])
        label(effect["title"])
        require(eid not in indexed and name(effect["profile"]) in profiles, "duplicate effect or unknown profile")
        require(effect.get("requires") != "state" or profiles[effect["profile"]]["resources"] is not None,
                "a state requirement needs a profile with a resource dimension")
        text_map(effect["subject"])
        require(bool(effect["subject"]), "effect needs a scoped subject")
        if effect.get("requires") == HISTORY_ABSENCE:
            subject = effect["subject"]
            fields(subject, "request_binding start end")
            require(is_digest(subject["request_binding"]) and instant(subject["start"]) < instant(subject["end"]),
                    "invalid history-absence subject")
            require(profiles[effect["profile"]].get("witness") in {"actor", "independent"},
                    "history absence needs a witness capable of observing history")
        indexed[eid] = effect
    return indexed


def blind(plan: Doc) -> list[Doc]:
    """What the declared witnesses of each effect are unable to report, read from the plan alone.

    An observer can only emit the outcome classes its profile maps a native code to. A class outside that
    image cannot appear in any receipt for the effect, whatever happens. For a state requirement the same
    holds for the resource readings.
    """
    check_plan(plan)
    rows = []
    for effect in plan["effects"]:
        profile = plan["profiles"][effect["profile"]]
        witness = profile.get("witness", "undeclared")
        if effect.get("requires") == "state":
            image = set(profile["resources"].values())
            unseen = [f"resource:{state}" for state in ("matches", "different") if state not in image]
        else:
            image = set(profile["outcomes"].values())
            unseen = [state for state in SIGHT if state not in image]
        rows.append({"id": effect["id"], "title": effect["title"], "witness": witness,
                     "requires": effect.get("requires", "occurrence"), "cannot_report": unseen,
                     "reply_only": witness == "caller"})
    return rows


def declared(plan: Doc) -> Doc:
    """A plan written today carries the current rules, and with them a witness class on every profile."""
    check_plan(plan)
    require("rules" in plan, 'a new plan carries "rules": "' + RULES + '" and a witness class on every profile')
    return plan


def receipt_form(bundle: Doc) -> str:
    """How this case was written: legacy (a plan without the current rules), or empty, unnumbered, numbered, mixed."""
    if "rules" not in bundle["plan"]:
        return "legacy"
    kinds = {receipt["body"]["type"] for receipt in bundle["receipts"]}
    if not kinds:
        return "empty"
    if kinds == {CHAINED}:
        return "numbered"
    return "mixed" if CHAINED in kinds else "unnumbered"


def is_challenge(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,128}", value) is not None


def observer_key(plan: Doc, effect_id: str, observer: str) -> str:
    """An observer is its key. Two profiles may use one name for two keys; the tape follows the key."""
    effect = next(e for e in plan["effects"] if e["id"] == effect_id)
    return plan["profiles"][effect["profile"]]["observers"][observer]


def empty(plan: Doc) -> Doc:
    check_plan(plan)
    return {"format": FORMAT, "plan": plan, "receipts": []}


def check_history_coverage(coverage: Doc, available: datetime, *, history_absence: bool = False) -> None:
    fields(coverage, "from_at through_at checked_at status reason" + (" intervals truncated" if history_absence else ""))
    start = instant(coverage["from_at"])
    end = instant(coverage["through_at"])
    checked = instant(coverage["checked_at"])
    require(start <= end <= checked <= available, "invalid history coverage time")
    status = coverage["status"]
    require(isinstance(status, str) and status in {"complete", "incomplete"}, "invalid history coverage status")
    label(coverage["reason"])
    if history_absence:
        intervals = coverage["intervals"]
        require(isinstance(intervals, list) and len(intervals) <= 128 and type(coverage["truncated"]) is bool,
                "invalid history proof")
        for interval in intervals:
            fields(interval, "start end")
            require(start <= instant(interval["start"]) < instant(interval["end"]) <= end,
                    "history proof interval outside its window")


def proves_history_absence(coverage: Doc | None, subject: Doc) -> bool:
    if coverage is None or coverage["status"] != "complete" or coverage["truncated"]:
        return False
    start, end = instant(subject["start"]), instant(subject["end"])
    if instant(coverage["from_at"]) != start or instant(coverage["through_at"]) != end:
        return False
    cursor = start
    for left, right in sorted((instant(item["start"]), instant(item["end"])) for item in coverage["intervals"]):
        if left > cursor:
            break
        cursor = max(cursor, right)
    return cursor == end


def unsettled_observers(bodies: list[Doc], profile: Doc) -> list[str]:
    """Observers of a history-absence effect whose own latest check does not rule the event out.

    The word `complete` in a coverage settles nothing here. Only an outcome of `ruled_out` does, and a receipt with
    that outcome is valid only with a coverage that proves it (`validate_body`).
    """
    checks: dict[str, list[Doc]] = defaultdict(list)
    for body in bodies:
        if "history_coverage" in body:
            checks[body["observer"]].append(body)
    open_for = []
    for observer, own in sorted(checks.items()):
        last = max(instant(body["history_coverage"]["checked_at"]) for body in own)
        if not all(profile["outcomes"][body["outcome"]] == "ruled_out"
                   for body in own if instant(body["history_coverage"]["checked_at"]) == last):
            open_for.append(observer)
    return open_for


def validate_body(body: Doc, plan: Doc, anchor: str, effects: dict[str, Doc]) -> str:
    optional = " history_coverage" if isinstance(body, dict) and "history_coverage" in body else ""
    if isinstance(body, dict) and body.get("type") == CHAINED:
        fields(body, "type plan effect subject observer at outcome_at resource_at outcome resource facts seq prev challenge run" + optional)
        name(body["run"])
        require(type(body["seq"]) is int and 1 <= body["seq"] <= 10_000_000, "invalid sequence number")
        require(body["prev"] is None or is_digest(body["prev"]), "invalid previous-receipt digest")
        require(body["challenge"] is None or is_challenge(body["challenge"]), "invalid challenge")
        require("rules" in plan, "a numbered receipt needs a plan that carries the current rules")
    else:
        fields(body, "type plan effect subject observer at outcome_at resource_at outcome resource facts" + optional)
    require(body["type"] in {SIGNED, CHAINED} and body["plan"] == anchor, "receipt belongs to another plan or format")
    eid = name(body["effect"])
    effect = effects.get(eid)
    require(effect is not None and body["subject"] == effect["subject"], "receipt subject or effect mismatch")
    profile = plan["profiles"][effect["profile"]]
    observer = name(body["observer"])
    require(observer in profile["observers"], "observer outside profile")
    available = instant(body["at"])
    require(instant(body["outcome_at"]) <= available, "outcome observation follows receipt")
    if optional:
        require("rules" in plan and profile.get("witness") in {"actor", "independent"},
                "history coverage needs a current plan and an actor or independent witness")
        check_history_coverage(body["history_coverage"], available,
                               history_absence=effect.get("requires") == HISTORY_ABSENCE)
    require(name(body["outcome"]) in profile["outcomes"], "unknown native outcome")
    if effect.get("requires") == HISTORY_ABSENCE:
        outcome = profile["outcomes"][body["outcome"]]
        if outcome == "ruled_out":
            require(proves_history_absence(body.get("history_coverage"), effect["subject"]),
                    "history absence needs complete coverage of the bound window")
        elif outcome not in {"confirmed", "repeated"}:
            require(optional, "history coverage required for a non-positive observation")
    resources = profile["resources"]
    if resources is None:
        require(body["resource"] is None and body["resource_at"] is None, "resource is inapplicable to this profile")
    else:
        require(name(body["resource"]) in resources, "unknown native resource state")
        require(instant(body["resource_at"]) <= available, "resource observation follows receipt")
    text_map(body["facts"])
    return profile["observers"][observer]


def validate(bundle: Doc, anchor: str, snapshot: str | None = None) -> None:
    if isinstance(bundle, dict) and "requests" in bundle:
        fields(bundle, "format plan receipts requests")
    else:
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
    entries = bundle.get("requests", [])
    require(isinstance(entries, list) and len(entries) <= 10000, "invalid request-note count")
    require("rules" in bundle["plan"] or "requests" not in bundle, "request notes need a plan that carries the current rules")
    collectors = bundle["plan"].get("collectors", {})
    held: set[str] = set()
    for entry in entries:
        fields(entry, "body signature")
        note = entry["body"]
        fields(note, "type plan effect observer collector challenge head asked_at receipt accepted_at seq prev")
        require(type(note["seq"]) is int and 1 <= note["seq"] <= 10_000_000, "invalid request-note number")
        require(note["prev"] is None or is_digest(note["prev"]), "invalid previous-note digest")
        require(note["type"] == REQUEST and note["plan"] == anchor, "request note belongs to another plan or format")
        effect = effects.get(name(note["effect"]))
        require(effect is not None and name(note["observer"]) in bundle["plan"]["profiles"][effect["profile"]]["observers"],
                "request note names an unknown effect or observer")
        require(name(note["collector"]) in collectors, "request note from a collector outside the plan")
        require(is_challenge(note["challenge"]), "invalid challenge")
        require(note["head"] is None or is_digest(note["head"]), "invalid head digest")
        asked = instant(note["asked_at"])
        require((note["receipt"] is None) == (note["accepted_at"] is None), "acceptance needs a receipt and a time")
        require(note["receipt"] is None or (is_digest(note["receipt"]) and instant(note["accepted_at"]) >= asked),
                "invalid acceptance")
        try:
            Ed25519PublicKey.from_public_bytes(decode(collectors[note["collector"]], 32)).verify(
                decode(entry["signature"], 64), canonical(note))
        except InvalidSignature as exc:
            raise ValueError("invalid collector signature") from exc
        identity = digest(note)
        require(identity not in held, "duplicate request note")
        held.add(identity)
    if snapshot is not None:
        require(digest(bundle) == snapshot, "snapshot differs from retained digest")


def attest(bundle: Doc, anchor: str, effect: str, observer: str, at: str, observation: Doc,
           key: Ed25519PrivateKey, chain: Doc | None = None) -> Doc:
    """Add one signed observation. With `chain` (seq, prev, challenge) the receipt is a numbered link."""
    validate(bundle, anchor)
    optional = " history_coverage" if isinstance(observation, dict) and "history_coverage" in observation else ""
    fields(observation, "subject outcome resource facts outcome_at resource_at" + optional)
    body = {**observation, "type": SIGNED, "plan": anchor, "effect": effect, "observer": observer, "at": at}
    if chain is not None:
        fields(chain, "seq prev challenge run")
        body = {**body, **chain, "type": CHAINED}
    effects = {e["id"]: e for e in bundle["plan"]["effects"]}
    expected = validate_body(body, bundle["plan"], anchor, effects)
    require(encode(key.public_key().public_bytes_raw()) == expected, "signing key differs from authorized observer")
    receipt = {"body": body, "signature": encode(key.sign(canonical(body)))}
    result = {**bundle, "receipts": [*bundle["receipts"], receipt]}
    validate(result, anchor)
    return result


def note_request(bundle: Doc, anchor: str, collector: str, key: Ed25519PrivateKey, request: Doc,
                 receipt: str | None, accepted_at: str | None) -> Doc:
    """The collector's signed note of one request: what it asked, the head it held, and what came back.

    All the notes of one collector form one numbered, linked line, whichever observer they are about.
    """
    validate(bundle, anchor)
    fields(request, "effect observer challenge head asked_at")
    line = [e["body"] for e in bundle.get("requests", []) if e["body"]["collector"] == collector]
    last = max(line, key=lambda n: n["seq"], default=None)
    note = {**request, "type": REQUEST, "plan": anchor, "collector": collector, "receipt": receipt,
            "accepted_at": accepted_at, "seq": 1 if last is None else last["seq"] + 1,
            "prev": None if last is None else digest(last)}
    entry = {"body": note, "signature": encode(key.sign(canonical(note)))}
    result = {**bundle, "requests": [*bundle.get("requests", []), entry]}
    validate(result, anchor)
    return result


def head_of(bundle: Doc, effect_id: str, observer: str) -> str | None:
    """The digest of the last receipt this case accepted from the observer of that effect."""
    plan = bundle["plan"]
    target = observer_key(plan, effect_id, observer)
    accepted = [e["body"] for e in bundle.get("requests", [])
                if e["body"]["receipt"] is not None
                and observer_key(plan, e["body"]["effect"], e["body"]["observer"]) == target]
    if not accepted:
        return None
    return max(accepted, key=lambda n: (instant(n["accepted_at"]), n["seq"], n["receipt"]))["receipt"]


def tape(bundle: Doc, at: str | None = None) -> list[Doc]:
    """Marks on the numbered tapes of a case. Call on a validated bundle. Every mark sends the case to review.

    The numbered receipts of one observer key form its tape. Inside a run the numbers are consecutive from 1
    and each receipt names the digest of the one before it. A new run is a restart of the observer: its first
    receipt names the last receipt the collector held. The request notes of one collector are numbered and
    linked the same way, and say what was asked and what came back.
    """
    plan = bundle["plan"]
    marks: list[Doc] = []
    if "rules" not in plan:
        return marks

    def mark(who: str, kind: str, detail: str) -> None:
        marks.append({"observer": who, "kind": kind, "detail": detail})

    collected = "collectors" in plan
    tapes: dict[str, list[Doc]] = defaultdict(list)
    names: dict[str, str] = {}
    bodies: dict[str, Doc] = {}
    for receipt in bundle["receipts"]:
        body = receipt["body"]
        bodies[digest(body)] = body
        if body["type"] == CHAINED:
            key = observer_key(plan, body["effect"], body["observer"])
            tapes[key].append(body)
            names[key] = body["observer"]
        elif collected:
            mark(body["observer"], "unchained", "a receipt without a number in a plan that names a collector")
    for key, chain in sorted(tapes.items()):
        observer = names[key]
        own = {digest(b) for b in chain}
        followers: dict[str, int] = defaultdict(int)
        runs: dict[str, list[Doc]] = defaultdict(list)
        for body in chain:
            runs[body["run"]].append(body)
            if body["prev"] is not None:
                followers[body["prev"]] += 1
        if any(count > 1 for count in followers.values()):
            mark(observer, "fork", "two receipts follow the same receipt")
        starts = [min(members, key=lambda b: b["seq"]) for members in runs.values()]
        if sum(1 for first in starts if first["prev"] is None or first["seq"] > 1) > 1:
            mark(observer, "restart", "more than one run of this observer starts without naming an earlier receipt")
        for run, members in sorted(runs.items()):
            members.sort(key=lambda b: b["seq"])
            numbers = [b["seq"] for b in members]
            if len(set(numbers)) != len(numbers):
                mark(observer, "fork", "two receipts carry the same number")
            expected = 1
            for body in members:
                if body["seq"] > expected:
                    mark(observer, "gap", f"numbers {expected} to {body['seq'] - 1} are not in the file")
                elif body["seq"] == expected and expected > 1:
                    previous = [digest(b) for b in members if b["seq"] == expected - 1]
                    if body["prev"] not in previous:
                        mark(observer, "broken_link", f"receipt {body['seq']} does not name receipt {expected - 1}")
                if body["seq"] == 1 and body["prev"] is not None:
                    if body["prev"] in own:
                        mark(observer, "restart", "the observer started a new run after a receipt in the file")
                    else:
                        mark(observer, "broken_link", "the receipt before a new run is not in the file")
                expected = max(expected, body["seq"] + 1)

    def follows(body: Doc, head: str) -> bool:
        seen: set[str] = set()
        while body is not None and body["prev"] is not None and body["prev"] not in seen:
            if body["prev"] == head:
                return True
            seen.add(body["prev"])
            body = bodies.get(body["prev"])
        return False

    lines: dict[str, list[Doc]] = defaultdict(list)
    for entry in bundle.get("requests", []):
        lines[entry["body"]["collector"]].append(entry["body"])
    for collector, notes in sorted(lines.items()):
        notes.sort(key=lambda n: n["seq"])
        numbers = [n["seq"] for n in notes]
        if len(set(numbers)) != len(numbers):
            mark(collector, "note_fork", "two request notes carry the same number")
        expected = 1
        for note in notes:
            if note["seq"] > expected:
                mark(collector, "note_gap", f"request notes {expected} to {note['seq'] - 1} are not in the file")
            elif note["seq"] == expected and expected > 1:
                previous = [digest(n) for n in notes if n["seq"] == expected - 1]
                if note["prev"] not in previous:
                    mark(collector, "note_link", f"request note {note['seq']} does not name note {expected - 1}")
            if note["seq"] == 1 and note["prev"] is not None:
                mark(collector, "note_link", "request note 1 points at an earlier note")
            expected = max(expected, note["seq"] + 1)
    latest = None if at is None else instant(at) + SKEW
    answered: set[str] = set()
    for entry in bundle.get("requests", []):
        note = entry["body"]
        observer = note["observer"]
        dated = [instant(note["asked_at"])] + ([] if note["accepted_at"] is None else [instant(note["accepted_at"])])
        if latest is not None and max(dated) > latest:
            mark(observer, "time", "a request note is dated after the review time")
        if note["receipt"] is None:
            mark(observer, "unanswered", f"asked at {note['asked_at']}, no receipt was accepted")
            continue
        body = bodies.get(note["receipt"])
        if body is None:
            mark(observer, "missing", "a receipt the collector accepted is not in the file")
            continue
        if note["receipt"] in answered:
            mark(observer, "challenge", "one receipt is recorded as the answer to two requests")
        answered.add(note["receipt"])
        if body["type"] != CHAINED or body["challenge"] != note["challenge"] or body["effect"] != note["effect"] \
                or observer_key(plan, body["effect"], body["observer"]) != observer_key(plan, note["effect"], observer):
            mark(observer, "challenge", "the accepted receipt does not answer this request")
            continue
        if note["head"] is not None and not follows(body, note["head"]):
            mark(observer, "head", f"receipt {body['seq']} does not follow the receipt the collector held")
        earliest = instant(note["asked_at"]) - SKEW
        if not earliest <= instant(body["at"]) <= instant(note["accepted_at"]) + SKEW:
            mark(observer, "time", f"receipt {body['seq']} is stamped outside the request and its acceptance")
        elif instant(body["outcome_at"]) < earliest or (body["resource_at"] is not None
                                                        and instant(body["resource_at"]) < earliest):
            mark(observer, "time", f"receipt {body['seq']} carries a reading older than its request")
    if collected:
        for key, chain in sorted(tapes.items()):
            for body in chain:
                if digest(body) not in answered:
                    mark(names[key], "unrequested", f"receipt {body['seq']} has no request note")
    return marks


def merge(bundles: list[Doc], anchor: str) -> Doc:
    require(bool(bundles), "merge requires at least one case")
    receipts: dict[str, Doc] = {}
    notes: dict[str, Doc] = {}
    for bundle in bundles:
        validate(bundle, anchor)
        for receipt in bundle["receipts"]:
            receipts[digest(receipt["body"])] = receipt
        for entry in bundle.get("requests", []):
            notes[digest(entry["body"])] = entry
    result = {**bundles[0], "receipts": [receipts[h] for h in sorted(receipts)]}
    if notes:
        result["requests"] = [notes[h] for h in sorted(notes)]
    validate(result, anchor)
    return result


def active_history_gaps(bodies: list[Doc]) -> list[Doc]:
    by_window: dict[tuple[str, datetime, datetime], list[Doc]] = defaultdict(list)
    for body in bodies:
        coverage = body.get("history_coverage")
        if coverage is not None:
            scope = (body["observer"], instant(coverage["from_at"]), instant(coverage["through_at"]))
            by_window[scope].append(body)
    gaps = []
    for _, reports in sorted(by_window.items()):
        latest = max(instant(b["history_coverage"]["checked_at"]) for b in reports)
        for body in sorted(reports, key=digest):
            coverage = body["history_coverage"]
            if instant(coverage["checked_at"]) == latest and coverage["status"] == "incomplete":
                gaps.append({**coverage, "effect": body["effect"], "observer": body["observer"],
                             "evidence": digest(body)})
    return gaps


def assess(bundle: Doc, anchor: str, at: str, snapshot: str | None = None) -> Doc:
    validate(bundle, anchor, snapshot)
    cutoff = instant(at)
    plan = bundle["plan"]
    observations: dict[str, list[Doc]] = defaultdict(list)
    later = []
    for receipt in bundle["receipts"]:
        body = receipt["body"]
        if instant(body["at"]) <= cutoff:
            observations[body["effect"]].append(body)
        else:
            later.append({"effect": body["effect"], "observer": body["observer"], "at": body["at"],
                          "evidence": digest(body)})
    rows = []
    history_gaps = []
    for effect in plan["effects"]:
        profile = plan["profiles"][effect["profile"]]
        bodies = observations[effect["id"]]
        history_gaps.extend(active_history_gaps(bodies))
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
        requires_state = effect.get("requires") == "state"
        if requires_state:
            # The requirement is a state at review time: the fresh resource reading decides it.
            outcome = {"matches": "confirmed", "different": "ruled_out", "conflict": "conflict"}.get(resource, "unknown")
        witness = profile.get("witness", "undeclared")
        if outcome == "confirmed" and witness == "caller" and "rules" in plan:
            # A reply is all this observer reads. It acknowledges; it does not show the record.
            outcome = "acknowledged"
        requires_history = effect.get("requires") == HISTORY_ABSENCE
        latest_history: list[Doc] = []
        can_rule_out = False
        if requires_history:
            records = [body for body in bodies if "history_coverage" in body]
            last = max((instant(body["history_coverage"]["checked_at"]) for body in records), default=None)
            latest_history = [body for body in records if instant(body["history_coverage"]["checked_at"]) == last]
            can_rule_out = bool(latest_history) and all(
                proves_history_absence(body["history_coverage"], effect["subject"]) for body in latest_history
            )
        absence_withdrawn = requires_history and outcome == "ruled_out" and not can_rule_out
        if absence_withdrawn:
            outcome = "unknown"

        if requires_state:
            supporting = current_sources
            outcome_time = resource_time
        elif absence_withdrawn:
            supporting = latest_history
        elif outcome == "repeated":
            supporting = [b for b in bodies if profile["outcomes"][b["outcome"]] == "repeated"]
        elif outcome == "conflict":
            supporting = [b for b in bodies if profile["outcomes"][b["outcome"]] in {"confirmed", "repeated", "ruled_out"}]
        else:
            supporting = [b for b in bodies if profile["outcomes"][b["outcome"]] in terminal] if terminal else latest
        if not requires_state:
            outcome_time = max((instant(b["outcome_at"]) for b in supporting), default=None)
        rows.append({"id": effect["id"], "title": effect["title"], "outcome": outcome, "resource": resource,
                     "outcome_as_of": outcome_time,
                     "resource_as_of": resource_time,
                     "resource_reason": resource_reason,
                     "witness": witness,
                     "resource_evidence": sorted(digest(b) for b in current_sources),
                     "outcome_evidence": sorted(digest(b) for b in supporting),
                     "evidence": sorted(digest(b) for b in bodies)})
        if requires_history:
            rows[-1]["history_absence_subject"] = dict(effect["subject"])
            rows[-1]["coverage_admits_absence"] = can_rule_out
            rows[-1]["unsettled_observers"] = unsettled_observers(bodies, profile)
            # A caller can reconcile these signed claims with an independently retained response.
            hashes = (
                body["facts"].get("response_sha256", "") for body in latest_history
                if outcome == "ruled_out" and profile["outcomes"][body["outcome"]] == "ruled_out"
            )
            rows[-1]["history_absence_response_digests"] = sorted({
                value for value in hashes if re.fullmatch(r"[0-9a-f]{64}", value)
            })
        for field in ("outcome_as_of", "resource_as_of"):
            timestamp = rows[-1][field]
            if timestamp is not None:
                rows[-1][field] = timestamp.isoformat().replace("+00:00", "Z")
    marks = tape(bundle, at)
    if any(r["outcome"] in {"conflict", "repeated", "ruled_out"} or r["resource"] == "conflict" for r in rows) or marks:
        status = "needs_review"
    elif history_gaps:
        status = "open"
    elif all(r["outcome"] == "confirmed" for r in rows):
        status = "effects_confirmed"
    elif all(r["outcome"] in {"confirmed", "acknowledged"} for r in rows):
        status = "acknowledged_only"
    else:
        status = "open"
    report = {"case": plan["id"], "title": plan["title"], "steward": plan["steward"], "as_of": at,
              "status": status, "effects": rows, "blind": blind(plan), "tape": marks, "receipt_form": receipt_form(bundle), "snapshot": digest(bundle),
              "snapshot_pinned": snapshot is not None}
    if history_gaps:
        report["history_gaps"] = history_gaps
    if later:
        report["later_receipts"] = sorted(later, key=lambda row: (instant(row["at"]), row["evidence"]))
    return report


def not_ruled_out(report: Doc, effect_id: str) -> list[str]:
    """Why a report does not rule the event of one effect out. An empty list means that it does.

    The status cannot say this: an event that happened reads `effects_confirmed`, a proven absence `needs_review`.
    """
    row = next((row for row in report["effects"] if row["id"] == effect_id), None)
    require(row is not None, "effect outside plan")
    require("coverage_admits_absence" in row, f"only an effect with {HISTORY_ABSENCE} can be ruled out over a window")
    reasons = []
    if row["outcome"] != "ruled_out":
        reasons.append(f"the outcome is {row['outcome']}")
    elif row["unsettled_observers"]:
        reasons.append("the latest check does not rule it out for " + ", ".join(row["unsettled_observers"]))
    if any(gap["effect"] == effect_id for gap in report.get("history_gaps", [])):
        reasons.append("an observer left a history gap")
    if report["tape"]:
        reasons.append("the receipts carry a mark")
    if any(receipt["effect"] == effect_id for receipt in report.get("later_receipts", [])):
        reasons.append("a receipt is dated after this review")
    return reasons
