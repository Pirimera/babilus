"""Console accounts, sessions and roles on fresh and upgraded databases.

Tests clear the last used TOTP step between sign-ins instead of waiting 30 seconds.
The reuse checks keep it.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import re
import struct
import time

import httpx

from tests.contract.client import OPERATIONS, ContractClient
from tests.parity.environment import CONSOLE_ORIGIN, EXE, gateways

SESSION = "/v1/console/session"
USERS = "/v1/console/users"
SETUP = "/v1/console/setup"
COOKIE = "__Host-babilus_session"
ORIGIN = {"Origin": CONSOLE_ORIGIN}
RANKS = {"viewer": 0, "operator": 1, "admin": 2}
ACTIVE = "SELECT count(*) FROM console_users WHERE role='admin' AND password_hash IS NOT NULL AND disabled_at IS NULL"


async def container_logs(reader, writer):
    """A synthetic relay whose log stream never ends."""
    try:
        target = (await reader.readuntil(b"\r\n\r\n")).split()[1].decode()
        if target == "/catalog":
            data = json.dumps({"gateway": "ab" * 32})
            writer.write(
                f"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: {len(data)}\r\n\r\n{data}".encode()
            )
            await writer.drain()
        elif target == "/follow/gateway/" + "ab" * 32 + "/2":
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
            writer.write(b"first\n")
            await writer.drain()
            await reader.read(1)
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.close()


class Upstream:
    """Stands in for every worker. Console credentials must never reach one."""

    def __init__(self):
        self.requests = []

    async def handle(self, reader, writer):
        try:
            self.requests.append((await reader.readuntil(b"\r\n\r\n")).lower())
            writer.write(
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 2\r\n\r\n{}"
            )
            await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


def password_for(name):
    # A password may not contain the username.
    return f"synthetic lamp orchard {name[0]}{len(name)}"


def totp(secret, offset=0):
    step = int(time.time()) // 30 + offset
    digest = hmac.new(
        base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1
    ).digest()
    start = digest[19] & 15
    number = struct.unpack(">I", digest[start : start + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


class Console:
    def __init__(self, client, db, redis, env):
        self.client, self.db, self.redis, self.env = client, db, redis, env
        self.secrets = {}
        self.sent = []

    async def call(self, method, path, status, code=None, *, session=None, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        if session:
            headers["Cookie"] = f"{COOKIE}={session['token']}"
            if method != "GET":
                headers.setdefault("X-CSRF-Token", session["csrf_token"])
        response = await self.client.request(method, path, headers=headers, **kwargs)
        body = response.json() if response.content else None
        found = (body or {}).get("detail", {}) if isinstance(body, dict) else {}
        found = found["error"]["code"] if isinstance(found, dict) and found else None
        assert (response.status_code, found) == (status, code), (
            method,
            path,
            response.status_code,
            found,
        )
        return response

    async def command(self, *arguments):
        process = await asyncio.create_subprocess_exec(
            str(EXE),
            "console-setup",
            *arguments,
            env=self.env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(process.communicate(), 10)
        return process.returncode, out.decode(), err.decode()

    async def enroll(self, name, token):
        start = await self.call(
            "POST", SETUP, 200, headers=ORIGIN, json={"setup_token": token}
        )
        assert start.json()["username"] == name
        secret = self.secrets[name] = start.json()["totp_secret"]
        assert f"secret={secret}" in start.json()["otpauth_uri"]
        self.sent += [token, secret, password_for(name)]
        await self.call(
            "POST",
            SETUP + "/complete",
            204,
            headers=ORIGIN,
            json={
                "setup_token": token,
                "password": password_for(name),
                "code": totp(secret),
            },
        )

    async def sign_in(self, name, status=201, error=None, *, fresh=True, **changes):
        if fresh:
            await self.db.execute(
                "UPDATE console_users SET totp_last_step=NULL WHERE username=$1", name
            )
        headers = changes.pop("headers", ORIGIN)
        body = {
            "username": name,
            "password": password_for(name),
            "code": totp(self.secrets.get(name, "A" * 32)),
        } | changes
        response = await self.call(
            "POST", SESSION, status, error, headers=headers, json=body
        )
        if status != 201:
            return response
        cookie = response.headers["set-cookie"]
        match = re.fullmatch(
            COOKIE + r"=([\w-]{43}); Path=/; Secure; HttpOnly; SameSite=Strict", cookie
        )
        assert match, "cookie attributes"
        self.sent += [match[1], response.json()["csrf_token"]]
        return response.json() | {"token": match[1]}

    async def add(self, admin, name, role):
        response = await self.call(
            "POST", USERS, 201, session=admin, json={"username": name, "role": role}
        )
        assert response.json()["user"]["status"] == "setup_pending"
        await self.enroll(name, response.json()["setup_token"])
        session = await self.sign_in(name)
        assert session["user"]["role"] == role
        return session

    async def state(self):
        """Everything a refused request must leave alone. Audit records are expected."""
        rows = [
            await self.db.fetch(f"SELECT * FROM {table} ORDER BY 1")
            for table in (
                "tenant_policies",
                "console_users",
                "jobs",
                "model_installs",
                "evaluation_runs",
            )
        ]
        return rows, await self.redis.get("platform:maintenance_mode")


async def bootstrap(c):
    for name in ("Ada", "a"):
        code, out, err = await c.command(name)
        assert code == 1 and not out and "console username" in err
    code, out, _ = await c.command("ada")
    assert code == 0 and "(admin)" in out
    first = out.split()[-1]
    code, out, _ = await c.command("ada")
    token = out.split()[-1]
    assert code == 0 and token != first

    body = {"setup_token": token}
    for headers in ({}, {"Origin": "https://other.example.test"}, {"Origin": "null"}):
        await c.call("POST", SETUP, 403, "ORIGIN_REJECTED", headers=headers, json=body)
    for bad in ({}, {"setup_token": "short"}, body | {"extra": 1}):
        await c.call("POST", SETUP, 422, "INVALID_REQUEST", headers=ORIGIN, json=bad)
    await c.call(
        "POST",
        SETUP,
        401,
        "INVALID_SETUP_TOKEN",
        headers=ORIGIN,
        json={"setup_token": first},
    )
    secrets = [
        (await c.call("POST", SETUP, 200, headers=ORIGIN, json=body)).json()[
            "totp_secret"
        ]
        for _ in range(2)
    ]
    assert secrets[0] == secrets[1]
    good = {"password": password_for("ada"), "code": totp(secrets[0])}
    wrong = f"{(int(good['code']) + 1) % 1_000_000:06d}"
    for change, status, error in (
        ({"password": "password12345"}, 422, "PASSWORD_REJECTED"),
        ({"password": "short"}, 422, "INVALID_REQUEST"),
        ({"code": "12"}, 422, "INVALID_REQUEST"),
        ({"code": wrong}, 401, "INVALID_CREDENTIALS"),
    ):
        await c.call(
            "POST",
            SETUP + "/complete",
            status,
            error,
            headers=ORIGIN,
            json=body | good | change,
        )
    await c.sign_in("ada", 401, "INVALID_CREDENTIALS")
    await c.enroll("ada", token)
    for path, extra in ((SETUP, {}), (SETUP + "/complete", good)):
        await c.call(
            "POST",
            path,
            401,
            "INVALID_SETUP_TOKEN",
            headers=ORIGIN,
            json=body | extra,
        )
    row = await c.db.fetchrow("SELECT * FROM console_users")
    raw = base64.b32decode(secrets[0])
    assert row["password_hash"].startswith("$argon2id$") and row["setup_digest"] is None
    assert raw not in row["totp_secret"]
    assert base64.b64encode(raw) not in row["totp_secret"]
    # The code used for setup cannot also sign in.
    await c.sign_in("ada", 401, "INVALID_CREDENTIALS", fresh=False)


async def sign_in(c, public):
    refused = [
        await c.sign_in("ada", 401, "INVALID_CREDENTIALS", password="wrong"),
        await c.sign_in("nobody", 401, "INVALID_CREDENTIALS"),
        await c.sign_in("ada", 401, "INVALID_CREDENTIALS", code=totp("B" * 32)),
    ]
    assert len({r.text for r in refused}) == 1
    assert not any("set-cookie" in r.headers for r in refused)
    await c.sign_in("ada", 403, "ORIGIN_REJECTED", headers={})
    await c.sign_in("ada", 422, "INVALID_REQUEST", code="1234567")
    await c.sign_in("ada", 422, "INVALID_REQUEST", role="admin")

    session = await c.sign_in("ada")
    await c.sign_in("ada", 401, "INVALID_CREDENTIALS", fresh=False)
    await c.db.execute("UPDATE console_users SET totp_last_step=NULL")
    body = {
        "username": "ada",
        "password": password_for("ada"),
        "code": totp(c.secrets["ada"]),
    }
    racing = await asyncio.gather(
        *(c.client.post(SESSION, headers=ORIGIN, json=body) for _ in range(4))
    )
    assert sorted(r.status_code for r in racing) == [201, 401, 401, 401]

    # A session has no meaning on the public port, with or without the CSRF token.
    headers = {
        "Cookie": f"{COOKIE}={session['token']}",
        "X-CSRF-Token": session["csrf_token"],
    }
    async with httpx.AsyncClient(base_url=public, trust_env=False) as client:
        for method, path, status in (
            ("GET", "/v1/admin/tenants", 401),
            ("POST", "/v1/admin/maintenance/enable", 401),
            ("GET", SESSION, 404),
            ("GET", USERS, 404),
        ):
            response = await client.request(method, path, headers=headers)
            assert response.status_code == status, path

    current = (await c.call("GET", SESSION, 200, session=session)).json()
    assert current.keys() == session.keys() - {"token"}
    for key in ("csrf_token", "idle_expires_at", "expires_at"):
        assert current[key] == session[key], key
    assert "totp" not in str(current) and "password" not in str(current)
    replaced = await c.sign_in(
        "ada", headers=ORIGIN | {"Cookie": f"{COOKIE}={session['token']}"}
    )
    await c.call("GET", SESSION, 401, "UNAUTHORIZED", session=session)
    return replaced


async def lifetime(c, admin):
    digest = hashlib.sha256(admin["token"].encode()).digest()
    seen = "SELECT now()-last_seen_at>interval '20 minutes' FROM console_sessions WHERE token_digest=$1"
    move = "UPDATE console_sessions SET last_seen_at=now()-$2::text::interval WHERE token_digest=$1"
    await c.db.execute(move, digest, "29 minutes")
    for path in (SESSION, "/ready", "/v1/admin/health/detail", "/v1/console/status"):
        await c.call("GET", path, 200, session=admin)
        assert await c.db.fetchval(seen, digest), f"{path} polling extended the session"
    await c.call("GET", USERS, 200, session=admin)
    assert not await c.db.fetchval(seen, digest)
    await c.db.execute(move, digest, "31 minutes")
    await c.call("GET", USERS, 401, "UNAUTHORIZED", session=admin)
    await c.db.execute(move, digest, "0 minutes")
    await c.db.execute(
        "UPDATE console_sessions SET expires_at=now() WHERE token_digest=$1", digest
    )
    await c.call("GET", USERS, 401, "UNAUTHORIZED", session=admin)
    return await c.sign_in("ada")


async def roles(c, sessions):
    """Every session operation against every role, then writes without a CSRF token."""
    await c.redis.set("platform:maintenance_mode", "false")
    operations = [
        (name, method.upper(), re.sub(r"\{[^}]+\}", "synthetic", path), spec)
        for name, (method, path, spec) in OPERATIONS.items()
        if any("consoleSession" in item for item in spec.get("security") or [])
        and name not in ("deleteConsoleSession", "streamServiceLogs")
    ]
    assert len(operations) == 68 + 8 - 2
    before = await c.state()
    for name, method, path, spec in operations:
        required = spec.get("x-required-role", "viewer")
        await c.call(method, path, 401, "UNAUTHORIZED")
        for role, session in sessions.items():
            if method != "GET":
                for headers in (
                    {"X-CSRF-Token": ""},
                    {"X-CSRF-Token": session["token"]},
                ):
                    await c.call(
                        method,
                        path,
                        403,
                        "CSRF_REJECTED",
                        session=session,
                        headers=headers,
                    )
            if RANKS[role] < RANKS[required]:
                await c.call(method, path, 403, "ROLE_FORBIDDEN", session=session)
    assert await c.state() == before, "a refused request changed something"
    assert await c.db.fetchval(
        "SELECT count(*)>0 FROM audit_log WHERE action='console.access.refused' AND actor='user:vera'"
    )
    for name, method, path, spec in operations:
        required = spec.get("x-required-role", "viewer")
        session = sessions[required]
        content = {"json": []} if "requestBody" in spec else {}
        headers = {
            "Cookie": f"{COOKIE}={session['token']}",
            "X-CSRF-Token": session["csrf_token"],
        }
        response = await c.client.request(method, path, headers=headers, **content)
        assert response.status_code != 401, name
        assert not any(
            code in response.text for code in ("ROLE_FORBIDDEN", "CSRF_REJECTED")
        ), name


async def audit_identity(c, admin, public, platform_key):
    await c.db.execute("DELETE FROM audit_log WHERE action LIKE 'maintenance.%'")
    forged = {"Tailscale-User-Login": "user:mallory", "X-Real-IP": "192.0.2.1"}
    path, body = "/v1/admin/maintenance/enable", {"enabled": False}
    await c.call("POST", path, 200, session=admin, headers=forged, json=body)
    async with httpx.AsyncClient(base_url=public, trust_env=False) as client:
        key = {"Authorization": f"Bearer {platform_key}"}
        response = await client.post(path, headers=forged | key, json=body)
        assert response.status_code == 200
    actors = await c.db.fetch(
        "SELECT actor FROM audit_log WHERE action='maintenance.disable' ORDER BY created_at"
    )
    assert [r["actor"] for r in actors] == ["user:ada", "client:192.0.2.1"]


async def manage(c, admin, sessions):
    async def user(name):
        listed = (await c.call("GET", USERS, 200, session=admin)).json()["users"]
        assert [u["username"] for u in listed] == sorted(u["username"] for u in listed)
        return next(u for u in listed if u["username"] == name)

    ada, vera = await user("ada"), await user("vera")
    for body in (
        {"username": "Bad Name", "role": "viewer"},
        {"username": "new", "role": "root"},
        {"username": "new"},
    ):
        await c.call("POST", USERS, 422, "INVALID_REQUEST", session=admin, json=body)
    await c.call(
        "POST",
        USERS,
        409,
        "USERNAME_TAKEN",
        session=admin,
        json={"username": "vera", "role": "admin"},
    )
    for unknown in ("synthetic", "00000000-0000-4000-8000-000000000000"):
        path = f"{USERS}/{unknown}"
        await c.call(
            "PATCH",
            path,
            404,
            "USER_NOT_FOUND",
            session=admin,
            json={"disabled": True},
        )
        await c.call("POST", path + "/reset", 404, "USER_NOT_FOUND", session=admin)
        await c.call("DELETE", path + "/sessions", 404, "USER_NOT_FOUND", session=admin)

    own = f"{USERS}/{ada['id']}"
    before = await c.state()
    for change in ({"role": "operator"}, {"disabled": True}):
        await c.call("PATCH", own, 409, "LAST_ADMIN", session=admin, json=change)
    await c.call("POST", own + "/reset", 409, "LAST_ADMIN", session=admin)
    for change in ({}, {"role": "owner"}, {"username": "x"}):
        await c.call("PATCH", own, 422, "INVALID_REQUEST", session=admin, json=change)
    assert await c.state() == before

    target = f"{USERS}/{vera['id']}"
    viewer = sessions["viewer"]
    await c.call("GET", "/v1/admin/audit", 403, "ROLE_FORBIDDEN", session=viewer)
    await c.call("PATCH", target, 200, session=admin, json={"role": "operator"})
    await c.call("GET", "/v1/admin/audit", 200, session=viewer)
    updated = await c.call("PATCH", target, 200, session=admin, json={"disabled": True})
    assert updated.json()["status"] == "disabled"
    await c.call("GET", SESSION, 401, "UNAUTHORIZED", session=viewer)
    await c.sign_in("vera", 401, "INVALID_CREDENTIALS")
    code, out, err = await c.command("vera")
    assert code == 1 and not out and "disabled" in err
    await c.call("PATCH", target, 200, session=admin, json={"disabled": False})
    await c.call("GET", SESSION, 401, "UNAUTHORIZED", session=viewer)
    viewer = await c.sign_in("vera")
    await c.call("DELETE", target + "/sessions", 204, session=admin)
    await c.call("GET", SESSION, 401, "UNAUTHORIZED", session=viewer)

    viewer = await c.sign_in("vera")
    old = c.secrets["vera"]
    issued = await c.call("POST", target + "/reset", 201, session=admin)
    assert issued.json()["user"]["status"] == "setup_pending"
    await c.call("GET", SESSION, 401, "UNAUTHORIZED", session=viewer)
    await c.sign_in("vera", 401, "INVALID_CREDENTIALS")
    await c.db.execute(
        "UPDATE console_users SET setup_expires_at=now() WHERE username='vera'"
    )
    token = {"setup_token": issued.json()["setup_token"]}
    await c.call("POST", SETUP, 401, "INVALID_SETUP_TOKEN", headers=ORIGIN, json=token)
    issued = await c.call("POST", target + "/reset", 201, session=admin)
    await c.enroll("vera", issued.json()["setup_token"])
    assert c.secrets["vera"] != old
    await c.sign_in("vera")

    # Two administrators who demote each other at once must leave one of them.
    grace = await c.add(admin, "grace", "admin")
    other = f"{USERS}/{grace['user']['id']}"
    body = {"role": "viewer"}
    results = await asyncio.gather(
        *(
            c.client.patch(
                path,
                json=body,
                headers={
                    "Cookie": f"{COOKIE}={session['token']}",
                    "X-CSRF-Token": session["csrf_token"],
                },
            )
            for path, session in ((other, admin), (own, grace))
        )
    )
    assert [r.status_code for r in results].count(200) == 1
    assert await c.db.fetchval(ACTIVE) == 1
    await c.db.execute("UPDATE console_users SET role='admin' WHERE username='ada'")


async def password(c, admin):
    other = await c.sign_in("ada")
    path = "/v1/console/password"
    new = "another synthetic harbour"
    c.sent.append(new)
    await c.db.execute("UPDATE console_users SET totp_last_step=NULL")
    body = {
        "current_password": password_for("ada"),
        "new_password": new,
        "code": totp(c.secrets["ada"]),
    }
    for change, status, error in (
        ({"current_password": "wrong"}, 401, "INVALID_CREDENTIALS"),
        ({"code": totp("B" * 32)}, 401, "INVALID_CREDENTIALS"),
        ({"new_password": "adaadaadaada1"}, 422, "PASSWORD_REJECTED"),
        ({"new_password": "short"}, 422, "INVALID_REQUEST"),
    ):
        await c.call("PUT", path, status, error, session=admin, json=body | change)
    await c.call("GET", SESSION, 200, session=other)
    await c.call("PUT", path, 204, session=admin, json=body)
    await c.call("GET", SESSION, 401, "UNAUTHORIZED", session=other)
    await c.call("GET", SESSION, 200, session=admin)
    await c.sign_in("ada", 401, "INVALID_CREDENTIALS")
    await c.sign_in("ada", password=new)
    return new


async def limits(c, new):
    await c.redis.delete("console:attempts:user:ada")
    for _ in range(10):
        await c.sign_in("ada", 401, "INVALID_CREDENTIALS", password="wrong")
    refused = "SELECT count(*) FROM audit_log WHERE action='console.sign_in.refused'"
    count = await c.db.fetchval(refused)
    for _ in range(2):
        limited = await c.sign_in("ada", 429, "SIGN_IN_LIMITED", password=new)
        assert 1 <= int(limited.headers["retry-after"]) <= 300
    assert await c.db.fetchval(refused) == count
    await c.sign_in("vera")
    await c.redis.delete("console:attempts:user:ada")
    await c.sign_in("ada", password=new)
    headers = ORIGIN | {"X-Real-IP": "192.0.2.9"}
    await c.redis.set("console:attempts:address:192.0.2.9", 60, ex=60)
    await c.sign_in("ada", 429, "SIGN_IN_LIMITED", password=new, headers=headers)
    await c.call(
        "POST",
        SETUP,
        429,
        "SIGN_IN_LIMITED",
        headers=headers,
        json={"setup_token": "x" * 43},
    )


async def stream(c, admin):
    await c.call("DELETE", SESSION, 401, "UNAUTHORIZED")
    session = await c.sign_in("oscar")
    headers = {"Cookie": f"{COOKIE}={session['token']}"}
    path = "/v1/admin/logs/gateway/stream?tail=2"
    async with c.client.stream("GET", path, headers=headers) as response:
        assert response.status_code == 200
        lines = response.aiter_lines()
        assert "first" in await asyncio.wait_for(anext(lines), 3)
        await c.call("DELETE", SESSION, 204, session=session)

        async def drain():
            async for _ in lines:
                pass

        await asyncio.wait_for(drain(), 8)
    await c.call("GET", SESSION, 401, "UNAUTHORIZED", session=session)


async def verify(c, public, platform_key):
    path = "/v1/console/status"
    healthy = {
        "state": "operational",
        "storage_available": True,
        "queue_available": True,
    }
    status = await c.call("GET", path, 200)
    assert status.json() == healthy and "set-cookie" not in status.headers
    assert status.headers["cache-control"] == "no-store"
    await c.call("GET", "/ready", 401, "UNAUTHORIZED")
    await c.redis.set("platform:maintenance_mode", "true")
    try:
        status = await c.call("GET", path, 200)
        assert status.json() == {**healthy, "state": "maintenance"}
        await c.call("GET", "/v1/admin/health/detail", 401, "UNAUTHORIZED")
    finally:
        await c.redis.delete("platform:maintenance_mode")
    await bootstrap(c)
    admin = await sign_in(c, public)
    admin = await lifetime(c, admin)
    sessions = {
        "viewer": await c.add(admin, "vera", "viewer"),
        "operator": await c.add(admin, "oscar", "operator"),
        "admin": admin,
    }
    ready = await c.call("GET", "/ready", 200, session=sessions["viewer"])
    assert "device_profile" in ready.json()
    assert (await c.call("GET", path, 200, session=admin)).json() == healthy
    await stream(c, admin)
    sessions["operator"] = await c.sign_in("oscar")
    await roles(c, sessions)
    await audit_identity(c, admin, public, platform_key)
    await manage(c, admin, sessions)
    new = await password(c, admin)
    await limits(c, new)

    records = str(await c.db.fetch("SELECT action,actor,details_json FROM audit_log"))
    tables = str(await c.db.fetch("SELECT * FROM console_users"))
    tables += str(await c.db.fetch("SELECT * FROM console_sessions"))
    assert len(c.sent) > 20
    for secret in c.sent:
        assert secret not in records and secret not in tables
    # Sign-in needs its counters. An open session does not.
    await c.redis.shutdown(nosave=True)
    assert (await c.call("GET", path, 200)).json() == {
        **healthy,
        "state": "disrupted",
        "queue_available": False,
    }
    await c.sign_in("ada", 503, "AUTH_BACKEND_UNAVAILABLE", password=new)
    await c.call("GET", SESSION, 200, session=admin)


async def main():
    upstream = Upstream()
    server = await asyncio.start_server(upstream.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with (
        server,
        gateways(port, console=True, log_handler=container_logs) as (roles_, keys, _),
    ):

        async def run(name):
            _, public, db, redis = roles_[name]
            async with ContractClient(
                base_url=keys["console"][name], trust_env=False, timeout=30
            ) as client:
                c = Console(client, db, redis, keys["console_env"][name])
                await verify(c, public, keys["admin"])

        await asyncio.gather(*map(run, roles_))
        assert upstream.requests
        for request in upstream.requests:
            assert not any(
                name in request for name in (b"cookie:", b"x-csrf", b"authorization:")
            )
    print(
        "console: setup, sign-in, lifetime, roles, users, limits and streams OK on both databases"
    )


if __name__ == "__main__":
    asyncio.run(main())
