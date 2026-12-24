# How a Babilus request runs

Applications call the [HTTP API](../../contracts/openapi.yaml) with a tenant key or an [application key](../operations/runbook.md#application-access). The Rust [gateway](../../apps/gateway/README.md) authenticates the caller and checks tenant scope. Administrators use separate credentials. Keep the operations console, administrative routes, metrics, stores and workers on trusted networks.

## Routing

The gateway and [job consumer](../../apps/job-consumer/) share [babilus-runtime](../../packages/babilus-runtime/). The runtime combines the tenant policy, requested task, provider registry, model catalog and device profile. [Provider selection](provider-routing.md) must preserve every restriction on retries and fallback. The CPU remote profile accepts one operator-configured TLS endpoint and requires explicit tenant grants.

## Delivery

For a synchronous operation the gateway returns the result directly. For queued work PostgreSQL retains job state and usage. Valkey coordinates scheduling. Consumers claim work under a lease, check authorization and execute eligible operations. Callback destinations belong to individual jobs. Signed deliveries use the site's original job keys. See the [operations guide](../operations/runbook.md) for failures, upgrades and recovery.

## Packaging

[Python workers](../../workers/) isolate model-specific dependencies. [Training](../../apps/training/) prepares datasets. The [release manifest](../deployment/release-matrix.md) pins the components used by each deployment profile. Production sites keep policies, credentials, data and backups outside the source tree. The [portable installer](../deployment/portable.md) verifies signed packages before installation.
