---
name: feature-planning
description: Plan a new capability or substantial behavior change with implementation steps, trade-offs, risks and testable acceptance criteria.
---

# Feature planning

Establish the user outcome, current behavior and scope. Check existing contracts, related work and the project's decision and documentation conventions. Identify the owner of each affected boundary.

1. Trace a representative scenario end to end. Include an unavailable or denied path when access depends on configuration or identity.
2. Identify gaps and constraints that affect the design. Separate confirmed requirements from assumptions. Ask about unresolved decisions only when they materially change the outcome or risk.
3. Compare viable designs against the same criteria, including changes to existing consumers, operational cost and reversibility. Recommend one approach and explain the trade-off.
4. Order work by dependencies. Prefer independently verifiable slices. For each, give the observable result, affected modules, acceptance checks and the risk it retires.
5. When data or external contracts change, include transition order, failure recovery and the signal that makes rollout safe.

Return a plan at the requested level of detail. Follow local conventions for storing plans when a written artifact is requested. A planning request alone leaves implementation and deployment pending.
