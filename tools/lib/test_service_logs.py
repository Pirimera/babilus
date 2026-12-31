"""Exercise the project boundary and the wire protocol without Docker."""

import asyncio
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

from tools.diagnostics import service_logs as relay

CID = "a" * 64
STAMP = b"2026-01-01T12:00:00.123456789Z "


class Relay(unittest.IsolatedAsyncioTestCase):
    def test_allowlisted_fields_only(self):
        for raw, expected in [
            (b'INFO "GET /ready?token=secret HTTP/1.1" 200 OK', b"INFO GET /ready 200"),
            (b'"POST /private/123 HTTP/1.1" 403', b"EVENT POST [request] 403"),
            (
                b"job_failure job=secret phase=retry category=model attempt=1",
                b"EVENT job_failure phase=retry category=model",
            ),
            (b"ERROR Authorization: Bearer secret", b"ERROR [details omitted]"),
            (b"<script>private</script>", b"EVENT [details omitted]"),
        ]:
            self.assertEqual(
                relay.summary(STAMP + raw + b"\n"), STAMP + expected + b"\n"
            )
        self.assertEqual(relay.summary(b"invalid timestamp and private text"), b"")

    async def test_service_and_project_scope(self):
        commands = []

        @asynccontextmanager
        async def command(*args):
            commands.append(args)
            child = AsyncMock()
            child.wait.return_value = 0
            child.stdout = asyncio.StreamReader()
            if args[0] == "ps":
                self.assertIn("label=com.docker.compose.project=example", args)
                self.assertIn("label=com.docker.compose.oneoff=False", args)
                self.assertIn("status=running", args)
                child.stdout.feed_data(f"{CID} gateway\n{'c' * 64} other\n".encode())
            else:
                self.assertEqual(args, ("logs", "--timestamps", "--tail", "1", CID))
                child.stdout.feed_data(STAMP + b"INFO private\n")
            child.stdout.feed_eof()
            yield child

        slots = asyncio.Semaphore(2)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(relay, "command", command),
        ):
            path = Path(tmp) / "relay.sock"
            server = await asyncio.start_unix_server(
                lambda r, w: relay.handle(r, w, "example", slots), path=path
            )

            async def request(line):
                reader, writer = await asyncio.open_unix_connection(path)
                try:
                    writer.write(f"{line} HTTP/1.1\r\n\r\n".encode())
                    return await asyncio.wait_for(reader.read(), 2)
                finally:
                    writer.close()
                    await writer.wait_closed()

            async with server:
                for line in (
                    "POST /catalog",
                    "GET /containers/json",
                    f"GET /history/other/{CID}/1",
                    f"GET /follow/gateway/{CID}/501",
                    f"GET /history/../{CID}/1",
                ):
                    self.assertIn(b"502", await request(line))
                self.assertFalse(commands)
                listing = await request("GET /catalog")
                self.assertEqual(
                    json.loads(listing.split(b"\r\n\r\n")[1]), {"gateway": CID}
                )
                for wrong in (f"valkey/{CID}", "gateway/" + "b" * 64):
                    self.assertIn(b"502", await request(f"GET /history/{wrong}/1"))
                self.assertTrue(all(cmd[0] == "ps" for cmd in commands))
                data = await request(f"GET /history/gateway/{CID}/1")
                self.assertEqual(data, relay.OK + STAMP + b"INFO [details omitted]\n")

    async def test_directory_must_be_private_and_project_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with self.assertRaises(ValueError):
                await relay.serve(directory, "")
            directory.chmod(0o755)
            with self.assertRaises(ValueError):
                await relay.serve(directory, "example")
