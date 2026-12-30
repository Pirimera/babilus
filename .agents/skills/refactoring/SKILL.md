---
name: refactoring
description: Restructure existing code, move responsibilities or extract reusable modules while preserving observable behavior and migrating consumers.
---

# Refactoring

Define the behavior to preserve and the structural change requested. Read the project's compatibility and migration policy before changing public entry points.

1. Inventory callers, re-exports, dynamic references, configuration, tests and persisted contracts. Identify consumers outside the repository whose migration cannot be verified locally.
2. Establish a baseline. Capture underspecified behavior with focused tests where a move could change output, error handling, state lifetime or side effects.
3. Choose one owner for each responsibility. Keep domain decisions with that owner. When extracting shared code, pass host-specific behavior through a narrow interface.
4. Move in verifiable steps. Keep mechanical moves distinct from changes in behavior. Update consumers and retire superseded paths according to the project's compatibility policy. Preserve external contracts unless a breaking change is authorized.
5. Search for stale references and duplicate implementations. Inspect the final dependency graph for cycles or hidden host imports. Compare the same checks before and after, including a real consumer of the new entry point.

Summarize what moved, consumers migrated, any intentional contract changes, verification and remaining risks.
