# Workspace and application access for MCP

[Roadmap](../roadmap/README.md#6-mcp) · [Application access](../operations/runbook.md#application-access) · [Offline Hub](../capabilities/HUB.md) · [Adapter](../../tools/dev/mcp_stdio.py)

The local stdio adapter checks access with the Rust gateway. The gateway derives the workspace and application from the bearer key. The operator also pins their expected IDs to prevent using a different application by mistake. Each direction is off by default and requires all three permissions in its row.

| Direction | Workspace feature set to true | Exact application permission | Local startup flag |
| --- | --- | --- | --- |
| Incoming catalog | `mcp.incoming` | `mcp.incoming` | `serve --allow-incoming` |
| Outgoing discovery | `mcp.outgoing` | `mcp.outgoing` | `discover --allow-outgoing /absolute/path/to/trusted-server` |

## Set up one application

1. Read the current workspace policy and its ETag. Use `PUT /v1/admin/tenants/{tenant_id}/policy` with the complete updated policy and `If-Match` for that revision. Preserve unrelated settings. Enable only the required direction in `features`. Explicit false or an absent grant keeps the direction closed.
2. In the admin console, select **Applications**, the matching workspace and **Edit access**. Select the required direction under **MCP access** and save. The equivalent admin API uses the full permission list on the application record. Record the access ID shown in the console. An existing active application key can be reused.
3. Supply the following environment variables only to the trusted adapter process. Use the operator's secret store for the key. Keep it out of arguments, scripts, source control, prompts and tool arguments. Use a trusted client to launch the incoming adapter or a protected launcher that supplies the environment. The party controlling that process must be trusted with its credentials.

| Variable | Value |
| --- | --- |
| `BABILUS_MCP_GATEWAY` | Gateway origin without a path, query, credentials or fragment. Use HTTPS. Plain HTTP is accepted only for the literal loopback IPs `127.0.0.1` and `[::1]`. |
| `BABILUS_MCP_TENANT_ID` | Expected workspace ID |
| `BABILUS_MCP_ACCESS_ID` | Expected application access ID, a lowercase UUID |
| `BABILUS_MCP_APP_KEY` | Active secret of that application. Workspace keys, platform keys and console sessions cannot substitute for it. |

Prepare the locked Python 3.11 development environment from a Linux checkout with `python3 tools/dev/sync-python.py tools --dev`. In WSL keep the checkout and virtual environment separate from Windows. No operator settings or grants are written by the adapter. The earlier flag-only development example now requires this configuration and a gateway with [the authorization operation](../../contracts/openapi.yaml). No database migration is needed.

## Incoming requests

Configure a trusted local client to start this command from the checkout.

```bash
tools/.venv/bin/python -I tools/dev/mcp_stdio.py serve --allow-incoming
```

The client can list a single read-only tool, `babilus_list_packages`. Call it with an empty arguments object. A package appears only when the active runtime version is granted to both the application and its workspace and its SHA-256 digest matches the local copy. Existing parent feature and active-version checks apply. Without matching versions the result is an empty package list.

For example, an existing grant for `capability.publishing.brief@0.1.0` at both levels can make that matching package visible. Adding a capability grant also enables its ordinary API use under the existing policy. Do not add a capability solely to show it in the catalog. The MCP direction alone grants no capability. A caller cannot supply a source directory, identity, model, grant or callback.

## Outgoing discovery

Use a reviewed local executable that speaks MCP over stdio and needs no arguments. Launching the server runs it as the local user. The temporary working directory and environment filtering do not sandbox it. Never take the executable path from a submission, a model or an MCP message.

```bash
tools/.venv/bin/python -I tools/dev/mcp_stdio.py discover --allow-outgoing /absolute/path/to/trusted-server
```

Outgoing discovery requires Linux or WSL. The command rejects relative paths and symlinks. Only initialization and tool listing are requested. The peer receives no Babilus credentials from the adapter. Treat returned names as untrusted data. Discovery stops on invalid or duplicate names, repeated cursors, more than eight pages or more than 256 tools. The exchange has a ten-second timeout.

## Revocation and verification

The adapter sends the two expected IDs and the direction to `POST /v1/mcp/authorize`. Permission is checked before opening either transport, again on incoming requests and before each outgoing page. The adapter checks again before returning nonempty catalog data or discovery results. It never follows gateway redirects or reuses an earlier decision. Gateway failure, expired keys and invalid replies close access. An existing process can remain open after revocation, but subsequent reads are denied. Stop the process to end the session immediately.

Each gateway check counts toward the workspace rate limit. Checks honor maintenance and daily quota without consuming inference usage. For authenticated decisions the audit action `mcp.authorize` records the actual workspace, application, direction and result code. It omits credentials, package content, peer paths and tool names.

To withdraw one direction, remove its application permission or disable the workspace feature. If that is the application's only permission, disable the record until it has a valid permission list. Stop any older flag-only adapter before migration. Rolling back the gateway leaves this adapter closed.

Run the isolated checks with the [gateway test prerequisites](../../tests/README.md). The final command uses disposable databases and a synthetic local MCP peer.

```bash
tools/.venv/bin/python -m unittest tools.ci.test_mcp_stdio -v
bash tests/verify.sh build
tools/.venv/bin/python -m tests.parity.check_mcp
```
