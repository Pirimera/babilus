"""Development-only MCP access to the bundled Hub catalog over local stdio."""

import argparse
import asyncio
import json
import logging
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.server import Server
from mcp.server.stdio import stdio_server

from tools.dev.pack_hub import catalog
from tools.lib.capability_packs import ROOT
from tools.lib.mcp_access import Denied, authorize

CATALOG = "babilus_list_packages"
MAX_PAGES = 8
MAX_TOOLS = 256
DISCOVERY_SECONDS = 10


@dataclass(frozen=True)
class Access:
    """Only the local operator supplies these process-scoped permissions."""

    incoming: bool = False
    outgoing: Path | None = None


async def _tools() -> list[types.Tool]:
    try:
        await authorize("incoming")
    except Denied:
        return []
    return [
        types.Tool(
            name=CATALOG,
            description="List the bundled package versions granted to this application.",
            inputSchema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            annotations=types.ToolAnnotations(
                readOnlyHint=True,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=False,
            ),
        )
    ]


async def _call(
    name: str, arguments: dict[str, Any]
) -> dict[str, Any] | types.CallToolResult:
    # Never interpret source paths, tool definitions, grants or tenant IDs from a peer.
    if name == CATALOG and not arguments:
        try:
            visible = await authorize("incoming")
            if not visible:
                return {"packages": []}
            packages = [
                entry.metadata()
                for name, entry in catalog(ROOT).items()
                if visible.get(f"capability.{name}") == entry.pack.digest
            ]
            if await authorize("incoming") != visible:
                raise Denied
            return {"packages": packages}
        except Denied:
            message = "MCP access denied"
        except (ValueError, OSError):
            message = "Bundled catalog unavailable"
    else:
        message = "Only the bundled catalog without arguments is available"
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)], isError=True
    )


async def serve(access: Access) -> None:
    if access.incoming is not True:
        raise PermissionError("incoming MCP disabled")
    await authorize("incoming")
    server: Server[Any, Any] = Server("babilus-hub", version="0.1.0")
    server.list_tools()(_tools)  # type: ignore[no-untyped-call]
    # Validate the empty input here so the SDK never echoes invalid argument values.
    server.call_tool(validate_input=False)(_call)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


async def _names(session: ClientSession) -> list[str]:
    hello = await session.initialize()
    if hello.capabilities.tools is None:
        return []
    names: set[str] = set()
    seen: set[str] = set()
    cursor = None
    for _ in range(MAX_PAGES):
        await authorize("outgoing")
        page = await session.list_tools(cursor=cursor)
        for tool in page.tools:
            if (
                not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", tool.name)
                or tool.name in names
                or len(names) >= MAX_TOOLS
            ):
                raise ValueError("invalid tool list")
            names.add(tool.name)
        cursor = page.nextCursor
        if cursor is None:
            return sorted(names)
        if not cursor or len(cursor) > 1024 or cursor in seen:
            raise ValueError("invalid discovery cursor")
        seen.add(cursor)
    raise ValueError("too many tool pages")


async def discover(access: Access) -> list[str]:
    peer = access.outgoing
    if peer is None:
        raise PermissionError("outgoing MCP disabled")
    if (
        os.name != "posix"
        or not peer.is_absolute()
        or peer.is_symlink()
        or not peer.is_file()
        or not os.access(peer, os.X_OK)
    ):
        raise ValueError("expected a trusted local executable")
    await authorize("outgoing")
    # No shell, peer-provided parameters, environment copy or persistent working directory.
    with (
        tempfile.TemporaryDirectory() as cwd,
        await asyncio.to_thread(open, os.devnull, "w") as quiet,
    ):
        server = StdioServerParameters(command=str(peer), args=[], cwd=cwd)
        async with (
            asyncio.timeout(DISCOVERY_SECONDS),
            stdio_client(server, errlog=quiet) as streams,
            ClientSession(*streams) as session,
        ):
            names = await _names(session)
            await authorize("outgoing")
            return names


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("serve", "discover"))
    parser.add_argument(
        "--allow-incoming", action="store_true", help="expose only bundled metadata"
    )
    parser.add_argument(
        "--allow-outgoing",
        type=Path,
        metavar="EXECUTABLE",
        help="start this trusted local stdio server for discovery only",
    )
    args = parser.parse_args()
    access = Access(incoming=args.allow_incoming, outgoing=args.allow_outgoing)
    if args.mode == "serve" and not access.incoming:
        parser.error("incoming MCP disabled")
    if args.mode == "discover" and access.outgoing is None:
        parser.error("outgoing MCP disabled")
    try:
        if args.mode == "serve":
            asyncio.run(serve(access))
        else:
            print(json.dumps({"tools": asyncio.run(discover(access))}))
    except (ExceptionGroup, OSError, ValueError, RuntimeError):
        print("MCP session failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # The adapter never forwards peer-controlled logs, errors or message bodies.
    logging.disable(logging.CRITICAL)
    raise SystemExit(main())
