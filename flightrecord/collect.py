"""Import one signed observation from an operator-selected MCP stdio provider."""
from datetime import timedelta

from . import case


async def collect(bundle: case.Doc, anchor: str, effect_id: str, command: list[str]) -> case.Doc:
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise ImportError("install the MCP extra: python -m pip install '.[mcp]'") from exc
    case.validate(bundle, anchor)
    case.require(effect_id in {e["id"] for e in bundle["plan"]["effects"]}, "effect outside plan")
    case.require(bool(command), "supply the trusted provider executable and arguments after --")
    params = StdioServerParameters(command=command[0], args=command[1:])
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=30)) as client:
            await client.initialize()
            methods = await client.list_tools()
            case.require(any(t.name == "observe_effect" for t in methods.tools), "provider has no observe_effect tool")
            asked = case.instant(case.now())
            response = await client.call_tool("observe_effect", {})
            case.require(not response.isError and isinstance(response.structuredContent, dict),
                         "provider returned an error or no structured receipt")
            receipt = response.structuredContent
    branch = {**bundle, "receipts": [receipt]}
    case.validate(branch, anchor)
    case.require(receipt["body"]["effect"] == effect_id, "provider returned a different effect")
    case.require(case.instant(receipt["body"]["at"]) >= asked - timedelta(seconds=5),
                 "provider returned a receipt stamped before this request")
    return case.merge([bundle, branch], anchor)
