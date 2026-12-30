---
name: database-changes
description: Design, review or implement schema changes, migrations, stored routines and data backfills with integrity and rollout checks.
---

# Database changes

Distinguish design, preparing a migration and applying it. Identify the store, migration history, target environment, documented tools and project rules on data handling. Never infer a remote target or permission to deploy from the presence of credentials.

## Design

- Compare the current schema with the proposed contract. Check readers, writers, jobs, generated clients, privileges and isolation boundaries.
- Account for existing rows, nulls, uniqueness, references and delete behavior. Verify retention requirements before any destructive step.
- Assess locks, data volume, concurrent writes, partial failure and mixed application versions. For a backfill, specify how to resume safely and verify completeness.

## Prepare and verify

1. Follow the project's migration format and history policy. Keep schema, permission and consumer changes in a workable deployment order.
2. Exercise the change against a disposable target using representative existing data. Check a clean installation when relevant. Preserve local data outside the test scope.
3. Verify expected reads and writes, denied access, integrity constraints and affected consumers. Run project checks and refresh affected generated contracts.
4. Record recovery steps. Identify operations a transaction cannot undo and any irreversible data loss.

## Apply only within authorization

Confirm the target and pending changes against the requested scope. If the target, approval or migration state is unclear, stop before mutation and report what remains. After an authorized apply, verify history, schema, access and affected workloads. Inspect actual state before retrying a failed or interrupted operation.

Report what was prepared, what was applied, where, and which checks passed or remain outstanding.
