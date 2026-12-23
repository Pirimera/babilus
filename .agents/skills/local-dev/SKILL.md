---
name: local-dev
description: Prepare a local Babilus development environment or diagnose gateway startup, mock workers and isolated tests without a GPU.
---

# Develop without a GPU

Use a Linux shell or WSL at the repository root. Check the [locked environment instructions](../../../tools/README.md#locked-python-environments). Code checks alone do not require a live installation.

```bash
python3 tools/dev/sync-python.py tools --dev
cargo build --locked --release --workspace
tools/.venv/bin/python -I tools/dev/demo.py
```

## Local service checks

1. Confirm this is a disposable development setup. Preserve any existing `.env`, `.job-keys.env` and database. For a new installation only, copy [the example](../../../.env.example) to an absent `.env`, set unique strong admin and database secrets, then run `python3 deploy/install/init-job-keys.py` once. Existing databases require their original keyring. Follow the [runbook](../../../docs/operations/runbook.md) for upgrades.
2. Select `DEVICE_PROFILE=dev-local`. Set the relevant `*_MOCK=true` flags explicitly. The example enables real engines for several services. Keep real provider credentials out of mock tests. A profile alone does not prevent network calls.
3. Use the demo above for isolated mock inference. Compose runs the real Rust service mode. The worker mock flags affect workers only. The [development stack](../../../deploy/compose/base.yaml) includes persistent volumes and host mounts. Check loopback ports and project isolation.

For containerized API and queue development, run

```bash
docker compose --env-file .env -f deploy/compose/base.yaml up -d --build valkey postgres gateway job-consumer
```

Check `GET /health` and `GET /ready` on `http://127.0.0.1:3080`. Verify the required worker separately for inference. A host-only gateway has no job consumer and cannot resolve internal Compose service names by default. Use the container path for end-to-end jobs. Never publish worker ports to work around that difference.

For integration tests use [CI's disposable stores](../../../tools/ci/stores/compose.yml) and [test settings](../../../.github/workflows/ci.yml) separately. They share the default local database and Valkey ports with development. Avoid simultaneous startup. Do not point tests at a development or production database.
