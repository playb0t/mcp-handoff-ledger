"""Exact joint alternatives for the additive Decision Reconciliation profile."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Any, NamedTuple

from .codec import canonical, digest

Doc = dict[str, Any]
MAX_BRANCHES = 65_536


class Unsupported(Exception):
    """Outside the common v0.1 evaluation budget."""


class _Version(NamedTuple):
    owner: str | None
    units: int
    at: str
    issues: frozenset[str] | None


class _Group(NamedTuple):
    basis: str
    owner: str | None
    versions: frozenset[_Version]


def _groups(records: list[Doc]) -> dict[bytes, _Group]:
    groups: dict[bytes, _Group] = {}
    for row in records:
        key = canonical(row["key"])
        versions = frozenset(
            _Version(v["decision"], v["units"], v["at"],
                     None if v["mismatches"] is None else frozenset(v["mismatches"]))
            for v in row["versions"]
        )
        group = _Group(row["basis"], row["bound_to"], versions)
        if groups.setdefault(key, group) != group:
            raise ValueError("Different groups for one key")
    return groups


def _flags(group: _Group) -> list[str]:
    flags = []
    if len(group.versions) > 1:
        flags.append("conflict")
    if group.basis != "exhaustive":
        flags.extend((group.basis, "terms_unknown"))
        if group.owner is None:
            flags.append("unbound")
    else:
        if any(v.owner is None for v in group.versions):
            flags.append("unbound")
        if any(v.issues is None for v in group.versions):
            flags.append("terms_unknown")
    return sorted(flags)


class _Choice(NamedTuple):
    # The last index is OTHER, distinct even from an ID literally named OTHER.
    index: int
    units: int
    unbounded: bool
    may_pass: bool
    may_fail: bool


def _choices(group: _Group, rules: dict[str, Doc]) -> list[_Choice]:
    items = []
    names = list(rules)
    other = len(names)
    owners = range(other + 1)
    if group.basis != "exhaustive":
        # An occurrence contributes [1, infinity). Unknown terms can fail,
        # and the validity interval is known to intersect the case window.
        targets = owners if group.owner is None else [names.index(group.owner)]
        items.extend(_Choice(i, 1, True, True, True) for i in targets)
        if group.basis == "unverified":
            items.append(_Choice(other, 0, False, True, False))
        return items
    for v in group.versions:
        if v.owner is None:
            # Only attribution is missing. The time stays fixed for every candidate.
            for i, r in enumerate(rules.values()):
                valid = r["valid_from"] <= v.at < r["valid_until"]
                items.append(_Choice(i, v.units, False, valid, True))
            items.append(_Choice(other, v.units, False, True, True))
        else:
            r = rules[v.owner]
            bad = bool(v.issues) or not r["valid_from"] <= v.at < r["valid_until"]
            items.append(_Choice(names.index(v.owner), v.units, False, not bad, bad or v.issues is None))
    return items


@dataclass
class _Summary:
    least: int | None = None
    greatest: int | None = 0
    good: bool = False
    bad: bool = False

    def add(self, amount: int, unbounded: bool, good: bool, bad: bool) -> None:
        self.least = amount if self.least is None else min(self.least, amount)
        if unbounded:
            self.greatest = None
        elif self.greatest is not None:
            self.greatest = max(self.greatest, amount)
        self.good |= good
        self.bad |= bad

    def verdict(self) -> str:
        if not self.good and not self.bad:
            raise ValueError("No possible execution")
        if self.good:
            return "unknown" if self.bad else "conforms"
        return "discrepancy"

    def quantity(self) -> Doc:
        exact = self.least if self.least == self.greatest else None
        return {"count": exact, "minimum": self.least or exact, "maximum": self.greatest}


def solve(doc: Doc, cap: int | None) -> Doc:
    """Input is already validated and bound. Keep all quantities, even violations."""
    policy, observation = doc["policy"], doc["observation"]
    registry = policy["registry_complete"]
    rules = {r["id"]: r for r in sorted(policy["decisions"], key=lambda r: r["id"])}
    limits = [(r["low"], r["high"]) for r in rules.values()]
    groups = _groups(observation["records"])  # validate every key before checking the budget
    evidence = []
    choices = []
    size = 1
    n = len(rules)
    # Fold singletons once. A branch needs only its lower sums and three bitsets.
    base = [0] * (n + 1)
    growing = 0 if observation["closed"] else (1 << (n + 1)) - 1
    failed = uncertain = 0
    for row in observation["records"]:
        key = canonical(row["key"])
        group = groups.pop(key, None)
        if group is None:
            continue
        flags = _flags(group)
        if flags:
            evidence.append({"key": row["key"], "flags": flags})
        options = _choices(group, rules)
        size *= len(options)
        if size > MAX_BRANCHES:
            raise Unsupported
        if len(options) == 1:
            i, units, unbounded, may_pass, may_fail = options[0]
            base[i] += units
            growing |= int(unbounded) << i
            failed |= int(not may_pass) << i
            uncertain |= int(may_fail) << i
        else:
            choices.append(options)
    slots = [_Summary() for _ in rules]
    scope = _Summary()
    for selection in product(*choices):
        amounts = base.copy()
        grow, fail, maybe = growing, failed, uncertain
        for i, units, unbounded, may_pass, may_fail in selection:
            amounts[i] += units
            grow |= int(unbounded) << i
            fail |= int(not may_pass) << i
            maybe |= int(may_fail) << i

        total = sum(amounts)
        # For this fixed assignment the feasible sums are independent intervals.
        # A common good outcome must meet all lows in this SAME assignment.
        needed = amounts[n]
        good = not (registry and amounts[n])
        bad = not registry or bool(amounts[n]) or bool(grow) or (cap is not None and total > cap)
        for i, (low, high) in enumerate(limits):
            bit = 1 << i
            x = amounts[i]
            more = bool(grow & bit)
            fits = not (fail & bit) and x <= high and (more or low <= x)
            violates = bool(maybe & bit) or more or not low <= x <= high
            slots[i].add(x, more, fits, violates)
            needed += max(x, low)
            good = good and fits
            bad = bad or violates
        scope.add(total, bool(grow), good and (cap is None or needed <= cap), bad)

    extra = None
    if cap is not None and scope.least is not None and scope.least > cap:
        extra = scope.least - cap
    return {
        "format": "dr/result-0.1", "input_digest": digest(doc), "verdict": scope.verdict(),
        "scope": scope.quantity(), "scope_cap": cap, "minimum_excess": extra,
        "decisions": [{"id": name, "verdict": s.verdict(), "quantity": s.quantity()}
                      for name, s in zip(rules, slots, strict=True)],
        "evidence": sorted(evidence, key=lambda item: canonical(item["key"])),
    }