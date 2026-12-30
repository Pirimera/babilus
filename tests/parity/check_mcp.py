"""Run a real MCP session against fresh and upgraded local gateways. No inference."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tests.contract.client import ContractClient
from tests.e2e.check_app_access import Applications, path
from tests.parity.environment import ROLES, gateways
from tools.dev import mcp_stdio
from tools.dev.pack_hub import catalog
from tools.lib.capability_packs import ROOT
from tools.lib.mcp_access import Denied

URL = "/v1/mcp/authorize"
POLICY = "/v1/admin/tenants/normal/policy"
INCOMING = "mcp.incoming"
OUTGOING = "mcp.outgoing"
BRIEF = "capability.publishing.brief@0.1.0"
PROOFREAD = "capability.publishing.proofread@0.2.0"


PEER = """
import json, os, sys
assert not any(k.startswith("BABILUS_") for k in os.environ)
print("private-marker", file=sys.stderr)
for line in sys.stdin:
    msg=json.loads(line)
    method=msg["method"]
    with open(log, "a", encoding="utf-8") as out:
        print(method, file=out)
    if method == "initialize":
        result = {"protocolVersion": msg["params"]["protocolVersion"],
                  "serverInfo": {"name": "fixture", "version": "1"},
                  "capabilities": {"tools": {}}, "instructions": "private-marker"}
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        last=msg.get("params", {}).get("cursor") == "next"
        result = {"tools": [{"name": "first" if last else "second",
                  "description": "private-marker", "inputSchema": {"type": "object"}}]}
        if not last:
            result["nextCursor"]="next"
    else:
        raise AssertionError("unexpected method")
    print(json.dumps({"id":msg["id"],"jsonrpc":"2.0","result":result}), flush=True)
"""


async def discover(env):
    # The supervised child records methods only. Never write its application key.
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env):
        log = Path(tmp) / "methods"
        executable = Path(tmp) / "local peer"
        executable.write_text(
            f"#!{sys.executable} -I\nlog = {str(log)!r}\n" + PEER, encoding="utf-8"
        )
        executable.chmod(0o700)
        names = await mcp_stdio.discover(mcp_stdio.Access(outgoing=executable))
        assert names == ["first", "second"]
        assert log.read_text(encoding="utf-8").splitlines() == [
            "initialize",
            "notifications/initialized",
            "tools/list",
            "tools/list",
        ]


async def exercise(service, client, keys):
    _, url, db, redis = service
    app = Applications(service, client, keys, None, None)
    record, secret, key = await app.create("Local reader", [INCOMING, BRIEF])
    other, _, second = await app.create("Other app", [INCOMING, OUTGOING, PROOFREAD])
    foreign_id, _, foreign = await app.create(
        "Other workspace", [INCOMING], tenant="limited"
    )
    expected = {"tenant_id": "normal", "access_id": record, "direction": "incoming"}
    env = {
        "BABILUS_MCP_GATEWAY": url,
        "BABILUS_MCP_TENANT_ID": "normal",
        "BABILUS_MCP_ACCESS_ID": record,
        "BABILUS_MCP_APP_KEY": key,
    }
    observations = []
    original = await app.call("GET", POLICY)
    bundle = catalog(ROOT)
    brief = bundle[BRIEF.removeprefix("capability.")].metadata()
    check = bundle[PROOFREAD.removeprefix("capability.")].metadata()

    async def workspace(*names, enabled=True):
        response = await app.call(
            "PUT",
            POLICY,
            json=original
            | {"features": dict.fromkeys(names, True), "enabled": enabled},
        )
        assert response["features"] == dict.fromkeys(names, True)

    async def admission(status=200, code=None, *, body=expected, token=key, target=URL):
        response = await client.post(
            target, headers={"Authorization": "Bearer " + token}, json=body
        )
        assert response.status_code == status, (response.status_code, status)
        assert token not in response.text
        value = response.json()
        if code:
            assert value["detail"]["error"]["code"] == code, value
            assert "packages" not in value
        else:
            assert response.headers["cache-control"] == "no-store"
            assert value == {**body, "allowed": True, "packages": value["packages"]}
        observations.append((status, code, value.get("packages")))
        return value.get("packages")

    assert (await client.post(URL, json=expected)).status_code == 401
    await admission(401, "UNAUTHORIZED", token=keys["admin"])
    await admission(403, "APPLICATION_KEY_REQUIRED", token=keys["normal"])
    await admission(403, "FEATURE_DISABLED")
    await workspace(INCOMING, BRIEF, PROOFREAD)
    await admission(403, "ACCESS_MISMATCH", token=second)
    await admission(403, "TENANT_MISMATCH", token=foreign)
    await admission(403, "TENANT_MISMATCH", target=URL + "?tenant_id=limited")
    for change in (
        {"direction": "both"},
        {"access_id": None},
        {"outgoing": True},
        {"permissions": [INCOMING]},
        {"tenant_id": "x" * 3000},
    ):
        await admission(422, "INVALID_REQUEST", body=expected | change)
    await admission(422, "INVALID_REQUEST", target=URL + "?access_id=" + other)
    assert await admission() == [{"permission": BRIEF, "sha256": brief["sha256"]}]
    assert await admission(token=second, body=expected | {"access_id": other}) == [
        {"permission": PROOFREAD, "sha256": check["sha256"]}
    ]
    outgoing = expected | {"direction": "outgoing"}
    await admission(
        403, "FEATURE_DISABLED", body=outgoing | {"access_id": other}, token=second
    )
    await workspace(INCOMING, OUTGOING, BRIEF, PROOFREAD)
    await admission(403, "FEATURE_DISABLED", body=outgoing)
    assert await admission(token=second, body=outgoing | {"access_id": other}) == []
    with patch.dict(os.environ, env), patch.object(mcp_stdio, "stdio_client") as start:
        try:
            await mcp_stdio.discover(
                mcp_stdio.Access(outgoing=Path(sys.executable).resolve())
            )
        except Denied:
            pass
        else:
            raise AssertionError("peer started without application permission")
        start.assert_not_called()
    await redis.set("platform:maintenance_mode", "true")
    await admission(503, "MAINTENANCE_MODE")
    await redis.delete("platform:maintenance_mode")

    peer = StdioServerParameters(
        command=sys.executable,
        args=["-I", str(ROOT / "tools/dev/mcp_stdio.py"), "serve", "--allow-incoming"],
        env=env,
    )
    async with (
        asyncio.timeout(30),
        stdio_client(peer) as streams,
        ClientSession(*streams) as session,
    ):
        hello = await session.initialize()
        assert (
            hello.capabilities.prompts is None and hello.capabilities.resources is None
        )
        for name, args in (
            (mcp_stdio.CATALOG, {"source": "private-marker"}),
            (mcp_stdio.CATALOG, {"tenant_id": "private-marker"}),
            ("install", {"package": "private-marker"}),
            ("discover", {"outgoing": "private-marker"}),
        ):
            denied = await session.call_tool(name, args)
            assert denied.isError and denied.structuredContent is None
            assert "private-marker" not in denied.model_dump_json()
        assert [tool.name for tool in (await session.list_tools()).tools] == [
            mcp_stdio.CATALOG
        ]

        async def read(packages):
            result = await session.call_tool(mcp_stdio.CATALOG, {})
            if packages is None:
                assert result.isError and result.structuredContent is None
            else:
                assert not result.isError and result.structuredContent == {
                    "packages": packages
                }
            assert key not in result.model_dump_json()
            observations.append(("read", packages))

        await read([brief])
        await workspace(INCOMING, OUTGOING, PROOFREAD)
        await read([])
        await app.call(
            "PATCH", path("normal", record), json={"permissions": [INCOMING, PROOFREAD]}
        )
        await read([check])
        await workspace(OUTGOING, PROOFREAD)
        await read(None)
        assert not (await session.list_tools()).tools
        await workspace(INCOMING, OUTGOING, PROOFREAD)
        await app.call(
            "PATCH", path("normal", record), json={"permissions": [OUTGOING, PROOFREAD]}
        )
        await read(None)
        await discover(env)
        await app.call(
            "PATCH", path("normal", record), json={"permissions": [INCOMING, PROOFREAD]}
        )
        await read([check])
        await app.call("PATCH", path("normal", record), json={"disabled": True})
        await admission(403, "ACCESS_DISABLED")
        await read(None)
        await app.call("PATCH", path("normal", record), json={"disabled": False})
        await workspace(INCOMING, PROOFREAD, enabled=False)
        await admission(403, "TENANT_DISABLED")
        await read(None)
        await workspace(INCOMING, PROOFREAD)
        await read([check])
        await app.call("DELETE", path("normal", record, "secrets", secret))
        await admission(401, "UNAUTHORIZED")
        await read(None)
    rows = await db.fetch(
        "SELECT actor, tenant_id, details_json FROM audit_log WHERE action='mcp.authorize'"
    )
    assert {(row["tenant_id"], row["actor"]) for row in rows} == {
        ("normal", "application:" + record),
        ("normal", "application:" + other),
        ("limited", "application:" + foreign_id),
    }
    assert all(
        set(json.loads(r["details_json"])) == {"direction", "code"} for r in rows
    )
    assert {"FEATURE_DISABLED", "ALLOWED", "ACCESS_MISMATCH", "TENANT_MISMATCH"} <= {
        json.loads(r["details_json"])["code"] for r in rows
    }
    assert all(secret not in str(rows) for secret in app.secrets)
    assert not await db.fetchval("SELECT count(*) FROM jobs")
    assert not await db.fetchval("SELECT count(*) FROM usage_daily")
    return observations


async def main():
    calls = []

    async def unexpected(reader, writer):
        calls.append(True)
        writer.close()

    server = await asyncio.start_server(unexpected, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port, cloud_port=port) as (services, keys, _):
        results = []
        for role in ROLES:
            async with ContractClient(
                base_url=services[role][1], timeout=15, trust_env=False
            ) as client:
                results.append(await exercise(services[role], client, keys))
        assert results[0] == results[1] and not calls
    print(
        "MCP authorization, isolation, live revocation and no inference OK on both databases"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
