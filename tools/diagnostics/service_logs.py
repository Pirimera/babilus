"""Project-scoped service log summaries on a private Unix socket. Linux, Python 3.11+."""

import argparse
import asyncio
import json
import os
import re
from contextlib import asynccontextmanager, suppress
from pathlib import Path

SERVICES = frozenset(
    [
        "face-service",
        "gateway",
        "image-gen-service",
        "job-consumer",
        "llm-service",
        "ocr-service",
        "ops-console",
        "postgres",
        "transform-service",
        "tts-service",
        "valkey",
        "video-service",
        "vlm-service",
    ]
)
DOCKER = ("/usr/bin/docker", "--host=unix:///var/run/docker.sock")
STAMP = re.compile(rb"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{1,9}Z) (.*)")
HTTP = re.compile(
    rb'"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) ([^ "]+) HTTP/[\d.]+" ([1-5]\d\d)\b'
)
LEVEL = re.compile(rb"\b(DEBUG|INFO|NOTICE|WARNING|WARN|ERROR|FATAL|PANIC|LOG)\b")
EVENTS = (
    b"job_failure",
    b"Queue recovery deferred",
    b"Worker operation failed",
    b"Gateway unavailable",
    b"checkpoint starting",
    b"checkpoint complete",
    b"ready to accept connections",
    b"Ready to accept connections",
    b"Background saving",
    b"DB saved on disk",
    b"Application startup complete",
    b"Starting server",
    b"Shutting down",
    b"connection refused",
    b"timeout",
)
ROUTES = (b"/health", b"/ready", b"/infer", b"/metrics", b"/v1/jobs/submit")
OK = b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n"


def summary(line: bytes) -> bytes:
    """Emit known tokens only. Never pass through text, identifiers or query strings."""
    match = STAMP.fullmatch(line.rstrip(b"\r\n"))
    if not match:
        return b""
    stamp, body = match.groups()
    level = LEVEL.search(body)
    fields = [stamp, level[1] if level else b"EVENT"]
    http = HTTP.search(body)
    if http:
        route = http[2].split(b"?", 1)[0]
        fields.extend((http[1], route if route in ROUTES else b"[request]", http[3]))
    else:
        event = next((item for item in EVENTS if item in body), b"[details omitted]")
        fields.append(event)
        if body.isdigit() and len(body) <= 5:
            fields[-1] = b"listener started"
        if body.startswith(b"job_failure "):
            for key, values in (
                (b"phase", b"retry|failed"),
                (
                    b"category",
                    b"admission|authorization|input|capacity|model|schema|delivery|internal",
                ),
            ):
                field = re.search(rb"\b" + key + rb"=(" + values + rb")\b", body)
                if field:
                    fields.append(field[0])
    return b" ".join(fields) + b"\n"


@asynccontextmanager
async def command(*args):
    child = await asyncio.create_subprocess_exec(
        *DOCKER,
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"},
    )
    try:
        yield child
    finally:
        if child.returncode is None:
            with suppress(ProcessLookupError):
                child.kill()
            await child.communicate()


async def catalog(project):
    # Never infer membership from a container name or accept a project from a client.
    async with (
        asyncio.timeout(4),
        command(
            "ps",
            "--no-trunc",
            "--filter",
            "label=com.docker.compose.project=" + project,
            "--filter",
            "status=running",
            "--filter",
            "label=com.docker.compose.oneoff=False",
            "--format",
            '{{.ID}} {{.Label "com.docker.compose.service"}}',
        ) as child,
    ):
        active = {}
        async for line in child.stdout:
            cid, service = line.decode("ascii").strip().split()
            if service in SERVICES and re.fullmatch("[0-9a-f]{64}", cid):
                if service in active:
                    raise ValueError("Ambiguous service")
                active[service] = cid
        if await child.wait():
            raise OSError
        return active


async def send(writer, data):
    writer.write(data)
    await asyncio.wait_for(writer.drain(), 5)


async def logs(reader, writer, cid, tail, follow):
    args = ["logs", "--timestamps", "--tail", str(tail)]
    if follow:
        args.append("--follow")
    async with command(*args, cid) as child:
        if not follow:
            result = bytearray()
            async with asyncio.timeout(5):
                async for line in child.stdout:
                    result.extend(summary(line))
                    if len(result) > 256 * 1024:
                        raise ValueError
                if await child.wait():
                    raise OSError
            await send(writer, OK + result)
            return
        # Detect a disconnected reader even when the service produces no traffic.
        await send(writer, OK)

        async def forward():
            async for line in child.stdout:
                if data := summary(line):
                    await send(writer, data)

        async with asyncio.TaskGroup() as group:
            closed = group.create_task(reader.read(1))
            stream = group.create_task(forward())
            _, waiting = await asyncio.wait(
                (closed, stream), return_when=asyncio.FIRST_COMPLETED
            )
            for task in waiting:
                task.cancel()


async def handle(reader, writer, project, slots):
    started = False
    try:
        if slots.locked():
            return
        async with slots:
            raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
            method, target, version = raw.split(b"\r\n", 1)[0].decode("ascii").split()
            if method != "GET" or version != "HTTP/1.1":
                raise ValueError
            if target == "/catalog":
                await send(writer, OK + json.dumps(await catalog(project)).encode())
                return
            match = re.fullmatch(
                r"/(follow|history)/([a-z-]+)/([0-9a-f]{64})/([1-9]\d{0,2})", target
            )
            if not match:
                raise ValueError
            mode, name, cid, tail = match.groups()
            if (
                name not in SERVICES
                or int(tail) > 500
                or (await catalog(project)).get(name) != cid
            ):
                raise ValueError
            started = mode == "follow"
            await logs(reader, writer, cid, tail, started)
    except (
        ValueError,
        OSError,
        asyncio.LimitOverrunError,
        asyncio.IncompleteReadError,
        ExceptionGroup,
    ):
        if not started:
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
    finally:
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()


async def serve(directory, project):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise ValueError("Invalid Compose project")
    if (
        not directory.is_absolute()
        or directory.resolve() != directory
        or directory.stat().st_uid != os.getuid()
        or directory.stat().st_mode & 0o077
    ):
        raise ValueError("Expected a private, owner-only directory")
    path = directory / "babilus-logs.sock"
    slots = asyncio.Semaphore(12)
    server = await asyncio.start_unix_server(
        lambda r, w: handle(r, w, project, slots),
        path=path,
        limit=4096,
    )
    try:
        async with server:
            await server.serve_forever()
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("project")
    args = parser.parse_args()
    os.umask(0o077)
    asyncio.run(serve(args.directory, args.project))
