"""Probe every contracted HTTP operation and verify actual routing via metric labels."""

import asyncio
import re
import time

import httpx
from openapi_spec_validator import validate

from tests.contract.client import OPERATIONS, SPEC, ContractClient, schema_validator
from tests.fixtures.fixture import fixed_worker
from tests.parity.environment import gateways

PUBLIC_CONSOLE = (
    "/v1/console/session",
    "/v1/console/status",
    "/v1/console/setup",
    "/v1/console/setup/complete",
)


def operations():
    validate(SPEC)
    schemas = SPEC["components"]["schemas"]
    plan = schema_validator(schemas["EvaluationRunRequest"])
    base = {"set_id": "set", "set_version": "1", "models": ["local"], "repeats": 1}
    for version, needs_terms in (("0.1.0", False), ("0.2.0", True)):
        request = base | {"capability_version": version}
        assert plan.is_valid(request) != needs_terms
        assert plan.is_valid(request | {"glossary": "terms@1"}) == needs_terms
        assert not plan.is_valid(request | {"glossary": "terms@0"})
    code = schema_validator(schemas["JobErrorCode"])
    for reason in (
        "JOB_INPUT_INVALID",
        "JOB_ACCESS_DENIED",
        "WORKER_FAILED",
        "WORKER_RESPONSE_INVALID",
    ):
        code.validate(reason)
    assert not code.is_valid("untrusted worker text")
    workflow = SPEC["paths"]["/v1/workflows/publishing.brief_proofread/run"]["post"]
    assert workflow["operationId"] == "runBriefProofreadWorkflow"
    request = schema_validator(schemas["BriefProofreadRequest"])
    sample = workflow["requestBody"]["content"]["application/json"]["example"]
    request.validate(sample)
    for changes in (
        {"version": "latest"},
        {"sources": []},
        {"sources": sample["sources"] * 9},
        {"sources": [{"ref": "notice", "text": "a"}]},
        {"model": "other"},
        {"steps": []},
        {"tenant_id": None},
    ):
        assert not request.is_valid(sample | changes)
    result = schema_validator(schemas["BriefProofreadResult"])
    example = workflow["responses"]["200"]["content"]["application/json"]["example"]
    result.validate(example)
    assert not result.is_valid(example | {"status": "partial"})
    assert not result.is_valid(example | {"proofread": None})
    assert not result.is_valid(example | {"status": "stopped"})
    agent = SPEC["paths"]["/v1/agents/publishing.review/run"]["post"]
    assert agent["operationId"] == "runPublishingReviewAgent"
    request = schema_validator(schemas["ReviewAgentRequest"])
    sample = agent["requestBody"]["content"]["application/json"]["example"]
    request.validate(sample)
    request.validate(sample | {"max_steps": 2})
    for extra in (
        {"max_steps": 0},
        {"max_steps": 3},
        {"max_steps": True},
        {"tools": []},
        {"callback_url": "https://example.invalid"},
    ):
        assert not request.is_valid(sample | extra)
    answer = schema_validator(schemas["ReviewAgentResult"])
    stopped = agent["responses"]["200"]["content"]["application/json"]["example"]
    answer.validate(stopped)
    for extra in (
        {"steps_used": 2},
        {"max_steps": 2},
        {"status": "complete"},
        {"stop_reason": "REVIEW_REQUIRED"},
        {"proofread": example["proofread"]},
    ):
        assert not answer.is_valid(stopped | extra)
    mcp = SPEC["paths"]["/v1/mcp/authorize"]["post"]
    assert mcp["operationId"] == "authorizeMcp"
    admission = schema_validator(schemas["McpAccessRequest"])
    example = mcp["requestBody"]["content"]["application/json"]["example"]
    admission.validate(example)
    admission.validate(example | {"direction": "outgoing"})
    for key in example:
        assert not admission.is_valid({k: v for k, v in example.items() if k != key})
    for extra in ({"direction": "both"}, {"allowed": True}, {"permissions": []}):
        assert not admission.is_valid(example | extra)
    decision = schema_validator(schemas["McpAccessDecision"])
    reply = mcp["responses"]["200"]["content"]["application/json"]["example"]
    decision.validate(reply)
    assert not decision.is_valid(reply | {"allowed": False})
    assert not decision.is_valid(
        reply
        | {
            "direction": "outgoing",
            "packages": [
                {"permission": "capability.publishing.brief@0.1.0", "sha256": "a" * 64}
            ],
        }
    )
    assert len(OPERATIONS) == sum(len(item) for item in SPEC["paths"].values()) == 108
    return {
        name: (method.upper(), path) for name, (method, path, _) in OPERATIONS.items()
    }


def security(method, path, role):
    """Sessions reach only admin and console operations. Writes also need the CSRF token."""
    session = {"consoleSession": []}
    if method != "GET":
        session["consoleCsrf"] = []
    if path in ("/health", "/ready"):
        return None
    if path in PUBLIC_CONSOLE and not (path.endswith("/session") and method != "POST"):
        return []
    if path.startswith("/v1/console/"):
        return [session]
    if path == "/metrics":
        return [{"adminAuth": []}]
    if path.startswith("/v1/admin/"):
        assert role in ("viewer", "operator", "admin"), path
        return [{"adminAuth": []}, session]
    assert role is None, path
    return [{"bearerAuth": []}]


async def probe_console(url, public_url, keys, ops):
    admin = {"Authorization": "Bearer " + keys["admin"]}
    async with httpx.AsyncClient(
        base_url=url, trust_env=False, headers=admin
    ) as client:
        for name, (method, path) in ops.items():
            target = re.sub(r"\{[^}]+\}", "synthetic", path)
            required = OPERATIONS[name][2].get("security")
            if path in ("/health", "/v1/console/status"):
                expected = 200, None
            elif path == "/ready":
                expected = 401, "UNAUTHORIZED"
            elif not path.startswith(("/v1/admin/", "/v1/console/")):
                expected = 404, "NOT_FOUND"
            elif not required:
                expected = 403, "ORIGIN_REJECTED"
            else:
                # The platform key has no meaning on this listener.
                expected = 401, "UNAUTHORIZED"
            response = await client.request(method, target)
            code = response.json().get("detail", {}).get("error", {}).get("code")
            assert (response.status_code, code) == expected, name
            assert response.headers["cache-control"] == "no-store", name
            if path.startswith("/v1/console/"):
                hidden = await client.request(method, public_url + target)
                assert hidden.status_code == 404, name
        assert (await client.get("/unknown")).status_code == 404


async def probe(client, keys, ops, role):
    failures = []
    for name, (method, path) in ops.items():
        target = re.sub(r"\{[^}]+\}", "synthetic", path)
        spec = OPERATIONS[name][2]
        assert spec.get("security") == security(
            method, path, spec.get("x-required-role")
        ), name
        if path.startswith("/v1/console/"):
            continue
        public = path in ("/health", "/ready")
        admin = path.startswith("/v1/admin/") or path == "/metrics"
        if not public:
            wrong = keys["normal" if admin else "admin"]
            rejected = await client.request(
                method, target, headers={"Authorization": f"Bearer {wrong}"}
            )
            assert rejected.status_code == 401 and wrong not in rejected.text, (
                role,
                name,
            )
            assert rejected.json()["detail"]["error"]["code"] == "UNAUTHORIZED"
        response = await client.request(method, target)
        expected = 200 if path in ("/health", "/ready") else 401
        if response.status_code != expected:
            failures.append((name, expected, response.status_code))
        elif expected == 401:
            assert response.json()["detail"]["error"]["code"] == "UNAUTHORIZED", name
    response = await client.get(
        "/metrics", headers={"Authorization": "Bearer " + keys["admin"]}
    )
    assert response.status_code == 200
    actual = set(
        re.findall(
            r'babilus_gateway_duration_ms_count\{component="gateway",operation="([^"]+)"',
            response.text,
        )
    )
    # The public port does not route the console paths probed above.
    expected = set(ops) - {"getMetrics"} | {"unmatched"}
    assert not failures and actual == expected, (
        failures,
        sorted(expected - actual),
        sorted(actual - expected),
    )

    assert (await client.get("/unknown")).status_code == 404
    assert (await client.put("/health")).status_code == 405


async def authorization(client, keys, redis):
    admin = {"Authorization": "Bearer " + keys["admin"]}
    for name in ("Tailscale-User-Login", "X-Tailscale-User-Login"):
        identity = {name: "test@synthetic.invalid"}
        for headers, status in ((admin, 401), (identity, 401), (identity | admin, 200)):
            assert (await client.get("/metrics", headers=headers)).status_code == status
    # Create an exhausted bucket on either side of a minute boundary.
    now = int(time.time()) // 60
    for bucket in (now, now + 1):
        await redis.set(f"ratelimit:tenant:normal:{bucket}", 2, ex=70)
    jobs = "/v1/jobs"
    for tenant, status in (("limited", 200), ("normal", 429), ("disabled", 403)):
        res = await client.get(
            jobs,
            params={"tenant_id": tenant},
            headers={"Authorization": "bEaReR " + keys[tenant]},
        )
        assert res.status_code == status
        if status == 429:
            assert 1 <= int(res.headers["retry-after"]) <= 60
            assert res.json()["detail"]["error"] == {
                "code": "RATE_LIMIT_EXCEEDED",
                "message": "Too many requests",
            }


async def main():
    ops = operations()
    async with fixed_worker() as (worker, port):
        for identity in (False, True):
            async with gateways(
                port,
                identity=identity,
                rate_limit=2 if identity else 500,
                console=not identity,
            ) as (
                roles,
                keys,
                _,
            ):
                for name, (_, url, db, redis) in roles.items():
                    async with ContractClient(base_url=url, trust_env=False) as client:
                        if identity:
                            await authorization(client, keys, redis)
                        else:
                            await probe_console(keys["console"][name], url, keys, ops)
                            await probe(client, keys, ops, name)
                            for method, path in ops.values():
                                if method == "POST" and (
                                    path.startswith(
                                        ("/v1/text/", "/v1/admin/playground/")
                                    )
                                    or path == "/v1/chat/completions"
                                ):
                                    key = keys[
                                        "admin"
                                        if path.startswith("/v1/admin/")
                                        else "normal"
                                    ]
                                    result = await client.request(
                                        method,
                                        path,
                                        headers={"Authorization": f"Bearer {key}"},
                                        json={},
                                    )
                                    assert result.status_code == 422, (
                                        path,
                                        result.status_code,
                                    )
                            result = await client.get(
                                "/v1/capabilities?unknown=1",
                                headers={"Authorization": "Bearer " + keys["normal"]},
                            )
                            assert result.status_code == 422
                            for table in (
                                "jobs",
                                "audit_log",
                                "usage_daily",
                                "job_deliveries",
                                "feedback",
                                "console_users",
                                "console_sessions",
                                "app_access",
                                "app_access_secrets",
                                "evaluation_runs",
                                "glossary_versions",
                                "glossary_selection",
                            ):
                                assert not await db.fetchval(
                                    f"SELECT EXISTS(SELECT FROM {table})"
                                ), table
                            assert not await redis.keys("queue:jobs:*")
        assert not worker.calls
    print("108 HTTP operations, route labels, identity and per-tenant rate limits OK")


if __name__ == "__main__":
    asyncio.run(main())
