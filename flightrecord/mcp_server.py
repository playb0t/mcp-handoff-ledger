"""Expose one owner-selected snapshot. All tools are offline and read-only."""
from pathlib import Path

from .case import Doc, assess, now, validate
from .codec import digest, read


def serve(path: Path, anchor: str, snapshot: str | None) -> None:
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError as exc:
        raise ImportError("install the MCP extra: python -m pip install '.[mcp]'") from exc

    bundle = read(path)
    validate(bundle, anchor, snapshot)
    receipts = {digest(item["body"]): item for item in bundle["receipts"]}
    api = FastMCP("MCP Handoff Ledger")
    hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @api.tool(annotations=hints)
    def case_manifest() -> Doc:
        """Return the public plan, the ordered observation IDs and any request notes: all that rebuilds the pinned file."""
        manifest = {"format": bundle["format"], "plan": bundle["plan"], "receipt_order": list(receipts),
                    "snapshot": digest(bundle)}
        if "requests" in bundle:
            manifest["requests"] = bundle["requests"]
        return manifest

    @api.tool(annotations=hints)
    def review_case(as_of: str | None = None) -> Doc:
        """Review the configured snapshot at a UTC cutoff; returns one verdict per required effect."""
        return assess(bundle, anchor, as_of or now(), snapshot)

    @api.tool(annotations=hints)
    def get_receipt(receipt_id: str) -> Doc:
        """Read a signed observer receipt referenced by a case verdict."""
        if receipt_id not in receipts:
            raise ValueError("receipt is outside this snapshot")
        return receipts[receipt_id]

    api.run(transport="stdio")
