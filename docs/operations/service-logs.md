# Service logs

Console operators and administrators can read a snapshot of the last 1 to 500
lines and follow new entries. The [host relay](../../tools/diagnostics/service_logs.py)
reads only running services in one Compose project. It emits timestamps, known
levels and events, job failure categories and HTTP method, known route and status.
Unrecognized text becomes `[details omitted]`. Unknown request paths become
`[request]`. Free-form text, query strings, job identifiers and credentials stay
out of the response. Use authorized host diagnostics for raw incident evidence.

The relay runs under an existing operator account with local Docker access.
It opens a private Unix socket and has no TCP listener. It uses the local Docker
CLI to list running containers and read logs. For every read it checks the full
container ID against the current project and service labels. It excludes one-off
containers and refuses ambiguous replicas. It never forwards Docker API requests.
Keep `DOCKER_LOGS_ENABLED=false` and keep the Docker daemon socket out of both
the gateway and Console containers.

## Enable on an approved installation

Use Python 3.11 or newer and a local Docker CLI at `/usr/bin/docker`. The host
account must already have permission to read this project's logs. The production
gateway runs as UID 1000. The relay and gateway must share the filesystem owner
of the private directory. Do not widen socket permissions to resolve a mismatch.

1. Identify the deployed Compose project and the directory mounted read-only
   at `/host/root/opt/babilus` in the gateway. Use the site's saved project name.
   Portable installations mount the site's data directory there.
2. Prepare an owner-only directory under that mount. In the example below,
   `HOST_MOUNT` is the host path, `INSTALL_ROOT` contains the approved tools
   and `PROJECT` is the confirmed Compose project. Run the relay under the
   operator's service supervisor. The command stays in the foreground.

   ```sh
   install -d -m 0700 "$HOST_MOUNT/metrics/logs"
   python3 "$INSTALL_ROOT/tools/diagnostics/service_logs.py" "$HOST_MOUNT/metrics/logs" "$PROJECT"
   ```

3. Set `HOST_LOG_RELAY_DIR=opt/babilus/metrics/logs` in the gateway environment
   during an approved release. The path is relative to `HOST_ROOT_PATH`.
   The socket name is fixed at `babilus-logs.sock`. Keep the full socket path
   under 108 bytes on both sides of the mount. Use the normal deployment
   checks and protect the existing job keyring.
4. As an operator, open **Service logs**, select a running service and confirm
   a snapshot. Select **Follow live**, observe a new entry and stop the stream.
   A viewer must receive HTTP 403. Check the catalog again after a replacement.

## Private directory alongside the release

If the host mount is managed by a different account, the site operator can
use a dedicated directory under the release root. Create `.service-logs`
with mode 0700 as the operator and run the relay there. Pass the following
additional service configuration through the site's private Compose overlay.
Replace the source with the absolute path to that release's directory.
Keep the normal host mount in place for telemetry.

```yaml
services:
  gateway:
    environment:
      HOST_LOG_RELAY_DIR: service-logs
    volumes:
      - type: bind
        source: /path/to/release/.service-logs
        target: /host/root/service-logs
        read_only: true
        bind:
          create_host_path: false
```

Use the same overlay for preflight and activation. The verifier requires the
operator-owned directory and permits only the relay socket inside. Prepare a
new directory when switching release roots. Remove both overlay entries when
disabling the feature.

## Unavailable services and rollback

| Catalog state | Operator check |
| --- | --- |
| `unavailable` | No relay configured. History and streaming return 503. |
| `docker_error` | Verify the relay process, private socket permissions and local Docker access. |
| `not_found` | No running allowed container in the selected project. Check the deployment profile. |
| `running` | Choose the service to read it. A replaced container requires a new selection or refresh. |

Stopping the relay terminates live access. Remove `HOST_LOG_RELAY_DIR` during
the next approved gateway restart to restore the disabled state. The relay
keeps no history on disk and requires no database migration.
