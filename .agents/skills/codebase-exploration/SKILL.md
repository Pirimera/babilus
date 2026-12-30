---
name: codebase-exploration
description: Map how an unfamiliar subsystem works, where a behavior originates, or which consumers depend on a change.
---

# Codebase exploration

Start from the question and any repository guidance for the target area. For a behavior, find a real entry point. For a change impact question, start at the contract and search for its consumers.

1. Trace one concrete input to its observable output. At each boundary identify who owns state, who transforms it and where side effects happen.
2. Resolve indirect edges through configuration, registration, generated bindings or event subscriptions. Verify that the path is active in the relevant environment.
3. Use tests or a second caller to confirm the interpretation. Expand into adjacent modules only where a branch changes the answer.
4. For impact analysis, include reverse dependencies, persisted formats, relevant tests and any rollout constraints.

Answer the question first. Give a short path through the key files and symbols, the role of each, and any unresolved edge. Distinguish behavior observed at runtime from an inference based on source. Keep exploration read-only unless changes were requested.
