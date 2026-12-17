"""Import one signed observation from an operator-selected MCP stdio provider."""
from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Callable

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import case
from .codec import digest


def said(content: list) -> str:
    """The provider's own words about its error, on one line and of bounded length."""
    words = " ".join(" ".join(getattr(item, "text", "") for item in content).split())
    words = "".join(ch for ch in words if ch.isprintable())
    return f": {words[:500]}" if words else ""


async def ask(command: list[str], arguments: Callable[[], case.Doc]) -> case.Doc:
    """Start the provider and call its one tool. `arguments` is evaluated just before the call."""
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise ImportError("install the MCP extra: python -m pip install '.[mcp]'") from exc
    params = StdioServerParameters(command=command[0], args=command[1:])
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=30)) as client:
            await client.initialize()
            methods = await client.list_tools()
            case.require(any(t.name == "observe_effect" for t in methods.tools), "provider has no observe_effect tool")
            response = await client.call_tool("observe_effect", arguments())
            case.require(not response.isError, "provider returned an error" + said(response.content))
            case.require(isinstance(response.structuredContent, dict), "provider returned no structured receipt")
            return response.structuredContent


def accept(bundle: case.Doc, anchor: str, effect_id: str, receipt: case.Doc) -> case.Doc:
    branch = {"format": bundle["format"], "plan": bundle["plan"], "receipts": [receipt]}
    case.validate(branch, anchor)
    case.require(receipt["body"]["effect"] == effect_id, "provider returned a different effect")
    return branch


def checked(bundle: case.Doc, anchor: str, effect_id: str, command: list[str]) -> dict[str, case.Doc]:
    case.validate(bundle, anchor)
    effects = {e["id"]: e for e in bundle["plan"]["effects"]}
    case.require(effect_id in effects, "effect outside plan")
    case.require(bool(command), "supply the trusted provider executable and arguments after --")
    return effects


def reasons(exc: BaseException) -> str:
    """One line for a failure, with the members of a nested exception group spelled out."""
    if isinstance(exc, BaseExceptionGroup):
        return "; ".join(reasons(inner) for inner in exc.exceptions)
    return str(exc) or type(exc).__name__


async def collect(bundle: case.Doc, anchor: str, effect_id: str, command: list[str]) -> case.Doc:
    """Ask the provider once, without a collector: the receipt is merged into the case, as in earlier versions."""
    checked(bundle, anchor, effect_id, command)
    asked: list = []
    receipt = await ask(command, lambda: asked.append(case.instant(case.now())) or {})
    branch = accept(bundle, anchor, effect_id, receipt)
    case.require(case.instant(receipt["body"]["at"]) >= asked[0] - case.SKEW,
                 "provider returned a receipt stamped before this request")
    return case.merge([bundle, branch], anchor)


async def request(bundle: case.Doc, anchor: str, effect_id: str, command: list[str], collector: str,
                  key: Ed25519PrivateKey, observer: str | None = None) -> tuple[case.Doc, str | None]:
    """Ask as a collector named in the plan. Returns the new case and, if the request went unanswered, why.

    The request carries a fresh challenge and the receipt this case holds for the observer. A signed request
    note is written whether or not an acceptable receipt comes back.
    """
    effects = checked(bundle, anchor, effect_id, command)
    case.require(collector in bundle["plan"].get("collectors", {}), "collector is not named in the plan")
    case.require(case.encode(key.public_key().public_bytes_raw()) == bundle["plan"]["collectors"][collector],
                 "collector key differs from the plan")
    observers = sorted(bundle["plan"]["profiles"][effects[effect_id]["profile"]]["observers"])
    if observer is None:
        case.require(len(observers) == 1, "name the observer: the profile lists several")
        observer = observers[0]
    case.require(observer in observers, "observer outside the effect's profile")
    asked = {"effect": effect_id, "observer": observer, "challenge": secrets.token_urlsafe(24),
             "head": case.head_of(bundle, effect_id, observer), "asked_at": case.now()}

    def arguments() -> case.Doc:
        asked["asked_at"] = case.now()  # the provider is up; the request is made now
        return {"challenge": asked["challenge"], "head": asked["head"]}

    try:
        receipt = await ask(command, arguments)
        branch = accept(bundle, anchor, effect_id, receipt)
        body = receipt["body"]
        case.require(body["type"] == case.CHAINED and body["challenge"] == asked["challenge"]
                     and body["observer"] == observer, "provider did not answer this request")
    except (ValueError, TypeError, OSError, BaseExceptionGroup) as exc:
        return case.note_request(bundle, anchor, collector, key, asked, None, None), reasons(exc)
    merged = case.merge([bundle, branch], anchor)
    # A clock that steps back between the request and the answer must not date the acceptance before the request.
    accepted_at = max(case.now(), asked["asked_at"], key=case.instant)
    return case.note_request(merged, anchor, collector, key, asked, digest(body), accepted_at), None
