---
name: architecture-review
description: Assess module boundaries, dependency direction, architectural compliance or readiness to extract a reusable package.
---

# Architecture review

Identify the target and its intended responsibility. Read applicable architecture decisions, package boundaries and enforced import rules. Label inferred conventions separately from documented constraints.

1. Map incoming and outgoing dependencies, including registration, shared types, runtime services and persisted data. Distinguish compile-time references from runtime coupling.
2. Trace a consumer through the public entry point. Look for bypassed contracts, dependency cycles, duplicated ownership and host assumptions hidden in initialization or defaults.
3. For extraction, sketch the resulting imports and smallest usable public API. Check whether callers can supply environment-specific behavior without exposing host internals. Assess the cost of those adapters and the behavior when optional inputs are absent.
4. Compare keeping the module with its owner, extending an existing abstraction and extracting a separate unit. Base the decision on the resulting dependency graph, lifecycle and responsibilities. Current import count alone is weak evidence.

Report the boundary, evidence by file or symbol, consequence and recommended change. Include affected consumers and a check that would catch a future violation. Keep the review separate from implementation unless both were requested.
