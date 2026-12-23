# Technology choices

| Component | Decision | Verification |
| --- | --- | --- |
| HTTP and queued work | [Rust control plane](0001-rust-control-plane.md) with a shared runtime | Keep [Cargo.lock](../../Cargo.lock) current. Run `bash tests/verify.sh` against fresh and upgraded disposable databases. |
| Workers and dataset preparation | [Python 3.11](0002-python-inference.md) with isolated service environments | Use the resolver pinned in [pyproject.toml](../../pyproject.toml), [uv.lock](../../uv.lock) and [image checks](../../tools/README.md). |
| Storage | [PostgreSQL 19](0004-postgresql-19.md) for durable records and [Valkey](0003-valkey.md) for coordination over the Redis protocol | Test [store upgrades and recovery](../operations/runbook.md#postgresql-and-valkey-image-upgrades) with an isolated copy. |
| Local models | Ollama for text and embeddings. [vLLM](0006-vllm-vision.md) optionally for vision | Compare speed and valid results on the device with approved photos before switching. |
| Distribution | Linux AMD64 and ARM64 OCI indexes, Compose and a signed portable installer | Scan each platform and test native startup. [GPU qualification](../deployment/gpu-qualification.md) requires separate hardware evidence. |

Review action commit pins, base image digests, upstream notices and dependency advisories on updates. Keep build tools and training dependencies outside the gateway. New runtime dependencies should solve a reproducible problem and include a migration and recovery plan.
