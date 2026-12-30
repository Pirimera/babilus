"""Per-operation MCP authorization. The gateway owns identity and both grant sets."""

import asyncio
import os
import re
from typing import Literal
from uuid import UUID

import httpx

from tools.lib.capability_packs import strict_json


class Denied(PermissionError):
    """Never include a key, a URL or a gateway response in an MCP error."""


def _gateway(origin: str) -> httpx.URL:
    url = httpx.URL(origin)
    if (
        not url.host
        or url.userinfo
        or url.raw_path != b"/"
        or url.fragment
        or not (
            url.scheme == "https"
            or (url.scheme == "http" and url.host in {"127.0.0.1", "::1"})
        )
    ):
        raise ValueError
    return url.copy_with(path="/v1/mcp/authorize")


def _decision(data: bytes, request: dict[str, str]) -> dict[str, str]:
    answer = strict_json(data.decode("utf-8"))
    if (
        not isinstance(answer, dict)
        or set(answer) != {*request, "allowed", "packages"}
        or any(answer[key] != value for key, value in request.items())
        or answer["allowed"] is not True
        or not isinstance(answer["packages"], list)
        or (request["direction"] == "outgoing" and answer["packages"])
    ):
        raise ValueError
    visible = {}
    for pack in answer["packages"]:
        if (
            not isinstance(pack, dict)
            or set(pack) != {"permission", "sha256"}
            or not isinstance(pack["permission"], str)
            or not re.fullmatch(
                r"capability\.[a-z0-9_]+\.[a-z0-9_]+@[0-9]+\.[0-9]+\.[0-9]+",
                pack["permission"],
            )
            or pack["permission"] in visible
            or not isinstance(pack["sha256"], str)
            or not re.fullmatch("[a-f0-9]{64}", pack["sha256"])
        ):
            raise ValueError
        visible[pack["permission"]] = pack["sha256"]
    return visible


async def authorize(direction: Literal["incoming", "outgoing"]) -> dict[str, str]:
    """Use only operator settings. Never reuse a previous decision on failure."""
    try:
        url = _gateway(os.environ["BABILUS_MCP_GATEWAY"])
        tenant = os.environ["BABILUS_MCP_TENANT_ID"]
        access = os.environ["BABILUS_MCP_ACCESS_ID"]
        key = os.environ["BABILUS_MCP_APP_KEY"]
        if (
            not tenant.strip()
            or str(UUID(access)) != access
            or not key.startswith("babilus_app_")
            or not key.isascii()
            or not key.isprintable()
            or " " in key
        ):
            raise ValueError
        body = {"tenant_id": tenant, "access_id": access, "direction": direction}
        headers = {"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"}
        async with (
            asyncio.timeout(4),
            httpx.AsyncClient(trust_env=False, follow_redirects=False) as client,
            client.stream("POST", url, headers=headers, json=body) as response,
        ):
            if (
                response.status_code != 200
                or response.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                raise ValueError
            data = bytearray()
            async for block in response.aiter_raw():
                if len(data) + len(block) > 65536:
                    raise ValueError
                data.extend(block)
            return _decision(bytes(data), body)
    except (
        KeyError,
        ValueError,
        OSError,
        RecursionError,
        httpx.HTTPError,
        httpx.InvalidURL,
    ):
        raise Denied("MCP access denied") from None
