---
name: add-api-endpoint
description: Add or change a public Babilus operation, request, error or job callback. Trace the OpenAPI contract through authentication, routing and compatibility tests.
---

# Change a Babilus operation

Start with the [public contract](../../../contracts/openapi.yaml) and the closest operation. Record the compatibility expectation before editing. Internal worker `/infer` routes use the [worker workflow](../add-worker/SKILL.md).

1. Specify a unique operation ID, path and method, auth, input limits, success and rejection examples, and the existing error format. Document streaming or callback semantics if relevant. Preserve existing response shapes.
2. Follow route registration in [babilus-runtime](../../../packages/babilus-runtime/src/lib.rs) and the generated [contract](../../../packages/babilus-runtime/build.rs). Reuse the closest handler's admission and error conventions.
3. Check [admission](../../../packages/babilus-runtime/src/admission.rs) for tenant matching and admin authorization. Test a missing credential, wrong tenant or role, and a policy denial. Verify denied requests never reach a provider or enqueue work. Preserve policy, quota and routing checks across retries and fallbacks.
4. For jobs, follow admission through durable state, queueing and delivery. Cover duplicate submission and retries. Keep destination validation, per-job callback secrets, signed delivery and redaction intact.
5. Add cases to [contract tests](../../../tests/contract/) and focused regressions in [gateway tests](../../../tests/). For shared behavior use the [Rust comparison workflow](../rust-parity/SKILL.md). Identify any unsupported path explicitly.

Use [the isolated checks](../../../tests/README.md) with Python 3.11 and Rust from the repository root.

~~~bash
python3 tools/dev/sync-python.py tools --dev
bash tests/verify.sh
~~~

Report the affected operations, evidence for success and denial, and any migration required for callers.
