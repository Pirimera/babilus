# Architecture decisions

| Record | Decision | Status |
| --- | --- | --- |
| [0001](0001-rust-control-plane.md) | Move gateway and job execution to Rust in stages | Target accepted, cutover conditional |
| [0002](0002-python-inference.md) | Keep inference workers and training in Python | Current |
| [0003](0003-local-text-in-rust.md) | Call local text engines from the control plane | Accepted, worker still the default |
| [0003](0003-valkey.md) | Use Valkey for queueing and coordination | Current for new releases |
| [0004](0004-postgresql-19.md) | Store durable records in PostgreSQL 19 | Current for new releases |
| [0005](0005-console-identity.md) | Give console administrators their own accounts | Accepted, gateway part implemented |
| [0006](0006-vllm-vision.md) | Offer vLLM for vision | Optional per site |
| [0007](0007-application-access.md) | Give each application its own access record and key | Accepted, API only |

See the [technology review](technology-stack.md) for version choices and upgrade checks. Add a numbered record when changing an architectural boundary. Record context, decision, consequences and the validation needed to revisit it. Link superseded decisions to their replacements.
