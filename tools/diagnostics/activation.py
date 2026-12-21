"""Policy edits for an authenticated operator. Never cache or replay a whole old policy."""

import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from tools.lib.runtime_packs import PINNED


@dataclass(frozen=True)
class Selection:
    version: str
    model: str | None


async def change(
    client: httpx.AsyncClient,
    tenant: str,
    task: str,
    selection: Selection | None,
    *,
    rollback: bool = False,
) -> None:
    """Stop with None. Roll back only a recorded selection that is still granted."""
    versions = {name: version for name, version in PINNED}
    versions["text.summarize"] = "1.0.0"
    if not tenant or tenant in {".", ".."} or task not in versions:
        raise ValueError("unknown tenant or model-backed capability")
    path = f"/v1/admin/tenants/{quote(tenant, safe='')}/policy"
    response = await client.get(path, follow_redirects=False)
    response.raise_for_status()
    policy = response.json()
    if policy.get("tenant_id") != tenant or not response.headers.get("etag"):
        raise ValueError("a versioned tenant policy is required")
    models = policy.setdefault("models", {})
    active = "active." + task
    previous = "previous." + task
    current = models.get(active, versions[task])
    prefix = f"capability.{task}@"
    if rollback:
        if selection is not None or current == "stopped" or previous not in models:
            raise ValueError("no eligible rollback")
        version = models[previous]
        selection = Selection(version, models.get(previous + ".model"))
    if selection is None:
        models[active] = "stopped"
    else:
        target = prefix + selection.version
        if (task, selection.version) not in PINNED and (task, selection.version) != (
            "text.summarize",
            "1.0.0",
        ):
            raise ValueError("unregistered version")
        if policy["features"].get(target) is not True:
            raise ValueError("version grant required")
        if current != "stopped":
            models[previous] = current
            models.pop(previous + ".model", None)
            if prefix + current in models:
                models[previous + ".model"] = models[prefix + current]
        models[active] = selection.version
        if selection.model is None:
            models.pop(target, None)
        elif re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", selection.model):
            models[target] = selection.model
        else:
            raise ValueError("invalid model")
    result = await client.put(
        path,
        json=policy,
        headers={"If-Match": response.headers["etag"]},
        follow_redirects=False,
    )
    result.raise_for_status()
