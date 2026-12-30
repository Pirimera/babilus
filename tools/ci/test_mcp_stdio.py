"""Exercise the two MCP directions using only local pipes and synthetic peers."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from mcp import ClientSession, types

from tools.dev import mcp_stdio as adapter
from tools.lib.capability_packs import ROOT
from tools.lib.mcp_access import Denied, authorize

SCRIPT = ROOT / "tools/dev/mcp_stdio.py"


ENV = {
    "BABILUS_MCP_GATEWAY": "http://127.0.0.1:3080",
    "BABILUS_MCP_TENANT_ID": "workspace",
    "BABILUS_MCP_ACCESS_ID": "28bd45ce-61a2-41b0-b957-c6cffb06f207",
    "BABILUS_MCP_APP_KEY": "babilus_app_" + "synthetic",
}
BODY = {
    "tenant_id": "workspace",
    "access_id": ENV["BABILUS_MCP_ACCESS_ID"],
    "direction": "incoming",
}
ALLOW = {**BODY, "allowed": True, "packages": []}


class Authorization(unittest.IsolatedAsyncioTestCase):
    async def test_missing_configuration_and_untrusted_origins_fail_locally(
        self,
    ) -> None:
        invalid = [
            "http://gateway.invalid",
            "https://user:pass@invalid.example",
            "https://example.invalid/redirect",
            "https://example.invalid/?token=x",
            "file:///tmp/test",
            "http://127.0.0.1.example.invalid",
        ]
        configurations = [{k: v for k, v in ENV.items() if k != name} for name in ENV]
        configurations.extend(ENV | {"BABILUS_MCP_GATEWAY": url} for url in invalid)
        configurations.append(ENV | {"BABILUS_MCP_APP_KEY": "tenant-key"})
        with patch.object(httpx, "AsyncClient") as client:
            for settings in configurations:
                with (
                    patch.dict(os.environ, settings, clear=True),
                    self.assertRaises(Denied),
                ):
                    await authorize("incoming")
            client.assert_not_called()

    async def test_no_redirect_cache_or_mismatched_reply(self) -> None:
        requests = []
        responses = [
            (200, json.dumps(ALLOW)),
            (403, "private-marker"),
            (307, ""),
            (200, json.dumps(ALLOW | {"direction": "outgoing"})),
            (200, json.dumps(ALLOW | {"tenant_id": "foreign"})),
            (200, json.dumps(ALLOW | {"access_id": "other"})),
            (200, json.dumps(ALLOW | {"allowed": 1})),
            (
                200,
                json.dumps(
                    ALLOW | {"packages": [{"permission": "*", "sha256": "a" * 64}]}
                ),
            ),
            (200, json.dumps(ALLOW).replace("{", '{"allowed":false,', 1)),
            (200, "x" * 65537),
            (503, "private-marker"),
        ]

        def handle(request: httpx.Request) -> httpx.Response:
            requests.append(str(request.url))
            self.assertEqual(request.method, "POST")
            self.assertEqual(json.loads(request.content), BODY)
            self.assertEqual(
                request.headers["authorization"], "Bearer " + ENV["BABILUS_MCP_APP_KEY"]
            )
            if not responses:
                raise httpx.ConnectError("private-marker")
            status, data = responses.pop(0)
            return httpx.Response(
                status,
                stream=httpx.ByteStream(data.encode()),
                headers={
                    "content-type": "application/json",
                    "location": "https://invalid.example",
                },
            )

        original = httpx.AsyncClient

        def client(*, trust_env: bool, follow_redirects: bool) -> httpx.AsyncClient:
            self.assertFalse(trust_env or follow_redirects)
            return original(
                transport=httpx.MockTransport(handle),
                trust_env=False,
                follow_redirects=False,
            )

        total = len(responses) + 1
        with (
            patch.dict(os.environ, ENV),
            patch.object(httpx, "AsyncClient", side_effect=client),
        ):
            self.assertEqual(await authorize("incoming"), {})
            for _ in range(total - 1):
                with self.assertRaises(Denied) as rejected:
                    await authorize("incoming")
                self.assertNotIn("private-marker", str(rejected.exception))
        self.assertEqual(
            requests, [ENV["BABILUS_MCP_GATEWAY"] + "/v1/mcp/authorize"] * total
        )

    async def test_live_denial_stops_before_stdio_or_data_access(self) -> None:
        with (
            patch.object(adapter, "authorize", side_effect=Denied),
            patch.object(adapter, "stdio_server") as server,
            patch.object(adapter, "catalog") as read,
        ):
            with self.assertRaises(Denied):
                await adapter.serve(adapter.Access(incoming=True))
            self.assertEqual(await adapter._tools(), [])
            response = await adapter._call(adapter.CATALOG, {})
            assert isinstance(response, types.CallToolResult)
            self.assertTrue(response.isError)
            read.assert_not_called()
            server.assert_not_called()

    async def test_changed_decision_discards_results_and_wrong_digest_is_hidden(
        self,
    ) -> None:
        name = "capability.publishing.brief@0.1.0"
        different = {name: "0" * 64}
        with patch.object(adapter, "authorize", return_value=different):
            self.assertEqual(await adapter._call(adapter.CATALOG, {}), {"packages": []})
        with patch.object(adapter, "authorize", side_effect=[different, {}]):
            response = await adapter._call(adapter.CATALOG, {})
            assert isinstance(response, types.CallToolResult)
            self.assertTrue(response.isError)
            self.assertIsNone(response.structuredContent)

    async def test_outgoing_rechecks_each_page(self) -> None:
        peer = AsyncMock(spec=ClientSession)
        peer.initialize.return_value.capabilities.tools = types.ToolsCapability()
        peer.list_tools.return_value = types.ListToolsResult(
            tools=[], nextCursor="next"
        )
        with (
            patch.object(adapter, "authorize", side_effect=[{}, Denied]),
            self.assertRaises(Denied),
        ):
            await adapter._names(peer)
        peer.list_tools.assert_awaited_once()
        peer.call_tool.assert_not_called()


class Permissions(unittest.IsolatedAsyncioTestCase):
    async def test_denials_open_neither_transport(self) -> None:
        with (
            patch.object(adapter, "stdio_client") as client,
            patch.object(adapter, "stdio_server") as server,
            patch.object(adapter, "catalog") as read,
        ):
            for access in (adapter.Access(), adapter.Access(incoming=True)):
                with self.assertRaises(PermissionError):
                    await adapter.discover(access)
            for access in (adapter.Access(), adapter.Access(outgoing=SCRIPT)):
                with self.assertRaises(PermissionError):
                    await adapter.serve(access)
            client.assert_not_called()
            server.assert_not_called()
            read.assert_not_called()

    async def test_unapproved_peer_paths_never_start(self) -> None:
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(adapter, "stdio_client") as start,
        ):
            root = Path(tmp)
            missing = root / "missing"
            regular = root / "data"
            regular.touch(mode=0o600)
            invalid = [root, missing, regular, Path("relative")]
            if os.name == "posix":
                link = root / "link"
                link.symlink_to(sys.executable)
                invalid.append(link)
            else:
                # Native Windows must refuse even a valid executable before launch.
                invalid.append(Path(sys.executable))
            for path in invalid:
                with self.assertRaises(ValueError):
                    await adapter.discover(adapter.Access(outgoing=path))
            start.assert_not_called()

    @patch.object(
        adapter,
        "authorize",
        return_value={"capability.publishing.brief@0.1.0": "0" * 64},
    )
    async def test_unsafe_input_and_local_errors_never_return_details(
        self, gate: AsyncMock
    ) -> None:
        with patch.object(
            adapter, "catalog", side_effect=OSError("private-marker")
        ) as read:
            rejected = await adapter._call(adapter.CATALOG, {"access": True})
            gate.assert_not_awaited()
            read.assert_not_called()
            unavailable = await adapter._call(adapter.CATALOG, {})
            read.assert_called_once_with(ROOT)
            for result in (rejected, unavailable):
                self.assertIsInstance(result, types.CallToolResult)
                self.assertNotIn("private-marker", str(result))

    @patch.object(adapter, "authorize", return_value={})
    async def test_only_bounded_valid_tool_names_leave_discovery(
        self, gate: AsyncMock
    ) -> None:
        peer = AsyncMock(spec=ClientSession)

        def page(name: str, cursor: str | None = None) -> types.ListToolsResult:
            return types.ListToolsResult(
                tools=[types.Tool(name=name, inputSchema={"type": "object"})],
                nextCursor=cursor,
            )

        peer.initialize.return_value.capabilities.tools = None
        self.assertEqual(await adapter._names(peer), [])
        peer.list_tools.assert_not_called()
        peer.initialize.return_value.capabilities.tools = types.ToolsCapability()
        for pages in (
            [page("first", "again"), page("second", "again")],
            [page("same", "more"), page("same")],
            [page("line\nbreak")],
            [page(f"t{i}", f"p{i}") for i in range(adapter.MAX_PAGES)],
        ):
            peer.list_tools.side_effect = pages
            with self.assertRaises(ValueError):
                await adapter._names(peer)
        peer.call_tool.assert_not_called()
        gate.assert_awaited_with("outgoing")


class StdioCommands(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *args],
            check=False,
            env={**os.environ, "BABILUS_TEST_SECRET": "private-marker"},
            input="",
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_cli_requires_the_matching_grant(self) -> None:
        for mode, flags in (
            ("serve", []),
            ("discover", []),
            ("serve", ["--allow-outgoing", str(SCRIPT)]),
            ("discover", ["--allow-incoming"]),
        ):
            result = self.run_cli(mode, *flags)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertIn("MCP disabled", result.stderr)
