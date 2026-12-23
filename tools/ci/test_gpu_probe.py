"""Exercise the in-container probe against a real worker and a synthetic Ollama server."""

import asyncio
import json
import os
import socket
import sys
import unittest
from email.parser import BytesHeaderParser
from unittest.mock import patch

from tools.diagnostics import gpu_probe
from tools.lib.release import ROOT

MODEL = "qwen3-32b"
TAG = "qwen3:32b"
DIGEST = "f" * 64
WEIGHT = {
    "name": TAG,
    "digest": DIGEST,
    "details": {"quantization_level": "Q4_K_M"},
    "size": 1024,
    "size_vram": 1024,
}


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    def test_rejects_wrong_identity_and_partial_gpu_residency(self) -> None:
        for change in (
            {"digest": "a" * 64},
            {"name": "other"},
            {"details": {"quantization_level": "F16"}},
            {"size_vram": 10},
        ):
            with (
                patch.object(
                    gpu_probe, "get", return_value={"models": [{**WEIGHT, **change}]}
                ),
                self.assertRaises(ValueError),
            ):
                gpu_probe.model_info(TAG, DIGEST, "Q4_K_M", loaded=True)

    def test_serial_streams_do_not_count_as_parallel(self) -> None:
        with (
            patch.object(gpu_probe, "infer", side_effect=[(1, 2, 5), (3, 4, 6)]),
            self.assertRaisesRegex(ValueError, "concurrent"),
        ):
            gpu_probe.load(MODEL, TAG)

    async def test_worker_propagates_disconnect_and_accepts_new_inference(self) -> None:
        stopped = asyncio.Event()
        barrier = asyncio.Barrier(2)
        calls = []

        async def engine(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            try:
                request = await reader.readuntil(b"\r\n\r\n")
                first, fields = request.split(b"\r\n", 1)
                headers = BytesHeaderParser().parsebytes(fields)
                data: dict[str, object]
                body = {}
                if first.startswith((b"GET /api/tags ", b"GET /api/ps ")):
                    data = {"models": [WEIGHT]}
                else:
                    self.assertTrue(first.startswith(b"POST /api/generate "))
                    body = json.loads(
                        await reader.readexactly(int(headers["Content-Length"]))
                    )
                    self.assertEqual(body["model"], TAG)
                    calls.append(body["options"]["num_predict"])
                    data = {
                        "model": TAG,
                        "done": True,
                        "response": "ok",
                        "eval_count": 3,
                    }
                writer.write(
                    b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n"
                )
                if first.startswith(b"POST ") and body["stream"]:
                    writer.write(b'{"response":"first"}\n')
                    await writer.drain()
                    if body["options"]["num_predict"] == 1024:
                        if not await asyncio.wait_for(reader.read(1), 5):
                            stopped.set()
                        return
                    await asyncio.wait_for(barrier.wait(), 5)
                    await asyncio.sleep(0.05)
                writer.write(json.dumps(data).encode() + b"\n")
                await writer.drain()
            finally:
                writer.close()

        async with await asyncio.start_server(engine, "127.0.0.1", 0) as server:
            target = f"127.0.0.1:{server.sockets[0].getsockname()[1]}"
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                endpoint = f"127.0.0.1:{sock.getsockname()[1]}"
                worker = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-I",
                    "-c",
                    "import os,sys,uvicorn;sys.path.insert(0,os.getcwd());"
                    "uvicorn.run('src.main:app',fd=int(sys.argv[1]),loop='asyncio',log_level='error',access_log=False)",
                    str(sock.fileno()),
                    pass_fds=(sock.fileno(),),
                    cwd=ROOT / "workers/llm",
                    env={
                        "PATH": os.defpath,
                        "LLM_ENGINE": "ollama",
                        "LLM_MOCK": "false",
                        "OLLAMA_URL": "http://" + target,
                    },
                )
                try:
                    async with asyncio.timeout(12):
                        while not sock.getsockopt(
                            socket.SOL_SOCKET, socket.SO_ACCEPTCONN
                        ):
                            self.assertIsNone(worker.returncode)
                            await asyncio.sleep(0.02)
                    with (
                        patch.object(gpu_probe, "ENGINE", target),
                        patch.object(gpu_probe, "WORKER", endpoint),
                    ):
                        for phase in ("warmup", "load", "restart"):
                            result = await asyncio.to_thread(
                                gpu_probe.probe, phase, MODEL, TAG, DIGEST, "Q4_K_M"
                            )
                            self.assertEqual(result["vram_bytes"], 1024)
                            if phase == "load":
                                self.assertGreater(result["overlap_ns"], 0)
                                await asyncio.wait_for(stopped.wait(), 5)
                    self.assertEqual(calls, [16, 128, 128, 1024, 16, 16])
                finally:
                    if worker.returncode is None:
                        worker.terminate()
                        try:
                            await asyncio.wait_for(worker.wait(), 5)
                        except TimeoutError:
                            worker.kill()
                            await worker.wait()
                            raise
