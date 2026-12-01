"""MCP stdio adapter for one operator-bound, read-only native evidence source."""
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import case
from .codec import read
from .release import channel_profile, observe_channel, observe_registry, registry_profile


def serve(bundle_path: Path, anchor: str, effect_id: str, kind: str, source: Path,
          key_path: Path, include_history: bool) -> None:
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError as exc:
        raise ImportError("install the MCP extra: python -m pip install '.[mcp]'") from exc
    original = read(bundle_path)
    case.validate(original, anchor)
    seed = case.empty(original["plan"])
    effects = case.check_plan(seed["plan"])
    case.require(effect_id in effects, "effect is outside plan")
    effect = effects[effect_id]
    private = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    case.require(isinstance(private, Ed25519PrivateKey), "expected an Ed25519 observer")
    public = case.encode(private.public_key().public_bytes_raw())
    if kind == "sqlite":
        case.require(not include_history, "Git history flag applies to Git only")
        expected, observer = registry_profile(public), "registry-reader"
    else:
        expected, observer = channel_profile(public), "channel-reader"
    case.require(seed["plan"]["profiles"][effect["profile"]] == expected, "native observer profile or key differs")
    api = FastMCP("MCP Handoff Ledger evidence source")

    @api.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def observe_effect() -> case.Doc:
        """Read the configured native subject now and return a signed, plan-bound observation."""
        if kind == "sqlite":
            native = observe_registry(source, effect["subject"])
        else:
            native = observe_channel(source, effect["subject"], history=include_history)
        return case.attest(seed, anchor, effect_id, observer, case.now(), native, private)["receipts"][0]

    api.run(transport="stdio")
