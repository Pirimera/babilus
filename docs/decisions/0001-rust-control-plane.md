# 0001 · Use Rust for the control plane

**Status**. Implemented in source. Production activation requires the [Rust upgrade](../deployment/README.md#rust-control-plane).

## Context

The HTTP gateway and queue consumer share tenant policy, provider selection and durable job state. A replacement must preserve observable behavior across both processes.

## Decision

Develop the Rust gateway and consumer against the [same contract](../../contracts/openapi.yaml). Require both Rust images in new manifests. Keep workers and training in Python. Use the matching archived bundle for legacy rollbacks.

## Consequences

Compare responses, rejected requests, writes and callbacks in isolation. Require native image checks, deployment evidence and a rollback rehearsal before changing a live installation. Determine the active roles from the installation's release record.
