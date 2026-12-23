---
name: rust-parity
description: Verify the Rust gateway and job consumer against the HTTP contract, durable state and upgrade fixtures.
---

# Verify the control plane

Use the [Rust guide](../../../apps/gateway/README.md). The same binaries run against fresh and upgraded stores. Only the installed manifest and observed containers identify a live runtime.

- Trace the operation from [OpenAPI](../../../contracts/openapi.yaml) through the [Rust gateway](../../../packages/babilus-runtime/src/). Shared logic lives in [core](../../../packages/babilus-core/) and [jobs](../../../packages/babilus-jobs/). Include the [consumer binary](../../../apps/job-consumer/src/main.rs) when queue behavior changes.
- Reproduce a mismatch with a synthetic case in [tests/](../../../tests/). Compare success, denial, cancellation and relevant side effects. For asynchronous work check ownership, duplicate execution, audit state, recovery, usage, and signed callbacks. Normalize only fields whose variability the contract permits.
- Resolve ambiguity against the contract. Avoid reproducing an implementation bug as desired behavior. Fail closed for unsupported operations. Keep the previous release and rollback path usable.

For focused work use `(cargo test --locked)`. For full parity, use a non-root Linux account, PostgreSQL 19 server tools, Valkey, and the toolchain from the [CI parity job](../../../.github/workflows/ci.yml). Set `PG_BIN` if `pg_config --bindir` selects the wrong installation.

```bash
python3 tools/dev/sync-python.py tools --dev
bash tests/verify.sh
```

The [verification script](../../../tests/verify.sh) performs formatting, lint, tests, a release build and isolated comparisons. It is separate from native container startup, live upgrades and real model evaluation. Record which steps ran. Do not start a device rehearsal as part of an ordinary code comparison.
