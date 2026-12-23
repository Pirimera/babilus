"""Exercise process cancellation at both the OS and ASGI boundaries."""

import asyncio
import json
import os
import signal
import sys
from unittest.mock import Mock

import httpx
import pytest
from babilus_shared import async_process
from src import main

_SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]


def _assert_reaped(pid: int) -> None:
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.parametrize("exit_mode", ["cancel", "timeout", "during-spawn"])
def test_process_group_reaped_with_blocked_pipes(monkeypatch, exit_mode) -> None:
    async def run() -> None:
        started = asyncio.Event()
        release = asyncio.Event()
        create = asyncio.create_subprocess_exec
        kill_group = Mock(wraps=os.killpg)
        children = []

        async def spawn(*args, **kwargs):
            child = await create(*args, **kwargs)
            children.append(child)
            started.set()
            if exit_mode == "during-spawn":
                await release.wait()
            return child

        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        monkeypatch.setattr(os, "killpg", kill_group)
        task = asyncio.create_task(
            async_process.run_process(
                _SLEEP,
                input_bytes=b"x" * (2 * 1024 * 1024),
                max_output_bytes=1024,
                timeout=0.15 if exit_mode == "timeout" else 5,
            )
        )
        await started.wait()
        pid = children[0].pid
        assert pid == os.getpgid(pid)
        if exit_mode != "timeout":
            await asyncio.sleep(0)
            task.cancel()
            release.set()
        with pytest.raises(
            TimeoutError if exit_mode == "timeout" else asyncio.CancelledError
        ):
            await task
        kill_group.assert_called_once_with(pid, signal.SIGKILL)
        _assert_reaped(pid)

    asyncio.run(asyncio.wait_for(run(), timeout=3))


def test_failed_launch_preserves_the_original_exception(monkeypatch) -> None:
    error = FileNotFoundError("missing engine")

    async def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fail)
    with pytest.raises(FileNotFoundError) as failure:
        asyncio.run(
            async_process.run_process(
                ["missing"], input_bytes=b"", max_output_bytes=16, timeout=1
            )
        )
    assert failure.value is error


def test_full_pipes_do_not_deadlock_and_excess_output_is_cut_off() -> None:
    async def run() -> None:
        script = (
            "import sys; "
            "sys.stdout.buffer.write(b'x' * 512000); "
            "sys.stdout.buffer.write(sys.stdin.buffer.read())"
        )
        result = await async_process.run_process(
            [sys.executable, "-c", script],
            input_bytes=b"y" * 512000,
            max_output_bytes=1024000,
            timeout=2,
        )
        assert result == b"x" * 512000 + b"y" * 512000
        with pytest.raises(ValueError, match="output exceeded"):
            await async_process.run_process(
                [
                    sys.executable,
                    "-c",
                    "import sys; sys.stdout.buffer.write(b'x'*4000000)",
                ],
                input_bytes=b"y" * 512000,
                max_output_bytes=256,
                timeout=2,
            )

    asyncio.run(asyncio.wait_for(run(), timeout=5))


def test_disconnect_reaps_child_and_allows_health_during_speech(monkeypatch) -> None:
    async def run() -> None:
        create = asyncio.create_subprocess_exec
        children = []
        started = asyncio.Event()
        disconnected = asyncio.Event()

        async def spawn(*args, **kwargs):
            child = await create(*args, **kwargs)
            children.append(child)
            started.set()
            return child

        async def stalled(*args, **kwargs):
            return await async_process.run_process(
                _SLEEP, input_bytes=b"test", max_output_bytes=1024, timeout=10
            )

        monkeypatch.setattr(main, "MOCK", False)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        monkeypatch.setattr(main, "synthesize_wav", stalled)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            scope = {
                "type": "http",
                "method": "POST",
                "path": "/infer",
                "headers": [(b"content-type", b"application/json")],
                "query_string": b"",
                "scheme": "http",
                "http_version": "1.1",
            }
            sent = []
            chunks = [
                {"type": "http.request", "body": b'{"text":', "more_body": True},
                {"type": "http.request", "body": b'"hello"}', "more_body": False},
            ]

            async def receive():
                if chunks:
                    return chunks.pop(0)
                await disconnected.wait()
                return {"type": "http.disconnect"}

            async def send(message):
                sent.append(message)

            request = asyncio.create_task(main.app(scope, receive, send))
            try:
                await started.wait()
                assert (await client.get("/health")).json()["status"] == "ok"
                assert not request.done()
                assert children[0].returncode is None
            finally:
                disconnected.set()
                await request
            assert not sent
            _assert_reaped(children[0].pid)

    asyncio.run(asyncio.wait_for(run(), timeout=3))


def test_admission_binds_body_size_deadline_and_parallelism_before_inference() -> None:
    async def run() -> None:
        started = asyncio.Event()
        calls = 0

        async def stalled(scope, receive, send):
            nonlocal calls
            while (await receive()).get("more_body", False):
                pass
            calls += 1
            started.set()
            await asyncio.Future()

        app = async_process.InferenceGuard(
            stalled, service="test", max_body_bytes=8, timeout=0.15, concurrency=1
        )
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:

            async def chunks():
                yield b"1234"
                yield b"56789"

            too_long = await client.post("/infer", content=b"123456789")
            assert too_long.status_code == 413 and not calls
            oversized = await client.post("/infer", content=chunks())
            assert oversized.status_code == 413 and not calls
            first = asyncio.create_task(client.post("/infer", content=b"12345678"))
            await started.wait()
            busy = await client.post("/infer", content=b"1")
            assert busy.status_code == 503
            expired = await first
            assert expired.status_code == 504
            assert calls == 1
            for response in (too_long, oversized, busy, expired):
                body = json.loads(response.content)
                assert body == {
                    "status": "failed",
                    "service": "test",
                    "error": "Inference failed",
                }

    asyncio.run(asyncio.wait_for(run(), timeout=3))


@pytest.mark.parametrize("timeout", [0, float("inf"), float("nan")])
def test_guard_rejects_invalid_time_limits(timeout) -> None:
    with pytest.raises(ValueError):
        async_process.InferenceGuard(
            main.app, service="test", max_body_bytes=8, timeout=timeout
        )
