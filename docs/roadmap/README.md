# Babilus roadmap

The [HTTP contract](../../contracts/openapi.yaml) and [service tests](../../tests/README.md) describe current behavior. These priorities guide future work.

| Area | Available today | Next evidence to collect |
| --- | --- | --- |
| Task evaluation | [Six synthetic examples](../capabilities/README.md) and a [versioned API](../development/capability-api.md) for selected tasks | Compare quality, provider eligibility, latency and cost on approved cases before promoting another task. |
| Control plane | Rust gateway and consumer with durable jobs and signed callbacks | Check real provider behavior, receiver compatibility, queue recovery and representative traffic before a site upgrade. |
| Deployment | [CPU and NVIDIA profiles](../../deploy/profiles/README.md) and [offline installation](../deployment/offline.md) | Qualify each additional GPU target on its own hardware and test recovery before declaring support. |

Training currently prepares datasets. Model promotion, image generation and voice cloning remain disabled. A proposal requires an explicit contract, isolated tests and acceptance criteria before activation.
