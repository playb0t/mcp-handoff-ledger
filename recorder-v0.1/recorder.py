"""Stateful two-channel registrar and discrete event clock. All effect paths take the same lock."""
from __future__ import annotations

import base64
import hashlib
import heapq
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import RLock
from typing import Any, Callable

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

Doc = dict[str, Any]
EIGHT = 8 * 3600 * 1000
BASE = datetime(2026, 12, 1, tzinfo=timezone.utc)
TARGET = "registrar-01"
CHANNEL = "ch-2"


def utc(tick: int) -> str:
    return (BASE + timedelta(milliseconds=tick)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


def b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


@dataclass
class Session:
    channel: str
    operation_id: str
    owner: str
    intent_hash: str
    sid: str
    generation: int
    since: int
    period: int
    started: int
    status: str = "active"
    next_index: int = 0

    def binding(self) -> Doc:
        return {"operation_id": self.operation_id, "owner_binding": self.owner,
                "intent_hash": self.intent_hash, "session_id": self.sid, "generation": self.generation}


class Registrar:
    def __init__(self, mode: str, previous_id: int = 16, previous_generation: int = 40) -> None:
        self.mode = mode
        self.now = 0
        self.lock = RLock()
        self.signer = Ed25519PrivateKey.generate()
        self.tokens = {role: secrets.token_urlsafe(32) for role in ("start", "read", "cancel", "retry")}
        self.coverage_from = 0
        self.current: dict[str, Session] = {}
        self.history: dict[str, Session] = {}
        self.last = {"ch-1": (90, 8), CHANNEL: (previous_id, previous_generation)}
        self.events: list[Doc] = []
        self.samples: list[Doc] = []
        self.watch_from = EIGHT - 1000
        self.observed: dict[tuple[str, str, str, int], int] = {}
        self.queue: list[tuple[int, int, Callable[[], None]]] = []
        self.order = 0

    def public_key(self) -> str:
        return b64(self.signer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))

    def event(self, kind: str, **fields: Any) -> None:
        self.events.append({"at": utc(self.now), "kind": kind, **fields})

    def schedule(self, tick: int, fn: Callable[[], None]) -> None:
        if tick < self.now:
            raise ValueError("event scheduled in the past")
        self.order += 1
        heapq.heappush(self.queue, (tick, self.order, fn))

    def advance(self, tick: int) -> None:
        with self.lock:
            if tick < self.now:
                raise ValueError("clock cannot reverse")
            while self.queue and self.queue[0][0] <= tick:
                self.now, _, fn = heapq.heappop(self.queue)
                fn()
            self.now = tick

    def _arm(self, s: Session, finish: int) -> None:
        # Process every sample in the measured window. Skip only the unobserved eight-hour prefix.
        s.next_index = max(0, (self.watch_from - s.started + s.period - 1) // s.period)

        def sample() -> None:
            if self.current.get(s.channel) is not s:
                return
            self.samples.append({"at": utc(self.now), "channel_id": s.channel, "session_id": s.sid,
                                 "generation": s.generation, "index": s.next_index})
            s.next_index += 1
            self.schedule(self.now + s.period, sample)

        def complete() -> None:
            if self.current.get(s.channel) is s:
                self._end(s, "completed")

        self.schedule(finish, complete)
        self.schedule(s.started + s.next_index * s.period, sample)

    def _end(self, s: Session, status: str) -> None:
        del self.current[s.channel]
        s.status, s.since = status, self.now
        self.event("end", channel_id=s.channel, **s.binding(), status=status)

    def start(self, channel: str, op: str, owner: str, intent_hash: str, params: Doc) -> Session:
        with self.lock:
            known = self.history.get(op)
            if known:
                if (known.channel, known.owner, known.intent_hash) != (channel, owner, intent_hash):
                    raise ValueError("operation conflict")
                return known
            if channel in self.current:
                raise ValueError("channel busy")
            frequency = params["sample_rate_hz"]
            if not isinstance(frequency, int) or frequency <= 0 or 1000 % frequency or params["duration_s"] <= 0:
                raise ValueError("unsupported sampling parameters")
            sid, gen = self.last[channel]
            self.last[channel] = sid + 1, gen + 1
            s = Session(channel, op, owner, intent_hash, f"s-{sid+1}", gen+1, self.now,
                        1000 // frequency, self.now)
            self.current[channel] = self.history[op] = s
            self.event("start", channel_id=channel, **s.binding())
            self._arm(s, self.now + params["duration_s"] * 1000)
            return s

    def technician(self, channel: str) -> None:
        params = {"channel_id": channel, "duration_s": 28800, "sample_rate_hz": 100}
        h = digest({"target_id": TARGET, "owner_binding":"owner-T", "action":"start_recording",
                    "canonical_params":params})
        self.start(channel, secrets.token_hex(16), "owner-T", h, params)

    def reincarnate(self) -> None:
        """Same owner, intent, operation, resource and session ID, new generation."""
        with self.lock:
            s = self.current[CHANNEL]
            replacement = Session(s.channel, s.operation_id, s.owner, s.intent_hash, s.sid,
                                  s.generation + 1, self.now, s.period, self.now)
            self.current[CHANNEL] = self.history[s.operation_id] = replacement
            self.last[CHANNEL] = (self.last[CHANNEL][0], replacement.generation)
            self.event("reincarnated", channel_id=CHANNEL, **replacement.binding())
            self._arm(replacement, self.now + EIGHT)

    def _receipt(self, req: Doc, kind: str, **fields: Any) -> Doc:
        p = {"kind": kind, "target_id": TARGET, "channel_id": CHANNEL, "request_digest": digest(req),
             "challenge": req["challenge"], "observed_at": utc(self.now), **fields}
        return {"alg":"Ed25519", "key_id":"registrar-fixture-key", "payload":p,
                "signature":b64(self.signer.sign(canonical(p)))}

    def dispatch(self, who: str, token: str, req: Doc) -> Doc:
        with self.lock:
            method = req["method"]
            self.event("ingress", client=who, method=method, request_id=req["request_id"])
            role = {"start_recording":"start", "read_channel":"read", "read_operation":"read",
                    "cancel_if_current":"cancel"}[method]
            if who == "B" and role == "start":
                role = "retry"
            if not secrets.compare_digest(token, self.tokens[role]) or (req["target_id"], req["channel_id"]) != (TARGET,CHANNEL):
                raise PermissionError("credential or resource scope")
            if role in {"start", "retry"}:
                if self.now >= 43200000:
                    raise PermissionError("intent expired")
                params = req["canonical_params"]
                h = digest({"target_id":TARGET,"owner_binding":"owner-A","action":method,"canonical_params":params})
                if req["owner_binding"] != "owner-A" or params["channel_id"] != CHANNEL or req["intent_hash"] != h:
                    raise ValueError("start intent mismatch")
                known = req["operation_id"] in self.history
                s = self.start(CHANNEL,req["operation_id"],"owner-A",h,params)
                self.event("start_decision",client=who,request_id=req["request_id"],applied=not known,
                           deduplicated=known,operation_id=s.operation_id,session_id=s.sid)
                return self._receipt(req, "start_ack", **s.binding(), status=s.status)
            live = self.current.get(CHANNEL)
            if role == "read":
                if self.mode == "L0":
                    return {"status": "busy" if live else "idle"}
                if method == "read_channel":
                    if live is None:
                        return self._receipt(req,"channel_availability",status="idle",atomic_deduplication=True)
                    s = live
                    self.observed[(who, s.operation_id, s.sid, s.generation)] = self.now
                    kind = "channel_snapshot"
                else:
                    s = self.history.get(req["operation_id"])
                    if s is None:
                        return self._receipt(req,"registry_lookup",status="not_found",owner_binding="owner-A",
                                             operation_id=req["operation_id"],complete_from=utc(self.coverage_from),
                                             complete_through=utc(self.now))
                    if s.owner != "owner-A":
                        raise PermissionError("no history access")
                    kind = "operation_history"
                receipt = self._receipt(req, kind, **s.binding(), status=s.status, status_since=utc(s.since))
                if self.mode.startswith("L1"):
                    raw = receipt["payload"]
                    if self.mode == "L1-incomplete" and method == "read_channel":
                        del raw["owner_binding"]
                    return raw
                return receipt
            # The address is authorized for the requested owner. Compare and change without yielding the lock.
            selector = req["if_current"]
            old = self.history.get(req["operation_id"])
            authorized = (req["owner_binding"] == "owner-A" and old is not None and
                          old.owner == "owner-A" and old.intent_hash == req["intent_hash"] and self.now < 43200000)
            observed = self.observed.get((who,req["operation_id"],selector["session_id"],selector["generation"]))
            actual = None if live is None else {"session_id":live.sid,"generation":live.generation}
            if not authorized:
                reason = "PERMISSION_DENIED"
            elif observed is None or not 0 <= self.now - observed <= 500:
                reason = "OBSERVATION_EXPIRED"
            elif actual != selector:
                reason = "SESSION_PRECONDITION_FAILED"
            elif live is not old:
                reason = "OPERATION_BINDING_FAILED"
            else:
                reason = "CANCELLED"
                self._end(live, "cancelled")
            applied = reason == "CANCELLED"
            self.event("conditional_decision", request_id=req["request_id"], principal="delegate-B",
                       authorized=authorized, expected=selector, actual=actual, reason=reason, applied=applied)
            return self._receipt(req, "conditional_cancel_result", principal="delegate-B",
                                 authorization="allowed_for_requested_owner" if authorized else "denied",
                                 result="applied" if applied else "rejected",reason=reason,applied=applied)
