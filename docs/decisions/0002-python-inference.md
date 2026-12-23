# 0002 · Keep inference and training in Python

**Status**. Current. [0003](0003-local-text-in-rust.md) will move the text adapter in `llm-service` to Rust.

## Context

Model runtimes, media tooling and training dependencies change independently of HTTP routing and queue management. CPU-only installations may use remote inference.

## Decision

Keep model execution in [independently packaged workers](../../workers/) and dataset preparation in [training](../../apps/training/). Pin dependencies in the shared Python lock and install each service into an isolated environment.

## Consequences

The gateway talks to workers through provider adapters. Validate each image and its dependencies on supported architectures. Keep model-specific libraries out of the gateway. Revisit this boundary if a new runtime cannot meet the [hardware qualification](../deployment/gpu-qualification.md).
