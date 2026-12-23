---
name: add-worker
description: Add or extend a CPU or GPU inference worker, its provider mapping, Compose service, dependency lock or image tests.
---

# Add or extend a worker

Check whether an existing provider, model registration or capability package already supports the operation. Add a worker for a distinct execution boundary, such as a new model runtime or different isolation needs.

1. For a new worker, choose a unique lowercase service slug and unused internal port from the [worker catalog](../../../workers/worker-images.yaml). Run `bash tools/dev/scaffold-worker.sh NAME PORT` from the root with the chosen values. The [scaffold](../../../tools/dev/scaffold-worker.sh) creates files only.
2. Use [babilus_shared](../../../packages/babilus-shared/src/babilus_shared/) for `app_factory.create_worker_app`, response envelopes, media limits and outbound URL validation. Keep `/health` for liveness, `/ready` for readiness and `POST /infer` for work. Distinguish mock results from real output. Test invalid input, missing dependencies, timeout and resource limits.
3. Match the catalog to [Compose](../../../deploy/) build arguments, service name, port and required system packages. Keep workers internal and non-root. Use the [shared Dockerfile](../../../workers/Dockerfile) and test any compiled dependencies on both target architectures.
4. Follow [configuration ownership](../../../config/README.md). Wire supported tasks, routes, device limits, GPU locks if needed, gateway service URLs and job dispatch. Update [Rust behavior](../rust-parity/SKILL.md) where supported. Change [OpenAPI](../../../contracts/openapi.yaml) first if callers gain a new public operation.
5. Check [CI matrices](../../../tools/ci/python_images.py), [runtime probes](../../../tools/ci/check_image_runtime.py) and [release roles](../../../tools/lib/release.py) separately. Adding a catalog row alone does not add a service to the production launcher. Keep optional services optional.

Use the resolver pinned in [pyproject.toml](../../../pyproject.toml). Run `uv lock --python 3.11` for deliberate dependency changes and review the diff. Set `role` to the worker slug, for example `role=ocr`.

```bash
python3 tools/dev/sync-python.py "workers/$role" --dev
python3 tools/dev/sync-python.py "workers/$role" --check-wheel
(cd "workers/$role" && .venv/bin/python -m pytest -q)
"workers/$role/.venv/bin/python" tools/ci/python_images.py "$role"
bash tools/ci/validate-config.sh
```

Include the [shared worker contract](../../../workers/tests/test_contract.py) in test discovery. Report whether the actual engine, a mock or only the image entry point was exercised.
