"""Receive a case through MCP, verify the supplied pins locally and save a new portable copy."""
from __future__ import annotations

import argparse
import asyncio
from datetime import timedelta
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flightrecord import case
from flightrecord.codec import digest, write_json


async def receive(server: str, server_args: list[str], anchor: str, snapshot: str, at: str) -> case.Doc:
    """The executable and its args are selected by the operator. File paths in tool results are never opened."""
    params = StdioServerParameters(command=server, args=server_args)
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=30)) as client:
            await client.initialize()
            listing = await client.list_tools()
            names = {tool.name for tool in listing.tools}
            if not {"case_manifest", "get_receipt", "review_case"}.issubset(names):
                raise ValueError("server does not provide the case reader tools")

            async def call(tool: str, args: case.Doc) -> case.Doc:
                result = await client.call_tool(tool, args)
                if result.isError or not isinstance(result.structuredContent, dict):
                    raise ValueError(f"{tool} did not return a structured result")
                return result.structuredContent

            manifest = await call("case_manifest", {})
            case.fields(manifest, "format plan receipt_order snapshot" + (" requests" if "requests" in manifest else ""))
            order = manifest["receipt_order"]
            case.require(isinstance(order, list) and len(order) <= 10000, "invalid manifest size")
            case.require(manifest["snapshot"] == snapshot and digest(manifest["plan"]) == anchor,
                         "MCP manifest differs from independent pins")
            receipts = []
            for receipt_id in order:
                item = await call("get_receipt", {"receipt_id": receipt_id})
                case.require(digest(item["body"]) == receipt_id, "wrong receipt for requested digest")
                receipts.append(item)
            bundle = {"format": manifest["format"], "plan": manifest["plan"], "receipts": receipts}
            if "requests" in manifest:
                bundle["requests"] = manifest["requests"]
            local = case.assess(bundle, anchor, at, snapshot)
            remote = await call("review_case", {"as_of": at})
            for field in ("case", "effects", "status", "snapshot", "as_of", "tape", "receipt_form"):
                case.require(remote[field] == local[field], "MCP and offline replay disagree")
            return bundle


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--anchor", required=True)
    p.add_argument("--snapshot", required=True)
    p.add_argument("--at")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("server", nargs=argparse.REMAINDER, help="-- PROGRAM ARG ...")
    args = p.parse_args()
    command = args.server[1:] if args.server[:1] == ["--"] else args.server
    if not command:
        p.error("provide a trusted local server executable after --")
    at = args.at or case.now()
    bundle = asyncio.run(receive(command[0], command[1:], args.anchor, args.snapshot, at))
    write_json(args.out, bundle)
    print(json.dumps(case.assess(bundle, args.anchor, at, args.snapshot), ensure_ascii=True))


if __name__ == "__main__":
    main()
