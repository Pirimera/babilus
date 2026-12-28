# 0007 · Give each application its own access record and key

**Status**. Accepted. The gateway and the job consumer enforce it. Administrators manage records on the [Applications page](../../apps/console/README.md#applications) or through the API.

## Context

A tenant has one API key, stored as a digest in its policy. Every application of the tenant shares it. Replacing the key stops all of them at once, and each one can read the jobs of the others. A permission cannot be narrowed for a single application.

## Decision

- **Record and secret are separate.** `app_access` holds the application, its name and permissions. `app_access_secrets` holds digests. The record and its jobs survive a rotation. The tenant stays the isolation boundary, and there is no level above it or between it and the application.
- **Secrets.** The gateway generates 256 random bits, shows them once and stores a SHA-256 digest. The input is random, so a slow password hash adds nothing.
- **Permissions only narrow.** A record lists exact task and capability names. A request needs both the tenant policy and the record to allow the task. An unlisted task is denied, so new tasks never open by themselves.
- **Job ownership.** A job stores the record and the secret that created it. An application reaches only its own jobs. Jobs without a record belong to the tenant key, including every job created before this change. Idempotency keys are unique per application.
- **Rotation.** Two secrets can be valid at once, for 24 hours by default and seven days at most.
- **Expiry and revocation differ.** An expired secret stops new requests and leaves accepted jobs alone. A revoked secret may have leaked, so its queued jobs, running jobs and callbacks also stop. An administrator can requeue a job after a review.
- **One rule in both services.** The gateway checks each request. The consumer checks again at the claim, at each lease renewal and before each callback attempt.

## Consequences

- Tenant keys, policies and existing clients need no change.
- Rate limits, quotas and usage stay with the tenant. One application can use up the shared quota.
- Text results are cached per tenant, so two applications that send the same input can receive the same cached result.
- Voice profiles, training feedback and run outcomes have no application owner. Application keys receive 403 there, also when speech synthesis names a stored voice profile.
- A running job can continue for up to one lease renewal interval after a revocation.
- An older image refuses the new schema. A rollback needs a matching image or the backup taken before the upgrade.

## Left for later

Limits and usage per application, model and cloud restrictions per application, a responsible person on the record and an expiry date at creation.

## Validation

[The application access check](../../tests/e2e/check_app_access.py) runs on fresh and upgraded databases. It covers a second application, another tenant, idempotent replays, narrowing, rotation with a queued job, revocation and the contents of records and logs. [The migration tests](../../tools/database/test_schema_migrations.py) cover the upgrade, a failed upgrade and statements of the previous release.
